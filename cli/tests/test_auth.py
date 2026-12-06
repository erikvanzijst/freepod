"""OAuth2 flows, discovery, flow selection, and the session."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import threading
import urllib.parse
import urllib.request

import pytest

from freepod import AuthenticationError, FreepodError
from freepod.auth import (
    OAuthError,
    Session,
    b64url,
    decode_claims,
    detect_browser,
    discover,
    format_claims,
    pkce_pair,
)
from freepod.config import ENVIRONMENTS

from conftest import (
    DISCOVERY,
    refresh_record,
    store_credential,
    stored_refresh_token,
    write_user_config,
)

PROD = ENVIRONMENTS["prod"]
DEV = ENVIRONMENTS["dev"]


def make_jwt(claims: dict) -> str:
    """A structurally valid JWT with a bogus signature — nothing verifies it."""
    header = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    payload = b64url(json.dumps(claims).encode())
    return f"{header}.{payload}.c2lnbmF0dXJl"


# --------------------------------------------------------------------------
# PKCE
# --------------------------------------------------------------------------


def test_pkce_challenge_is_the_s256_of_the_verifier():
    verifier, challenge = pkce_pair()
    assert 43 <= len(verifier) <= 128  # RFC 7636 section 4.1
    expected = b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    assert challenge == expected
    assert "=" not in challenge  # base64url, unpadded


def test_pkce_pairs_are_not_reused():
    assert pkce_pair()[0] != pkce_pair()[0]


# --------------------------------------------------------------------------
# Loopback flow (task 3.1)
# --------------------------------------------------------------------------


def drive_callback(monkeypatch, params_for):
    """Patch `webbrowser.open` to act as the browser Keycloak would redirect.

    The callback is fired from a thread: `loopback_flow` calls `open()` before
    it starts serving, so a blocking request here would deadlock.
    """
    fired = {}

    def opener(url: str) -> bool:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        redirect_uri = query["redirect_uri"][0]
        state = query["state"][0]
        fired["authorization_url"] = url
        fired["query"] = {key: values[0] for key, values in query.items()}

        params = params_for(state)

        def fire():
            target = redirect_uri + "?" + urllib.parse.urlencode(params)
            try:
                urllib.request.urlopen(target, timeout=5).read()
            except Exception:  # pragma: no cover - the assertion is on the flow
                pass

        threading.Thread(target=fire, daemon=True).start()
        return True

    monkeypatch.setattr("freepod.auth.webbrowser.open", opener)
    return fired


def test_a_browser_login_yields_a_credential(discovery, monkeypatch):
    from freepod import auth

    fired = drive_callback(monkeypatch, lambda state: {"code": "the-code", "state": state})
    exchanged = {}

    def fake_post_form(url, fields, timeout=30):
        exchanged.update(fields)
        exchanged["url"] = url
        return {"access_token": "at", "refresh_token": "rt"}

    monkeypatch.setattr(auth, "post_form", fake_post_form)

    tokens = auth.loopback_flow(PROD, discover(PROD), timeout=10)

    assert tokens["access_token"] == "at"
    assert fired["authorization_url"].startswith(DISCOVERY["authorization_endpoint"] + "?")
    assert exchanged["url"] == DISCOVERY["token_endpoint"]
    assert exchanged["grant_type"] == "authorization_code"
    assert exchanged["code"] == "the-code"
    # The verifier accompanies the exchange, and matches the challenge sent.
    challenge = b64url(hashlib.sha256(exchanged["code_verifier"].encode()).digest())
    assert fired["query"]["code_challenge"] == challenge
    assert fired["query"]["code_challenge_method"] == "S256"
    # The redirect must land on exactly /callback: Keycloak relaxes port
    # matching for loopback hosts but matches the path exactly.
    assert exchanged["redirect_uri"].startswith("http://127.0.0.1:")
    assert exchanged["redirect_uri"].endswith("/callback")


def test_a_mismatched_state_is_refused(discovery, monkeypatch):
    from freepod import auth

    drive_callback(monkeypatch, lambda _state: {"code": "the-code", "state": "not-ours"})
    monkeypatch.setattr(
        auth,
        "post_form",
        lambda *a, **k: pytest.fail("the code must not be exchanged after a state mismatch"),
    )

    with pytest.raises(FreepodError, match="state mismatch"):
        auth.loopback_flow(PROD, discover(PROD), timeout=10)


def test_an_authorization_error_on_the_redirect_is_reported(discovery, monkeypatch):
    from freepod import auth

    drive_callback(
        monkeypatch,
        lambda _state: {"error": "access_denied", "error_description": "User said no"},
    )

    with pytest.raises(OAuthError, match="User said no"):
        auth.loopback_flow(PROD, discover(PROD), timeout=10)


def test_the_loopback_wait_is_bounded(discovery, monkeypatch):
    """The listener stops and the command fails rather than hanging."""
    from freepod import auth

    monkeypatch.setattr("freepod.auth.webbrowser.open", lambda _url: False)

    with pytest.raises(FreepodError, match="timed out"):
        auth.loopback_flow(PROD, discover(PROD), timeout=0)


def test_a_non_callback_path_is_not_mistaken_for_the_redirect(discovery, monkeypatch):
    """Browsers speculatively fetch /favicon.ico; it must not end the wait."""
    from freepod import auth

    def opener(url: str) -> bool:
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        redirect_uri = query["redirect_uri"][0]
        state = query["state"][0]
        root = redirect_uri.rsplit("/callback", 1)[0]

        def fire():
            try:
                urllib.request.urlopen(f"{root}/favicon.ico", timeout=5).read()
            except Exception:
                pass  # a 404 is the point
            try:
                target = redirect_uri + "?" + urllib.parse.urlencode(
                    {"code": "the-code", "state": state}
                )
                urllib.request.urlopen(target, timeout=5).read()
            except Exception:  # pragma: no cover
                pass

        threading.Thread(target=fire, daemon=True).start()
        return True

    monkeypatch.setattr("freepod.auth.webbrowser.open", opener)
    monkeypatch.setattr(
        auth, "post_form", lambda *a, **k: {"access_token": "at", "refresh_token": "rt"}
    )

    assert auth.loopback_flow(PROD, discover(PROD), timeout=10)["access_token"] == "at"


# --------------------------------------------------------------------------
# Device flow (task 3.2)
# --------------------------------------------------------------------------


DEVICE_AUTHORIZATION = {
    "device_code": "dc",
    "user_code": "ABCD-EFGH",
    "verification_uri": "https://keycloak.freepod.eu/realms/freepod/device",
    "verification_uri_complete": (
        "https://keycloak.freepod.eu/realms/freepod/device?user_code=ABCD-EFGH"
    ),
    "interval": 5,
    "expires_in": 600,
}


def device_post_form(monkeypatch, poll_results):
    """Patch `post_form` for a device run: one authorization, then polls."""
    from freepod import auth

    calls = []
    remaining = list(poll_results)

    def fake_post_form(url, fields, timeout=30):
        calls.append({**fields, "url": url})
        if fields.get("scope"):  # the device authorization request
            return dict(DEVICE_AUTHORIZATION)
        outcome = remaining.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(auth, "post_form", fake_post_form)
    return calls


def test_a_headless_host_obtains_a_credential(discovery, monkeypatch):
    from freepod import auth

    calls = device_post_form(monkeypatch, [{"access_token": "at", "refresh_token": "rt"}])

    tokens = auth.device_flow(DEV, discover(DEV))

    assert tokens["refresh_token"] == "rt"
    assert calls[0]["url"] == DISCOVERY["device_authorization_endpoint"]
    assert calls[1]["url"] == DISCOVERY["token_endpoint"]
    # Keycloak enforces PKCE on the device endpoint, which RFC 8628 does not
    # require; omitting the challenge fails with "Missing parameter".
    assert calls[0]["code_challenge_method"] == "S256"
    challenge = calls[0]["code_challenge"]
    # ...and the verifier must accompany every poll, not just the first.
    verifier = calls[1]["code_verifier"]
    assert b64url(hashlib.sha256(verifier.encode()).digest()) == challenge


def test_pending_approval_is_not_an_error(discovery, monkeypatch):
    from freepod import auth

    calls = device_post_form(
        monkeypatch,
        [
            OAuthError("pending", code="authorization_pending"),
            OAuthError("pending", code="authorization_pending"),
            {"access_token": "at", "refresh_token": "rt"},
        ],
    )

    assert auth.device_flow(DEV, discover(DEV))["access_token"] == "at"
    assert len(calls) == 4  # one authorization + three polls
    # Every poll carries the same verifier.
    verifiers = {call["code_verifier"] for call in calls[1:]}
    assert len(verifiers) == 1


def test_a_slow_down_response_widens_the_interval(discovery, monkeypatch, capsys):
    from freepod import auth

    device_post_form(
        monkeypatch,
        [
            OAuthError("slow down", code="slow_down"),
            {"access_token": "at", "refresh_token": "rt"},
        ],
    )

    auth.device_flow(DEV, discover(DEV))

    stderr = capsys.readouterr().err
    assert "polling every 5s" in stderr  # the interval it started at
    assert "polling every 10s" in stderr  # widened by the slow_down


def test_an_expired_device_code_is_explained(discovery, monkeypatch):
    from freepod import auth

    device_post_form(monkeypatch, [OAuthError("expired", code="expired_token")])

    with pytest.raises(FreepodError, match="expired"):
        auth.device_flow(DEV, discover(DEV))


def test_a_denied_authorization_is_explained(discovery, monkeypatch):
    from freepod import auth

    device_post_form(monkeypatch, [OAuthError("denied", code="access_denied")])

    with pytest.raises(FreepodError, match="denied"):
        auth.device_flow(DEV, discover(DEV))


def test_the_user_code_is_displayed_even_with_a_complete_uri(discovery, monkeypatch, capsys):
    """RFC 8628 section 3.3.1 requires it, and Keycloak does not echo it back."""
    from freepod import auth

    device_post_form(monkeypatch, [{"access_token": "at", "refresh_token": "rt"}])
    auth.device_flow(DEV, discover(DEV))

    stderr = capsys.readouterr().err
    assert "ABCD-EFGH" in stderr
    assert DEVICE_AUTHORIZATION["verification_uri_complete"] in stderr


# --------------------------------------------------------------------------
# Flow selection (task 3.3)
# --------------------------------------------------------------------------


def test_a_container_selects_the_device_flow(monkeypatch):
    monkeypatch.setattr("freepod.auth.os.path.exists", lambda path: path == "/.dockerenv")
    usable, reason = detect_browser()
    assert usable is False
    assert "container" in reason


def test_a_linux_host_with_no_display_selects_the_device_flow(monkeypatch):
    monkeypatch.setattr("freepod.auth.os.path.exists", lambda _path: False)
    monkeypatch.setattr("freepod.auth.sys.platform", "linux")
    monkeypatch.setattr("builtins.open", _raise_oserror(), raising=False)
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER"):
        monkeypatch.delenv(name, raising=False)

    usable, reason = detect_browser()
    assert usable is False
    assert "DISPLAY" in reason


def _raise_oserror():
    def opener(*args, **kwargs):
        raise OSError("no /proc here")

    return opener


@pytest.mark.parametrize("forced", ["loopback", "device"])
def test_the_flow_choice_can_be_forced(forced, monkeypatch):
    monkeypatch.setattr(
        "freepod.auth.detect_browser",
        lambda: pytest.fail("detection must not run when the flow is forced"),
    )
    session = Session(PROD, timeout=10, force_flow=forced)
    flow, reason = session.choose_flow()
    assert flow == forced
    assert "forced" in reason


def test_detection_decides_when_the_flow_is_not_forced(monkeypatch):
    monkeypatch.setattr("freepod.auth.detect_browser", lambda: (True, "browser available (test)"))
    flow, reason = Session(PROD, timeout=10).choose_flow()
    assert flow == "loopback"
    assert "browser available" in reason


# --------------------------------------------------------------------------
# Session: resolution through the helpers
# --------------------------------------------------------------------------


def redeemer(monkeypatch, outcomes=None, posted=None):
    """Patch `post_form` to redeem by refresh token or client id.

    `outcomes` maps a refresh token (or client id) to the response or the
    exception it gets; anything not listed yields `at-<token>`.
    """
    from freepod import auth

    outcomes = outcomes or {}
    posted = posted if posted is not None else []

    def fake_post_form(url, fields, timeout=30):
        posted.append({"url": url, **fields})
        key = fields.get("refresh_token") or fields.get("client_id")
        outcome = outcomes.get(key, {"access_token": f"at-{key}"})
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(auth, "post_form", fake_post_form)
    return posted


def rejected():
    return OAuthError("Token is not active", code="invalid_grant", status=400)


def test_a_later_command_reuses_the_stored_credential(monkeypatch):
    store_credential("prod", "prod-refresh")
    posted = redeemer(monkeypatch)
    monkeypatch.setattr(
        Session, "login", lambda self: pytest.fail("a stored credential must not prompt a login")
    )

    session = Session(PROD, timeout=10)
    session.authenticate()

    assert session.access_token == "at-prod-refresh"
    assert session.credential_source == "store"
    assert posted == [
        {
            "url": "https://keycloak.freepod.eu/realms/freepod/protocol/openid-connect/token",
            "grant_type": "refresh_token",
            "client_id": "freepod-cli-prod",
            "refresh_token": "prod-refresh",
        }
    ]


def test_the_first_usable_answer_wins(monkeypatch, fake_helper):
    first = fake_helper("first").answer(refresh_record("prod", "first-refresh"))
    second = fake_helper("second").answer(refresh_record("prod", "second-refresh"))
    write_user_config([first.string, second.string])
    redeemer(monkeypatch)

    session = Session(PROD, timeout=10)
    session.authenticate(interactive=False)

    assert session.access_token == "at-first-refresh"
    assert session.credential_source == first.string
    assert first.calls("get")[0]["input"] == {"environment": "prod"}
    assert second.calls() == []


def test_an_empty_answer_passes_to_the_next_helper(monkeypatch, fake_helper, capsys):
    silent = fake_helper("silent")
    answering = fake_helper("answering").answer(refresh_record("prod", "r"))
    write_user_config([silent.string, answering.string])
    redeemer(monkeypatch)

    session = Session(PROD, timeout=10)
    session.authenticate(interactive=False)

    assert session.credential_source == answering.string
    assert "Warning" not in capsys.readouterr().err


def test_a_record_for_another_environment_is_never_sent(monkeypatch, fake_helper, capsys):
    production = fake_helper("production").answer(refresh_record("prod", "PROD-SECRET"))
    development = fake_helper("development").answer(refresh_record("dev", "dev-refresh"))
    write_user_config([production.string, development.string])
    posted = redeemer(monkeypatch)

    session = Session(DEV, timeout=10)
    session.authenticate(interactive=False)

    assert [call["refresh_token"] for call in posted] == ["dev-refresh"]
    assert session.credential_source == development.string
    warning = [line for line in capsys.readouterr().err.splitlines() if "Warning" in line]
    assert len(warning) == 1
    assert production.string in warning[0]
    assert "'prod'" in warning[0] and "'dev'" in warning[0]
    assert "PROD-SECRET" not in warning[0]
    assert "keycloak" not in warning[0]


def test_a_rejected_record_is_erased_everywhere_and_gives_way(monkeypatch, fake_helper):
    stale = refresh_record("prod", "stale-refresh")
    first = fake_helper("first").answer(stale)
    second = fake_helper("second").answer(refresh_record("prod", "good-refresh"))
    write_user_config([first.string, second.string])
    redeemer(monkeypatch, {"stale-refresh": rejected()})

    session = Session(PROD, timeout=10)
    session.authenticate(interactive=False)

    assert session.access_token == "at-good-refresh"
    assert session.credential_source == second.string
    for helper in (first, second):
        assert [call["input"] for call in helper.calls("erase")] == [stale.to_json()]


@pytest.mark.parametrize("code, status", [("invalid_grant", 400), ("invalid_client", 401)])
def test_both_rejection_codes_erase_the_record(monkeypatch, code, status):
    store_credential("prod", "stale-refresh")
    redeemer(monkeypatch, {"stale-refresh": OAuthError("no", code=code, status=status)})

    assert Session(PROD, timeout=10).resolve() is False
    assert stored_refresh_token("prod") is None


@pytest.mark.parametrize(
    "failure",
    [
        OAuthError("HTTP 503 from token endpoint", status=503),
        OAuthError("invalid_request", code="invalid_request", status=400),
        FreepodError("cannot reach the token endpoint"),
        {"token_type": "Bearer"},
    ],
    ids=["5xx", "other-oauth-error", "unreachable", "no-access-token"],
)
def test_any_other_failure_stops_and_erases_nothing(monkeypatch, fake_helper, failure):
    first = fake_helper("first").answer(refresh_record("prod", "flaky-refresh"))
    second = fake_helper("second").answer(refresh_record("prod", "good-refresh"))
    write_user_config(["store", first.string, second.string])
    store_credential("prod", "flaky-refresh")
    redeemer(monkeypatch, {"flaky-refresh": failure})

    with pytest.raises(FreepodError, match="cannot redeem the credential from `store`"):
        Session(PROD, timeout=10).authenticate()

    assert stored_refresh_token("prod") == "flaky-refresh"
    assert first.operations() == []
    assert second.operations() == []


def test_a_rotated_refresh_token_reaches_every_helper(monkeypatch, fake_helper):
    other = fake_helper("other")
    write_user_config(["store", other.string])
    store_credential("prod", "old-refresh")
    redeemer(monkeypatch, {"old-refresh": {"access_token": "at", "refresh_token": "new-refresh"}})

    session = Session(PROD, timeout=10)
    session.authenticate(interactive=False)

    assert stored_refresh_token("prod") == "new-refresh"
    assert [call["input"] for call in other.calls("store")] == [
        refresh_record("prod", "new-refresh").to_json()
    ]


@pytest.mark.parametrize(
    "response",
    [{"access_token": "at"}, {"access_token": "at", "refresh_token": "same-refresh"}],
    ids=["omitted", "unchanged"],
)
def test_an_unchanged_refresh_token_is_not_stored(monkeypatch, fake_helper, response):
    other = fake_helper("other").answer(refresh_record("prod", "same-refresh"))
    write_user_config([other.string])
    redeemer(monkeypatch, {"same-refresh": response})

    Session(PROD, timeout=10).authenticate(interactive=False)

    assert other.operations() == ["get"]


def test_a_client_credentials_record_is_never_stored(monkeypatch, fake_helper, tmp_path):
    provisioned = {
        "environment": "prod",
        "token_endpoint": "https://freepod.eu/api/oauth/token",
        "request": {"grant_type": "client_credentials", "client_id": "fpd-1", "client_secret": "s3"},
    }
    helper = fake_helper("provisioned").answer(provisioned)
    write_user_config(["store", helper.string])
    posted = redeemer(
        monkeypatch,
        {"fpd-1": {"access_token": "ACCESS-TOKEN-VALUE", "refresh_token": "ignored"}},
    )

    session = Session(PROD, timeout=10)
    session.authenticate(interactive=False)

    assert session.access_token == "ACCESS-TOKEN-VALUE"
    assert posted == [{"url": provisioned["token_endpoint"], **provisioned["request"]}]
    assert helper.operations() == ["get"]
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"ACCESS-TOKEN-VALUE" not in path.read_bytes(), path


def test_renewing_asks_the_helpers_again(monkeypatch, fake_helper):
    helper = fake_helper().answer(refresh_record("prod", "first"))
    write_user_config([helper.string])
    redeemer(monkeypatch)

    session = Session(PROD, timeout=10)
    session.authenticate(interactive=False)
    helper.answer(refresh_record("prod", "second"))

    assert session.refresh() is True
    assert session.access_token == "at-second"


def test_a_rejected_credential_falls_back_to_a_full_login(monkeypatch):
    store_credential("prod", "stale-refresh")
    redeemer(monkeypatch, {"stale-refresh": rejected()})
    logins = []
    monkeypatch.setattr(Session, "login", lambda self: logins.append(True))

    Session(PROD, timeout=10).authenticate()

    assert logins == [True]
    assert stored_refresh_token("prod") is None


def test_a_non_interactive_session_refuses_rather_than_logging_in(monkeypatch):
    monkeypatch.setattr(
        Session, "login", lambda self: pytest.fail("whoami must not open a browser")
    )
    session = Session(PROD, timeout=10)

    with pytest.raises(AuthenticationError, match="not authenticated"):
        session.authenticate(interactive=False)


def test_a_rejection_on_an_earlier_resolve_is_not_reported_later(monkeypatch, fake_helper):
    """Only the latest resolve decides between "no longer valid" and "not
    authenticated"."""
    serving = fake_helper("serving").answer(refresh_record("prod", "good-refresh"))
    write_user_config(["store", serving.string])
    store_credential("prod", "stale-refresh")
    redeemer(monkeypatch, {"stale-refresh": rejected()})
    session = Session(PROD, timeout=10)
    session.authenticate(interactive=False)
    assert session.rejected is True

    serving.answer(None)

    with pytest.raises(AuthenticationError, match="not authenticated"):
        session.authenticate(interactive=False)


