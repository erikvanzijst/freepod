"""OAuth2 flows, token redemption, and the session that renews a credential.

Lifted from the dependency-free demo client this package replaced, with three
changes: the Keycloak calls go over `httpx` so the package has one HTTP stack,
the loopback listener stays on the standard library's `HTTPServer` because that
is not an `httpx` concern, and the environment default now comes from
`config.py`, where it is `prod`. The demo lived at `cli/freepod_cli.py` and its
history is in git; the reasoning it carried is in the change's design document.

Two flows:

* **loopback** — authorization code + PKCE, with the code arriving on a
  listener bound to an ephemeral port on `127.0.0.1`. Needs a browser on this
  machine that can actually reach that interface.
* **device** — the device authorization grant, approved on any other device.

The flow is auto-detected and overridable. See design D3.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import httpx

from . import AuthenticationError, FreepodError, credentials
from .config import (
    DEFAULT_HTTP_TIMEOUT,
    DEVICE_GRANT,
    SCOPES,
    USER_AGENT,
    Environment,
    env_suffix,
    login_command,
)
from .credentials import Record

# The registered redirect URIs are the port-less forms http://127.0.0.1/callback
# and http://localhost/callback. Keycloak relaxes *port* matching for loopback
# hosts (RFC 8252 section 7.3), so any ephemeral port matches — but the path is
# matched exactly and the two host strings are distinct. Do not change this.
CALLBACK_PATH = "/callback"
CALLBACK_HOST = "127.0.0.1"

#: Token endpoint errors that mean the credential itself is dead. Anything
#: else may be the endpoint's fault, so the credential is kept.
REJECTIONS = ("invalid_grant", "invalid_client")


class OAuthError(FreepodError):
    """An OAuth2 error response, carrying the machine-readable `error` code."""

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        status: Optional[int] = None,
    ):
        super().__init__(message)
        self.code = code
        self.status = status


def log(message: str) -> None:
    """Diagnostics go to stderr so stdout carries only results."""
    print(message, file=sys.stderr)


# --------------------------------------------------------------------------
# PKCE and token inspection
# --------------------------------------------------------------------------


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def pkce_pair() -> Tuple[str, str]:
    """Return (code_verifier, code_challenge) for the S256 method."""
    verifier = b64url(secrets.token_bytes(64))  # 86 chars, within RFC 7636's 43-128
    challenge = b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def decode_claims(jwt: str) -> Dict[str, Any]:
    """Decode a JWT payload *without verifying it* — for display only.

    The platform is what verifies tokens; this client never makes a trust
    decision on the strength of these claims.
    """
    try:
        payload = jwt.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception:
        return {}


def format_claims(access_token: str) -> str:
    """Render the interesting claims for `--verbose`.

    Deliberately renders *claims*, never the token itself: no code path in this
    client prints raw token material.
    """
    claims = decode_claims(access_token)
    if not claims:
        return "  (could not decode the access token payload)"

    lines = ["  Access token claims (unverified, for display only):"]
    for name in ("iss", "azp", "aud", "sub", "email", "preferred_username", "groups", "scope"):
        if name in claims:
            lines.append(f"    {name:20} {claims[name]}")
    for name in ("iat", "exp"):
        if name in claims:
            when = time.strftime("%Y-%m-%d %H:%M:%S %Z", time.localtime(claims[name]))
            lines.append(f"    {name:20} {claims[name]} ({when})")
    if "exp" in claims:
        lines.append(f"    {'expires in':20} {int(claims['exp'] - time.time())}s")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Keycloak calls
# --------------------------------------------------------------------------


def post_form(url: str, fields: Dict[str, str], timeout: int = DEFAULT_HTTP_TIMEOUT) -> dict:
    """POST an `application/x-www-form-urlencoded` body and parse the reply."""
    try:
        response = httpx.post(
            url,
            data=fields,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise FreepodError(f"cannot reach {url}: {exc}") from None

    raw = response.text
    if response.is_success:
        try:
            return response.json()
        except ValueError:
            raise FreepodError(f"unparseable response from {url}") from None

    try:
        payload = json.loads(raw)
    except ValueError:
        raise OAuthError(
            f"HTTP {response.status_code} from {url}: {raw.strip()[:300]}",
            status=response.status_code,
        ) from None

    code = payload.get("error")
    description = payload.get("error_description") or code or raw.strip()[:300]
    raise OAuthError(description, code=code, status=response.status_code)


def get_json(url: str, timeout: int = DEFAULT_HTTP_TIMEOUT) -> Any:
    try:
        response = httpx.get(
            url,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise FreepodError(f"cannot reach {url}: {exc}") from None
    if not response.is_success:
        raise FreepodError(f"HTTP {response.status_code} from {url}")
    try:
        return response.json()
    except ValueError:
        raise FreepodError(f"unparseable response from {url}") from None


# --------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Endpoints:
    issuer: str
    authorization_endpoint: Optional[str]
    device_authorization_endpoint: Optional[str]
    token_endpoint: Optional[str]

    def require(self, *names: str) -> None:
        missing = [name for name in names if not getattr(self, name)]
        if missing:
            raise FreepodError(
                f"the discovery document of {self.issuer} names no {', '.join(missing)}"
            )


def discover(env: Environment) -> Endpoints:
    """The sign-in endpoints from the issuer's OpenID Connect discovery document."""
    try:
        document = get_json(f"{env.issuer}/.well-known/openid-configuration")
    except FreepodError as exc:
        raise FreepodError(f"cannot discover the sign-in endpoints of {env.issuer}: {exc}") from None
    if not isinstance(document, dict):
        raise FreepodError(f"the discovery document of {env.issuer} is not a JSON object")

    def endpoint(name: str) -> Optional[str]:
        value = document.get(name)
        return value if isinstance(value, str) and value else None

    return Endpoints(
        env.issuer,
        endpoint("authorization_endpoint"),
        endpoint("device_authorization_endpoint"),
        endpoint("token_endpoint"),
    )


