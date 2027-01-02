"""Shared fixtures: an isolated HOME, and a mock HTTP transport.

Every test runs against a throwaway config directory, so a developer's real
`~/.config/freepod/tokens.json` is never read and never written, and no test
can pass because a credential happened to be lying around.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from typing import Callable, List, Optional

import httpx
import pytest

from freepod.api import ApiClient
from freepod.config import ENVIRONMENTS, Environment


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "posix: asserts POSIX permission bits or file types Windows does not have"
    )


def pytest_collection_modifyitems(config, items):
    if sys.platform != "win32":
        return
    skip = pytest.mark.skip(reason="POSIX-only behavior; Windows has no such permission bits or file type")
    for item in items:
        if "posix" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Point HOME and XDG_CONFIG_HOME at a temp directory, and clear the
    environment variables that would otherwise leak the developer's settings
    into a test."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    # Windows resolves `~` and `Path.home()` from USERPROFILE and ignores HOME.
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.delenv("FREEPOD_ENV", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FREEPOD_NO_SKILL", raising=False)
    monkeypatch.delenv("FREEPOD_NO_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("FREEPOD_CREDENTIAL_HELPER", raising=False)
    monkeypatch.setattr("freepod.credentials.SYSTEM_CONFIG", tmp_path / "etc" / "config.json")
    return home


def refresh_record(environment: str, refresh_token: str, **request) -> "Record":
    """A refresh token record for one of the environments, as a login stores it."""
    from freepod.credentials import Record, legacy_token_endpoint

    return Record(
        environment,
        legacy_token_endpoint(environment),
        {
            "grant_type": "refresh_token",
            "client_id": ENVIRONMENTS[environment].client_id,
            "refresh_token": refresh_token,
            **request,
        },
    )


def store_credential(environment: str, refresh_token: str) -> None:
    """Put a refresh token record for `environment` in the built-in helper."""
    from freepod.credentials import cache_store

    cache_store(refresh_record(environment, refresh_token))


def stored_refresh_token(environment: str) -> Optional[str]:
    """The refresh token the built-in helper holds for `environment`."""
    from freepod.credentials import cache_get

    record = cache_get(environment)
    return record["request"].get("refresh_token") if record else None


DISCOVERY = {
    "issuer": "https://keycloak.freepod.eu/realms/freepod",
    "authorization_endpoint": "https://keycloak.freepod.eu/realms/freepod/protocol/openid-connect/auth",
    "device_authorization_endpoint": (
        "https://keycloak.freepod.eu/realms/freepod/protocol/openid-connect/auth/device"
    ),
    "token_endpoint": "https://keycloak.freepod.eu/realms/freepod/protocol/openid-connect/token",
}


@pytest.fixture
def discovery(monkeypatch):
    """Serve the issuer's discovery document; records the URLs fetched."""
    from freepod import auth

    fetched: List[str] = []
    document = dict(DISCOVERY)

    def get_json(url, timeout=30):
        fetched.append(url)
        if url != f"{DISCOVERY['issuer']}/.well-known/openid-configuration":
            raise AssertionError(f"unexpected GET {url}")
        return document

    monkeypatch.setattr(auth, "get_json", get_json)
    return type("Discovery", (), {"fetched": fetched, "document": document})


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Make every backoff and poll interval instantaneous.

    Patched in `time`, which is what both `api` and `auth` call through.
    """
    monkeypatch.setattr("time.sleep", lambda _seconds: None)


class Recorder:
    """A `MockTransport` handler that records what it was asked."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]):
        self._handler = handler
        self.requests: List[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        request.read()  # materialize the body so a test can assert on it
        self.requests.append(request)
        return self._handler(request)

    @property
    def calls(self) -> int:
        return len(self.requests)

    def paths(self) -> List[str]:
        return [request.url.path for request in self.requests]

    def auth_headers(self) -> List[Optional[str]]:
        return [request.headers.get("authorization") for request in self.requests]


def json_response(status: int, payload) -> httpx.Response:
    """A response the API would produce: JSON body, JSON content type."""
    return httpx.Response(
        status,
        content=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )


def text_response(status: int, body: str = "Forbidden\n") -> httpx.Response:
    """A plain-text response with no challenge: neither the API's nor the edge's refusal shape."""
    return httpx.Response(
        status,
        content=body.encode("utf-8"),
        headers={"Content-Type": "text/plain; charset=utf-8"},
    )


def edge_refusal(status: int, error: str | None = None, body: str = "Sign-in required.\n") -> httpx.Response:
    """A refusal from the platform edge: an RFC 6750 Bearer challenge and a plain-text body."""
    challenge = 'Bearer realm="freepod"' + (f', error="{error}"' if error else "")
    return httpx.Response(
        status,
        content=body.encode("utf-8"),
        headers={"Content-Type": "text/plain; charset=utf-8", "WWW-Authenticate": challenge},
    )


def expired() -> httpx.Response:
    return edge_refusal(401, "invalid_token", "The access token is not valid.\n")


def no_credential() -> httpx.Response:
    return edge_refusal(401)


def outside_group() -> httpx.Response:
    return edge_refusal(403, "insufficient_scope", "This environment is for members of freepod-dev.\n")


def sequence(*responses: httpx.Response) -> Callable[[httpx.Request], httpx.Response]:
    """Return the given responses in order, repeating the last one forever."""
    remaining = list(responses)

    def handler(_request: httpx.Request) -> httpx.Response:
        return remaining.pop(0) if len(remaining) > 1 else remaining[0]

    return handler


class StubSession:
    """Stands in for `auth.Session` in transport tests.

    Records refreshes and logins so a test can assert the bounded-refresh rule
    without reaching Keycloak.
    """

    def __init__(self, *, access_token: str = "token-1", refresh_succeeds: bool = True):
        self.access_token = access_token
        self.credential_source = "stub"
        self.refresh_succeeds = refresh_succeeds
        self.refreshes = 0
        self.logins = 0

    def authenticate(self, force_login: bool = False, interactive: bool = True) -> None:
        """Already holds a credential; commands may call this freely."""
        self.authentications = getattr(self, "authentications", 0) + 1

    def refresh(self) -> bool:
        self.refreshes += 1
        if not self.refresh_succeeds:
            return False
        self.access_token = f"token-{self.refreshes + 1}"
        return True

    def login(self) -> None:
        self.logins += 1
        self.access_token = f"login-token-{self.logins}"


@pytest.fixture
def stub_api(monkeypatch):
    """Replace the command's API client with one on a mock transport.

    Command-level, unlike `make_api`: it patches `Context.client`, so a test
    drives `main([...])` and the command builds its own client as it normally
    would.
    """

    def install(handler):
        from freepod.api import ApiClient
        from freepod.cli import Context

        def client(self, session):
            return ApiClient(
                self.env,
                session,
                client=httpx.Client(transport=httpx.MockTransport(handler)),
                backoff_base=0,
            )

        monkeypatch.setattr(Context, "client", client)

    return install


@pytest.fixture
def cached_credential(monkeypatch):
    """A stored refresh token for `prod`, and a Keycloak that honors it."""
    from freepod import auth

    store_credential("prod", "prod-refresh")
    monkeypatch.setattr(
        auth, "post_form", lambda url, fields, timeout=30: {"access_token": "fresh-at"}
    )


@pytest.fixture
def env() -> Environment:
    return ENVIRONMENTS["prod"]


@pytest.fixture
def dev_env() -> Environment:
    return ENVIRONMENTS["dev"]


@pytest.fixture
def make_api():
    """Build an `ApiClient` wired to a mock transport.

    Returns `(client, recorder, session)` so a test can assert on both the
    requests that went out and the credential work that happened in between.
    """
    created: List[ApiClient] = []

    def factory(handler, *, environment: Optional[Environment] = None, session=None, **kwargs):
        recorder = Recorder(handler)
        transport = httpx.MockTransport(recorder)
        session = session or StubSession()
        api = ApiClient(
            environment or ENVIRONMENTS["prod"],
            session,
            client=httpx.Client(transport=transport),
            backoff_base=0,
            **kwargs,
        )
        created.append(api)
        return api, recorder, session

    yield factory

    for api in created:
        api._client.close()


HELPER_SCRIPT = """\
import json, sys
here = sys.argv[1]
operation = sys.argv[-1]
received = sys.stdin.read()
with open(here + ".log", "a", encoding="utf-8") as log:
    log.write(json.dumps({"operation": operation, "argv": sys.argv[2:], "input": received}) + "\\n")
if operation == "get":
    try:
        with open(here + ".answer", encoding="utf-8") as answer:
            sys.stdout.write(answer.read())
    except FileNotFoundError:
        pass
try:
    with open(here + ".exit", encoding="utf-8") as code:
        sys.exit(int(code.read()))
except FileNotFoundError:
    pass
"""


class FakeHelper:
    """An external credential helper: a Python script run as an absolute
    path, which logs every call and answers `get` from a file."""

    def __init__(self, directory, name: str):
        import shlex
        from pathlib import Path

        self.base = Path(directory) / name
        script = self.base.with_suffix(".py")
        script.write_text(HELPER_SCRIPT, encoding="utf-8")
        self.string = " ".join(shlex.quote(part) for part in (sys.executable, str(script), str(self.base)))

    def answer(self, value) -> "FakeHelper":
        """Answer `get` with a record, a dict, or raw text; None answers nothing."""
        path = self.base.with_name(self.base.name + ".answer")
        if value is None:
            path.unlink(missing_ok=True)
        else:
            if hasattr(value, "to_json"):
                value = value.to_json()
            path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
        return self

    def exit(self, code: int) -> "FakeHelper":
        self.base.with_name(self.base.name + ".exit").write_text(str(code), encoding="utf-8")
        return self

    def calls(self, operation: Optional[str] = None) -> List[dict]:
        path = self.base.with_name(self.base.name + ".log")
        if not path.exists():
            return []
        calls = []
        for line in path.read_text(encoding="utf-8").splitlines():
            call = json.loads(line)
            call["input"] = json.loads(call["input"]) if call["input"] else None
            calls.append(call)
        return [call for call in calls if operation in (None, call["operation"])]

    def operations(self) -> List[str]:
        return [call["operation"] for call in self.calls()]


@pytest.fixture
def fake_helper(tmp_path):
    directory = tmp_path / "helpers"
    directory.mkdir()
    return lambda name="helper": FakeHelper(directory, name)


def write_user_config(helpers) -> None:
    from freepod.config import ensure_config_dir

    path = ensure_config_dir() / "config.json"
    path.write_text(json.dumps({"credential": {"helpers": helpers}}), encoding="utf-8")


BILLING = "https://freepod.eu/settings/billing"

#: On January 20, 2027: the dates the platform sends with a stop because nothing
#: pays for it, and how the client explains them.
PAYMENT_STOPS = [
    (
        {"starts_again_at": "2027-02-01", "kept_until": None},
        "stopped until February 1: this month's free allowance is used up",
        "It starts again by itself.",
    ),
    (
        {"starts_again_at": "2027-01-20", "kept_until": None},
        "stopped: starts again soon",
        "You have a new free allowance, and it starts again by itself.",
    ),
    (
        {"can_start_at": "2027-02-01"},
        "stopped: this month's free allowance is used up",
        "You stopped it yourself, and can start it again from February 1.",
    ),
    (
        {"can_start_at": "2027-01-20"},
        "stopped: you have a new free allowance",
        "You stopped it yourself, and can start it again soon.",
    ),
    (
        {"starts_again_at": None, "kept_until": "2027-01-20"},
        "stopped: your credit is used up",
        f"Its data is kept until January 20, 2027. See {BILLING}",
    ),
    (
        {"starts_again_at": None, "kept_until": "2027-01-19"},
        "stopped: your credit is used up",
        f"Its data was kept until January 19, 2027 and can now be deleted. See {BILLING}",
    ),
    ({}, "stopped: nothing pays for it", f"See {BILLING}"),
]


@pytest.fixture
def payment_today(monkeypatch):
    monkeypatch.setattr("freepod.power._today", lambda: date(2027, 1, 20))