def test_a_non_interactive_session_reports_a_rejected_credential(monkeypatch):
    store_credential("prod", "stale-refresh")
    redeemer(monkeypatch, {"stale-refresh": rejected()})
    monkeypatch.setattr(
        Session, "login", lambda self: pytest.fail("whoami must not open a browser")
    )

    with pytest.raises(AuthenticationError, match="no longer valid"):
        Session(PROD, timeout=10).authenticate(interactive=False)


# --------------------------------------------------------------------------
# Entries written by earlier clients
# --------------------------------------------------------------------------


def write_version_1_cache():
    from freepod.config import ensure_config_dir, token_cache_path

    ensure_config_dir()
    token_cache_path().write_text(
        json.dumps(
            {
                "version": 1,
                "environments": {
                    "prod": {
                        "client_id": "freepod-cli-prod",
                        "refresh_token": "v1-refresh",
                        "stored_at": 1700000000,
                    },
                    "dev": {
                        "client_id": "freepod-cli-dev",
                        "refresh_token": "v1-dev-refresh",
                        "stored_at": 1700000000,
                    },
                },
            }
        ),
        encoding="utf-8",
    )


def test_an_entry_from_an_earlier_client_is_redeemed_and_rewritten(monkeypatch):
    from freepod.config import token_cache_path

    write_version_1_cache()
    posted = redeemer(
        monkeypatch, {"v1-refresh": {"access_token": "at", "refresh_token": "rotated"}}
    )
    monkeypatch.setattr(Session, "login", lambda self: pytest.fail("no login after an upgrade"))

    Session(PROD, timeout=10).authenticate(interactive=False)

    assert posted[0]["url"] == DISCOVERY["token_endpoint"]
    assert posted[0]["client_id"] == "freepod-cli-prod"
    cache = json.loads(token_cache_path().read_text(encoding="utf-8"))
    assert cache["version"] == 2
    entry = dict(cache["environments"]["prod"])
    entry.pop("stored_at")
    assert entry == refresh_record("prod", "rotated").to_json()
    # The other environment's earlier entry is left as it was, and still read.
    assert cache["environments"]["dev"]["refresh_token"] == "v1-dev-refresh"
    assert stored_refresh_token("dev") == "v1-dev-refresh"