# --------------------------------------------------------------------------
# Redemption
# --------------------------------------------------------------------------


class CredentialRejected(FreepodError):
    """The token endpoint refused the credential itself."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


def redeem(record: Record) -> dict:
    """Post the record's token request and return the token response."""
    try:
        tokens = post_form(record.token_endpoint, dict(record.request))
    except OAuthError as exc:
        if exc.status in (400, 401) and exc.code in REJECTIONS:
            raise CredentialRejected(str(exc), exc.code) from None
        raise
    access_token = tokens.get("access_token") if isinstance(tokens, dict) else None
    if not isinstance(access_token, str) or not access_token:
        raise FreepodError(f"{record.token_endpoint} answered without an access token")
    return tokens


# --------------------------------------------------------------------------
# Flow selection
# --------------------------------------------------------------------------


def detect_browser() -> Tuple[bool, str]:
    """Decide whether a browser on *this* machine can serve a loopback redirect.

    A container is disqualifying even if a browser binary exists: the redirect
    lands on the container's own 127.0.0.1, which the user's browser cannot
    reach.
    """
    if os.path.exists("/.dockerenv"):
        return False, "running in a container (/.dockerenv present)"

    try:
        with open("/proc/1/cgroup", "r", encoding="utf-8") as handle:
            cgroup = handle.read()
        if any(marker in cgroup for marker in ("docker", "containerd", "kubepods", "libpod")):
            return False, "running in a container (container runtime in /proc/1/cgroup)"
    except OSError:
        pass

    if sys.platform.startswith("linux") and not any(
        os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER")
    ):
        return False, "no DISPLAY, WAYLAND_DISPLAY or BROWSER set on Linux"

    try:
        browser = webbrowser.get()
    except webbrowser.Error:
        return False, "webbrowser found no usable browser"

    name = getattr(browser, "name", None) or type(browser).__name__
    return True, f"browser available ({name})"


# --------------------------------------------------------------------------
# Flow (a): authorization code + PKCE over a loopback listener
# --------------------------------------------------------------------------


class _CallbackHandler(BaseHTTPRequestHandler):
    """Serves the single redirect Keycloak sends the browser to."""

    server_version = "freepod"
    sys_version = ""

    def do_GET(self):  # noqa: N802 — BaseHTTPRequestHandler's naming
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != CALLBACK_PATH:
            # Browsers speculatively fetch /favicon.ico; ignore anything that
            # is not the redirect rather than treating it as the one request.
            self.send_error(404, "Not the callback")
            return

        params = {key: values[0] for key, values in urllib.parse.parse_qs(parsed.query).items()}
        self.server.oauth_result = params

        if "error" in params:
            title = "Authorization failed"
            detail = params.get("error_description", params["error"])
        else:
            title = "Signed in to Freepod"
            detail = "You can close this tab and return to your terminal."

        page = (
            "<!doctype html><meta charset='utf-8'>"
            "<title>Freepod CLI</title>"
            "<body style=\"font-family:system-ui,sans-serif;margin:4rem auto;max-width:32rem\">"
            f"<h1 style='font-size:1.25rem'>{title}</h1><p>{detail}</p></body>"
        ).encode("utf-8")

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)

    def log_message(self, fmt, *args):
        """Silence the default stderr access log."""