# --------------------------------------------------------------------------
# Login: discovery and storing
# --------------------------------------------------------------------------


def logged_in(monkeypatch, tokens=None):
    """Make the loopback flow succeed without a browser."""
    from freepod import auth

    flows = []

    def flow(env, endpoints, timeout, verbose=False):
        flows.append(endpoints)
        return tokens or {"access_token": "login-at", "refresh_token": "login-refresh"}

    monkeypatch.setattr(auth, "loopback_flow", flow)
    monkeypatch.setattr(auth, "detect_browser", lambda: (True, "browser available (test)"))
    return flows


def test_a_login_discovers_its_endpoints_once(monkeypatch, discovery, fake_helper):
    discovery.document["token_endpoint"] = "https://keycloak.freepod.eu/elsewhere/token"
    helper = fake_helper()
    write_user_config([helper.string])
    flows = logged_in(monkeypatch)

    session = Session(PROD, timeout=10)
    session.authenticate(force_login=True)

    assert discovery.fetched == [
        "https://keycloak.freepod.eu/realms/freepod/.well-known/openid-configuration"
    ]
    assert flows[0].token_endpoint == "https://keycloak.freepod.eu/elsewhere/token"
    assert session.credential_source == "fresh login"
    # The record names the endpoint that issued its token.
    (stored,) = helper.calls("store")
    assert stored["input"]["token_endpoint"] == "https://keycloak.freepod.eu/elsewhere/token"


def test_a_login_is_stored_through_the_built_in_helper(monkeypatch, discovery):
    logged_in(monkeypatch)

    Session(PROD, timeout=10).authenticate(force_login=True)

    assert stored_refresh_token("prod") == "login-refresh"
    assert stored_refresh_token("dev") is None


def test_a_login_reaches_every_configured_helper(monkeypatch, discovery, fake_helper):
    first, second = fake_helper("first"), fake_helper("second")
    write_user_config([first.string, second.string])
    logged_in(monkeypatch)

    Session(DEV, timeout=10).authenticate(force_login=True)

    expected = refresh_record("dev", "login-refresh").to_json()
    for helper in (first, second):
        assert [call["input"] for call in helper.calls("store")] == [expected]


def test_an_unreachable_issuer_fails_the_login(monkeypatch):
    from freepod import auth

    def unreachable(url, timeout=30):
        raise FreepodError(f"cannot reach {url}: connection refused")

    monkeypatch.setattr(auth, "get_json", unreachable)
    monkeypatch.setattr(auth, "loopback_flow", lambda *a, **k: pytest.fail("no flow may start"))
    monkeypatch.setattr(auth, "device_flow", lambda *a, **k: pytest.fail("no flow may start"))

    with pytest.raises(FreepodError, match="https://keycloak.freepod.eu/realms/freepod"):
        Session(PROD, timeout=10, force_flow="device").authenticate(force_login=True)