def loopback_flow(env: Environment, endpoints: Endpoints, timeout: int, verbose: bool = False) -> dict:
    endpoints.require("authorization_endpoint", "token_endpoint")
    verifier, challenge = pkce_pair()
    state = secrets.token_hex(32)

    # Bind first: the ephemeral port is part of the redirect_uri registered in
    # the authorization request.
    server = HTTPServer((CALLBACK_HOST, 0), _CallbackHandler)
    server.oauth_result = None
    server.timeout = 1
    port = server.server_address[1]
    redirect_uri = f"http://{CALLBACK_HOST}:{port}{CALLBACK_PATH}"

    authorization_url = (
        endpoints.authorization_endpoint
        + "?"
        + urllib.parse.urlencode(
            {
                "client_id": env.client_id,
                "response_type": "code",
                "redirect_uri": redirect_uri,
                "scope": SCOPES,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
    )

    log(f"Listening on {redirect_uri} for the authorization redirect.")
    if verbose:
        log(f"Authorization URL: {authorization_url}")

    try:
        if webbrowser.open(authorization_url):
            log("Opened your browser to sign in.")
        else:
            log(f"Could not open a browser automatically. Visit this URL:\n  {authorization_url}")

        deadline = time.monotonic() + timeout
        while server.oauth_result is None:
            if time.monotonic() >= deadline:
                raise FreepodError(
                    f"timed out after {timeout}s waiting for the authorization redirect "
                    "(use --device for a browser-less flow)"
                )
            server.handle_request()
        params = server.oauth_result
    finally:
        server.server_close()

    if "error" in params:
        raise OAuthError(params.get("error_description", params["error"]), code=params["error"])
    if params.get("state") != state:
        raise FreepodError(
            "state mismatch on the authorization redirect — possible CSRF, refusing the response"
        )
    if "code" not in params:
        raise FreepodError("authorization redirect carried no code")

    log("Received the authorization code; exchanging it for tokens.")
    return post_form(
        endpoints.token_endpoint,
        {
            "grant_type": "authorization_code",
            "client_id": env.client_id,
            "code": params["code"],
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        },
    )


# --------------------------------------------------------------------------
# Flow (b): device authorization grant
# --------------------------------------------------------------------------


def device_flow(env: Environment, endpoints: Endpoints, verbose: bool = False) -> dict:
    endpoints.require("device_authorization_endpoint", "token_endpoint")
    verifier, challenge = pkce_pair()

    # RFC 8628 has no redirect and therefore no PKCE, but these clients mandate
    # PKCE and Keycloak enforces it on the device endpoint too. Omitting the
    # challenge here fails with "Missing parameter: code_challenge_method".
    authorization = post_form(
        endpoints.device_authorization_endpoint,
        {
            "client_id": env.client_id,
            "scope": SCOPES,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        },
    )

    device_code = authorization["device_code"]
    user_code = authorization["user_code"]
    interval = int(authorization.get("interval", 1))
    expires_in = int(authorization.get("expires_in", 600))
    verification_uri = authorization["verification_uri"]
    complete_uri = authorization.get("verification_uri_complete")

    # RFC 8628 section 3.3.1 requires the client to display the user_code even
    # when it offers verification_uri_complete. Keycloak does not echo the code
    # back on the complete-URI path, though — it consumes it from the query
    # string and goes straight to sign-in — so the code is presented here as a
    # manual fallback, not as something to confirm on screen.
    log("\nTo sign in, open this URL in any browser — on this machine or another:\n")
    if complete_uri:
        log(f"    {complete_uri}\n")
        log(f"  That link already carries the code {user_code}, so you will not")
        log("  be asked for it. To type it in by hand instead, open")
        log(f"  {verification_uri} and enter {user_code}\n")
    else:
        log(f"    {verification_uri}\n")
        log(f"  and enter the code:  {user_code}\n")
    log(f"Waiting up to {expires_in}s for approval (polling every {interval}s)...")

    deadline = time.monotonic() + expires_in
    while True:
        time.sleep(interval)
        if time.monotonic() >= deadline:
            raise FreepodError(f"device code expired after {expires_in}s without approval")

        try:
            tokens = post_form(
                endpoints.token_endpoint,
                {
                    "grant_type": DEVICE_GRANT,
                    "client_id": env.client_id,
                    "device_code": device_code,
                    "code_verifier": verifier,
                },
            )
        except OAuthError as exc:
            if exc.code == "authorization_pending":
                if verbose:
                    log("  ...still pending")
                continue
            if exc.code == "slow_down":
                interval += 5
                log(f"  ...server asked us to slow down; polling every {interval}s")
                continue
            if exc.code == "expired_token":
                raise FreepodError(
                    "the device code expired before it was approved — rerun to get a new one"
                ) from None
            if exc.code == "access_denied":
                raise FreepodError("authorization was denied in the browser") from None
            raise

        log("Approved.")
        return tokens


# --------------------------------------------------------------------------
# Session
# --------------------------------------------------------------------------


class Session:
    """Holds the access token for one environment and knows how to renew it.

    The credential behind it comes from the credential helpers, asked again on
    every renewal. This class owns token acquisition only. Interpreting the
    API's responses -- the 401/403 contract -- belongs to `api.py`, which
    drives `refresh()` and `login()` from here.
    """

    def __init__(
        self,
        env: Environment,
        *,
        timeout: int,
        force_flow: Optional[str] = None,
        verbose: bool = False,
    ):
        self.env = env
        self.timeout = timeout
        self.force_flow = force_flow
        self.verbose = verbose
        self.access_token: Optional[str] = None
        self.credential_source = "none"
        self.flow_used: Optional[str] = None
        self.rejected = False

    # -- acquisition ------------------------------------------------------

    def authenticate(self, *, force_login: bool = False, interactive: bool = True) -> None:
        """Redeem a credential from the helpers when possible, else log in.

        With `interactive=False` a missing or rejected credential is an
        `AuthenticationError` rather than a browser prompt, so commands that
        merely *use* a credential never silently start a login.
        """
        if not force_login:
            if self.resolve():
                return
            scope = env_suffix(self.env.name, "for")
            if not interactive:
                if self.rejected:
                    raise AuthenticationError(
                        f"the stored credential{scope} is no longer valid — "
                        f"run `{login_command(self.env.name)}`"
                    )
                raise AuthenticationError(
                    f"not authenticated{scope} — run `{login_command(self.env.name)}`"
                )
            if self.rejected:
                log("Falling back to a full login.")
            else:
                log(f"No stored credential{scope}.")

        self.login()

    def resolve(self) -> bool:
        """Ask the helpers in order and redeem the first usable record.

        A rejected record is erased through every helper and the next helper
        is asked. Any other failure to redeem stops the command: the
        credential may be fine and its endpoint briefly down.
        """
        self.rejected = False
        helpers = credentials.configured_helpers()
        for helper in helpers:
            record = credentials.get(helper, self.env.name)
            if record is None:
                continue
            if self.verbose:
                log(f"Redeeming the credential from `{helper}`.")
            try:
                tokens = redeem(record)
            except CredentialRejected as exc:
                self.rejected = True
                log(f"The credential from `{helper}` was rejected ({exc.code}); erasing it.")
                credentials.erase_everywhere(helpers, record)
                continue
            except FreepodError as exc:
                raise FreepodError(f"cannot redeem the credential from `{helper}`: {exc}") from None

            self.access_token = tokens["access_token"]
            self.credential_source = helper
            self._store_rotated(helpers, record, tokens)
            return True
        return False

    def _store_rotated(self, helpers: List[str], record: Record, tokens: dict) -> None:
        """Hand a rotated refresh token to every helper. Nothing else in a
        token response changes a record, and an access token is never stored."""
        if record.grant_type != "refresh_token":
            return
        rotated = tokens.get("refresh_token")
        if not isinstance(rotated, str) or not rotated or rotated == record.request.get("refresh_token"):
            return
        record = record.with_request(refresh_token=rotated)
        for helper in helpers:
            credentials.store(helper, record)

    def refresh(self) -> bool:
        """Renew the access token by asking the helpers again."""
        return self.resolve()

    def login(self) -> None:
        endpoints = discover(self.env)
        flow, reason = self.choose_flow()
        log(f"Using the {flow} flow — {reason}.")
        self.flow_used = flow

        tokens = (
            loopback_flow(self.env, endpoints, self.timeout, self.verbose)
            if flow == "loopback"
            else device_flow(self.env, endpoints, self.verbose)
        )
        access_token = tokens.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise FreepodError(f"{endpoints.token_endpoint} answered without an access token")
        self.access_token = access_token
        self.credential_source = "fresh login"

        refresh_token = tokens.get("refresh_token")
        if isinstance(refresh_token, str) and refresh_token:
            record = Record(
                self.env.name,
                endpoints.token_endpoint,
                {
                    "grant_type": "refresh_token",
                    "client_id": self.env.client_id,
                    "refresh_token": refresh_token,
                },
            )
            for helper in credentials.configured_helpers():
                credentials.store(helper, record)

    def choose_flow(self) -> Tuple[str, str]:
        if self.force_flow == "loopback":
            return "loopback", "forced with --loopback"
        if self.force_flow == "device":
            return "device", "forced with --device"
        usable, reason = detect_browser()
        return ("loopback", reason) if usable else ("device", reason)