def test_a_discovery_document_without_the_flow_s_endpoint_fails(monkeypatch, discovery):
    from freepod import auth

    del discovery.document["device_authorization_endpoint"]
    monkeypatch.setattr(auth, "post_form", lambda *a, **k: pytest.fail("no flow may start"))

    with pytest.raises(FreepodError, match="device_authorization_endpoint") as raised:
        Session(PROD, timeout=10, force_flow="device").authenticate(force_login=True)
    assert "https://keycloak.freepod.eu/realms/freepod" in str(raised.value)


# --------------------------------------------------------------------------
# Tokens are never displayed (task 3.5)
# --------------------------------------------------------------------------


def test_claims_are_decoded_without_verification():
    token = make_jwt({"email": "erik@example.com", "aud": "freepod-api"})
    assert decode_claims(token)["email"] == "erik@example.com"


def test_an_undecodable_token_yields_no_claims():
    assert decode_claims("not-a-jwt") == {}


def test_the_claims_display_never_contains_the_token():
    token = make_jwt({"email": "erik@example.com", "sub": "abc", "exp": 4102444800})
    rendered = format_claims(token)

    assert "erik@example.com" in rendered
    assert token not in rendered
    for segment in token.split("."):
        assert segment not in rendered


def test_no_token_reaches_the_output_of_a_full_login(discovery, monkeypatch, capsys):
    """The strongest form of the rule: run a login and grep both streams."""
    from freepod import auth

    access_token = make_jwt({"email": "erik@example.com", "exp": 4102444800})
    refresh_token = "REFRESH-SECRET-VALUE"

    drive_callback(monkeypatch, lambda state: {"code": "the-code", "state": state})
    monkeypatch.setattr(
        auth,
        "post_form",
        lambda *a, **k: {"access_token": access_token, "refresh_token": refresh_token},
    )
    monkeypatch.setattr(auth, "detect_browser", lambda: (True, "browser available (test)"))

    session = Session(PROD, timeout=10, verbose=True)
    session.authenticate()
    print(format_claims(session.access_token), file=__import__("sys").stderr)

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert access_token not in combined
    assert refresh_token not in combined
    assert "erik@example.com" in combined  # the claims themselves are fine
