"""Credential helpers: records, redemption, configuration, invocation, and the
built-in `store`."""

from __future__ import annotations

import json
import os
import shlex
import stat
import sys
import urllib.parse

import httpx
import pytest

from freepod import FreepodError, credentials
from freepod.auth import CredentialRejected, redeem
from freepod.config import config_dir, ensure_config_dir, token_cache_path
from freepod.credentials import (
    HelperError,
    Record,
    RecordError,
    cache_erase,
    cache_get,
    cache_store,
    command,
    configured_helpers,
    parse_record,
)

from conftest import json_response, refresh_record, write_user_config

posix_shell = pytest.mark.skipif(sys.platform == "win32", reason="`!` helpers need a POSIX shell")

RECORD = {
    "environment": "prod",
    "token_endpoint": "https://keycloak.freepod.eu/realms/freepod/protocol/openid-connect/token",
    "request": {"grant_type": "refresh_token", "client_id": "freepod-cli-prod", "refresh_token": "rt"},
}


def with_changes(**changes):
    record = json.loads(json.dumps(RECORD))
    for key, value in changes.items():
        if value is None:
            record.pop(key, None)
        else:
            record[key] = value
    return record


# --------------------------------------------------------------------------
# Records (task 1.1)
# --------------------------------------------------------------------------


def test_a_complete_record_parses():
    record = parse_record(RECORD)
    assert record == Record("prod", RECORD["token_endpoint"], RECORD["request"])


@pytest.mark.parametrize(
    "record, reason",
    [
        ([], "not a JSON object"),
        (with_changes(environment=None), "no environment"),
        (with_changes(token_endpoint=None), "no token endpoint"),
        (with_changes(request=None), "no request"),
        (with_changes(request={"client_id": "x"}), "no grant_type"),
        (with_changes(request={"grant_type": "refresh_token", "n": 1}), "not a string"),
        (with_changes(token_endpoint="http://example.com/token"), "not https"),
        (with_changes(token_endpoint="ftp://example.com/token"), "not https"),
        (with_changes(token_endpoint="/token"), "not an absolute URL"),
    ],
)
def test_an_incomplete_or_insecure_record_is_refused(record, reason):
    with pytest.raises(RecordError, match=reason) as raised:
        parse_record(record)
    assert "rt" not in str(raised.value).split()


@pytest.mark.parametrize(
    "endpoint", ["http://127.0.0.1:8080/token", "http://localhost/token", "http://[::1]:9/token"]
)
def test_plain_http_is_accepted_on_loopback(endpoint):
    assert parse_record(with_changes(token_endpoint=endpoint)).token_endpoint == endpoint


# --------------------------------------------------------------------------
# Redemption (task 1.2), through post_form and a mock transport
# --------------------------------------------------------------------------


@pytest.fixture
def token_endpoint(monkeypatch):
    """Route `httpx.post` through a mock transport; returns the request log
    and a setter for the response."""
    requests = []
    state = {"response": json_response(200, {"access_token": "at"})}

    def handler(request: httpx.Request) -> httpx.Response:
        request.read()
        requests.append(request)
        return state["response"]

    def post(url, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            return client.post(url, **kwargs)

    monkeypatch.setattr("freepod.auth.httpx.post", post)

    def respond(response):
        state["response"] = response

    return type("TokenEndpoint", (), {"requests": requests, "respond": staticmethod(respond)})


def posted_form(request: httpx.Request) -> dict:
    return dict(urllib.parse.parse_qsl(request.content.decode("ascii")))


def test_a_refresh_token_record_is_posted_as_a_form(token_endpoint):
    tokens = redeem(parse_record(RECORD))

    assert tokens["access_token"] == "at"
    (request,) = token_endpoint.requests
    assert str(request.url) == RECORD["token_endpoint"]
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert posted_form(request) == RECORD["request"]


def test_a_client_credentials_record_is_posted_as_a_form(token_endpoint):
    record = {
        "environment": "prod",
        "token_endpoint": "https://freepod.eu/api/oauth/token",
        "request": {"grant_type": "client_credentials", "client_id": "fpd", "client_secret": "s"},
    }
    assert redeem(parse_record(record))["access_token"] == "at"
    (request,) = token_endpoint.requests
    assert str(request.url) == record["token_endpoint"]
    assert posted_form(request) == record["request"]


def test_unknown_members_are_never_sent(token_endpoint):
    record = with_changes(stored_at=1765000000, note="UNKNOWN-TOP-LEVEL")

    redeem(parse_record(record))

    body = token_endpoint.requests[0].content.decode("ascii")
    assert "UNKNOWN-TOP-LEVEL" not in body
    assert "stored_at" not in body
    assert "1765000000" not in body


@pytest.mark.parametrize("code, status", [("invalid_grant", 400), ("invalid_client", 401)])
def test_a_rejection_is_classified(token_endpoint, code, status):
    token_endpoint.respond(json_response(status, {"error": code, "error_description": "no"}))
    with pytest.raises(CredentialRejected) as raised:
        redeem(parse_record(RECORD))
    assert raised.value.code == code


def test_a_server_error_is_not_a_rejection(token_endpoint):
    token_endpoint.respond(httpx.Response(503, content=b"down"))
    with pytest.raises(FreepodError) as raised:
        redeem(parse_record(RECORD))
    assert not isinstance(raised.value, CredentialRejected)


def test_an_invalid_grant_on_a_server_error_is_not_a_rejection(token_endpoint):
    token_endpoint.respond(json_response(500, {"error": "invalid_grant"}))
    with pytest.raises(FreepodError) as raised:
        redeem(parse_record(RECORD))
    assert not isinstance(raised.value, CredentialRejected)


def test_a_success_without_an_access_token_is_an_error(token_endpoint):
    token_endpoint.respond(json_response(200, {"token_type": "Bearer"}))
    with pytest.raises(FreepodError, match="without an access token") as raised:
        redeem(parse_record(RECORD))
    assert not isinstance(raised.value, CredentialRejected)


# --------------------------------------------------------------------------
# Configuration (task 2.1)
# --------------------------------------------------------------------------


def write_system_config(helpers):
    credentials.SYSTEM_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    credentials.SYSTEM_CONFIG.write_text(
        json.dumps({"credential": {"helpers": helpers}}), encoding="utf-8"
    )


def test_an_unconfigured_client_uses_the_built_in_helper():
    assert configured_helpers() == ["store"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows reads no system file")
def test_system_and_user_lists_are_concatenated():
    write_system_config(["store"])
    write_user_config(["keychain"])
    assert configured_helpers() == ["store", "keychain"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows reads no system file")
def test_an_empty_entry_resets_the_list():
    write_system_config(["store"])
    write_user_config(["", "keychain"])
    assert configured_helpers() == ["keychain"]


def test_a_reset_at_the_end_leaves_the_default():
    write_user_config(["keychain", ""])
    assert configured_helpers() == ["store"]


def test_a_configured_list_without_the_cache_does_not_use_it(monkeypatch):
    write_user_config(["keychain"])
    assert configured_helpers() == ["keychain"]


def test_the_system_file_is_not_read_on_windows(monkeypatch):
    write_system_config(["from-etc"])
    monkeypatch.setattr("freepod.credentials.sys.platform", "win32")
    assert configured_helpers() == ["store"]


def test_the_environment_variable_replaces_the_configured_helpers(monkeypatch):
    write_system_config(["store"])
    write_user_config(["store", "keychain"])
    monkeypatch.setenv("FREEPOD_CREDENTIAL_HELPER", '!printf %s "$FREEPOD_CREDENTIAL"')
    assert configured_helpers() == ['!printf %s "$FREEPOD_CREDENTIAL"']


def test_an_empty_environment_variable_is_ignored(monkeypatch):
    write_user_config(["keychain"])
    monkeypatch.setenv("FREEPOD_CREDENTIAL_HELPER", "")
    assert configured_helpers() == ["keychain"]


def test_unknown_configuration_members_are_ignored():
    ensure_config_dir()
    (config_dir() / "config.json").write_text(
        json.dumps({"later": True, "credential": {"helpers": ["keychain"], "other": 1}}),
        encoding="utf-8",
    )
    assert configured_helpers() == ["keychain"]


@pytest.mark.parametrize(
    "content, reason",
    [
        ("{not json", "not valid JSON"),
        ("[]", "JSON object"),
        ('{"credential": []}', "`credential`"),
        ('{"credential": {"helpers": "store"}}', "`credential.helpers`"),
        ('{"credential": {"helpers": [1]}}', "`credential.helpers`"),
    ],
)
def test_a_malformed_configuration_file_is_refused_by_name(content, reason):
    ensure_config_dir()
    path = config_dir() / "config.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(FreepodError, match=reason) as raised:
        configured_helpers()
    assert str(path) in str(raised.value)


def test_a_malformed_configuration_fails_a_command_that_needs_a_credential(capsys):
    from freepod import EXIT_ERROR
    from freepod.cli import main

    ensure_config_dir()
    path = config_dir() / "config.json"
    path.write_text("{not json", encoding="utf-8")

    assert main(["whoami"]) == EXIT_ERROR
    assert str(path) in capsys.readouterr().err


def test_the_documented_example_resolves_as_described():
    """The `config.json` example in the README and the CLI reference."""
    ensure_config_dir()
    (config_dir() / "config.json").write_text(
        '{"credential": {"helpers": ["store", "!cat /run/secrets/freepod/credential.json"]}}',
        encoding="utf-8",
    )
    helpers = configured_helpers()
    assert helpers == ["store", "!cat /run/secrets/freepod/credential.json"]
    assert command(helpers[0], "get") is None


# --------------------------------------------------------------------------
# Resolving a helper string (task 2.2)
# --------------------------------------------------------------------------


def test_store_is_the_built_in_helper():
    assert command("store", "get") is None


def test_the_built_in_name_takes_no_arguments(monkeypatch, capsys):
    monkeypatch.setattr(
        "freepod.credentials.shutil.which",
        lambda name: pytest.fail(f"{name} must not be looked up"),
    )
    with pytest.raises(HelperError, match="takes no arguments"):
        command("store --file /tmp/creds.json", "get")

    assert credentials.get("store --file /tmp/creds.json", "prod") is None
    assert "store --file /tmp/creds.json" in capsys.readouterr().err


def test_a_bare_name_runs_a_helper_on_the_path(monkeypatch):
    monkeypatch.setattr(
        "freepod.credentials.shutil.which",
        lambda name: f"/usr/local/bin/{name}" if name == "freepod-credential-keychain" else None,
    )
    assert command("keychain --service 'free pod'", "store") == [
        "/usr/local/bin/freepod-credential-keychain",
        "--service",
        "free pod",
        "store",
    ]


@pytest.mark.skipif(sys.platform == "win32", reason="a POSIX absolute path; Windows has its own test")
def test_an_absolute_path_runs_as_given():
    assert command("/opt/bin/fp-cred --profile ci", "erase") == [
        "/opt/bin/fp-cred",
        "--profile",
        "ci",
        "erase",
    ]


def test_a_windows_path_is_written_with_forward_slashes(monkeypatch):
    monkeypatch.setattr("freepod.credentials.sys.platform", "win32")
    assert command("C:/tools/fp-cred.exe --profile ci", "get") == [
        "C:/tools/fp-cred.exe",
        "--profile",
        "ci",
        "get",
    ]


def test_a_backslash_is_an_escape(monkeypatch):
    monkeypatch.setattr("freepod.credentials.sys.platform", "win32")
    assert command(r"'C:\tools\fp.exe' --x", "get") == [r"C:\tools\fp.exe", "--x", "get"]


def test_a_snippet_runs_through_the_shell_without_the_operation_appended(monkeypatch):
    monkeypatch.setattr("freepod.credentials.sys.platform", "linux")
    assert command("!cat /run/secrets/freepod/credential.json", "get") == [
        "sh",
        "-c",
        "cat /run/secrets/freepod/credential.json",
        "freepod-credential",
        "get",
    ]


def test_a_snippet_is_refused_on_windows(monkeypatch, capsys):
    monkeypatch.setattr("freepod.credentials.sys.platform", "win32")
    with pytest.raises(HelperError, match="unsupported on Windows"):
        command("!cat x", "get")

    assert credentials.get("!cat x", "prod") is None
    assert "unsupported on Windows" in capsys.readouterr().err


def test_a_missing_helper_is_skipped_with_a_warning(monkeypatch, capsys):
    monkeypatch.setattr("freepod.credentials.shutil.which", lambda _name: None)
    assert credentials.get("nonexistent", "prod") is None
    err = capsys.readouterr().err
    assert "`nonexistent`" in err
    assert "freepod-credential-nonexistent" in err


def test_a_missing_absolute_path_is_skipped_with_a_warning(tmp_path, capsys):
    missing = (tmp_path / "nope").as_posix()
    assert credentials.get(missing, "prod") is None
    assert missing in capsys.readouterr().err


# --------------------------------------------------------------------------
# Running a helper (task 2.3)
# --------------------------------------------------------------------------


def test_a_get_request_names_the_environment(fake_helper):
    helper = fake_helper().answer(refresh_record("dev", "r"))

    record = credentials.get(helper.string, "dev")

    assert record == refresh_record("dev", "r")
    (call,) = helper.calls()
    assert call["argv"][-1] == "get"
    assert call["input"] == {"environment": "dev"}


def test_store_and_erase_send_the_record_and_ignore_output(fake_helper):
    helper = fake_helper().answer("this output is ignored")
    record = refresh_record("prod", "r")

    credentials.store(helper.string, record)
    assert credentials.erase(helper.string, record) is False

    assert helper.operations() == ["store", "erase"]
    assert all(call["input"] == record.to_json() for call in helper.calls())


@posix_shell
def test_a_helper_that_ignores_stdin_cannot_deadlock(tmp_path):
    mounted = tmp_path / "credential.json"
    mounted.write_text(json.dumps(RECORD), encoding="utf-8")

    record = credentials.get(f"!cat {shlex.quote(str(mounted))}", "prod")

    assert record == parse_record(RECORD)


@posix_shell
def test_a_snippet_that_prints_a_variable_answers_exactly_the_record(monkeypatch):
    monkeypatch.setenv("FREEPOD_CREDENTIAL", json.dumps(RECORD))
    helper = '!printf %s "$FREEPOD_CREDENTIAL"'

    assert credentials.run(helper, "get", {"environment": "prod"}) == json.dumps(RECORD)
    assert credentials.get(helper, "prod") == parse_record(RECORD)


@posix_shell
def test_a_snippet_receives_the_operation_as_its_first_parameter():
    assert credentials.run('!printf %s "$1"', "get", {"environment": "prod"}) == "get"


@posix_shell
def test_a_helper_s_stderr_reaches_the_terminal(capfd):
    credentials.get("!echo unlock your keychain >&2", "prod")
    assert "unlock your keychain" in capfd.readouterr().err


def test_a_failing_helper_is_reported_without_its_output(fake_helper, capsys):
    helper = fake_helper().answer(json.dumps(RECORD)).exit(3)

    assert credentials.get(helper.string, "prod") is None

    err = capsys.readouterr().err
    assert helper.string in err
    assert "exit status 3" in err
    assert "keycloak" not in err and "freepod-cli-prod" not in err


@pytest.mark.parametrize("output", ["not json SECRET-OUTPUT", '["SECRET-OUTPUT"]'])
def test_output_that_is_not_an_object_is_reported_without_it(fake_helper, capsys, output):
    helper = fake_helper().answer(output)

    assert credentials.get(helper.string, "prod") is None

    err = capsys.readouterr().err
    assert helper.string in err
    assert "not a JSON object" in err
    assert "SECRET-OUTPUT" not in err


def test_a_refused_record_is_reported_without_its_content(fake_helper, capsys):
    helper = fake_helper().answer(with_changes(token_endpoint="http://example.com/SECRET-PATH"))

    assert credentials.get(helper.string, "prod") is None

    err = capsys.readouterr().err
    assert helper.string in err
    assert "not https" in err
    assert "SECRET-PATH" not in err and "freepod-cli-prod" not in err


def test_a_failing_store_is_a_warning(fake_helper, capsys):
    helper = fake_helper().exit(1)

    credentials.store(helper.string, refresh_record("prod", "r"))

    assert "exit status 1" in capsys.readouterr().err


# --------------------------------------------------------------------------
# The built-in helper (task 3.1)
# --------------------------------------------------------------------------


def test_the_cache_is_keyed_by_environment():
    cache_store(refresh_record("prod", "prod-refresh"))
    cache_store(refresh_record("dev", "dev-refresh"))

    assert cache_get("prod")["request"]["refresh_token"] == "prod-refresh"
    assert cache_get("dev")["request"]["refresh_token"] == "dev-refresh"


def test_a_credential_for_one_environment_is_never_offered_to_the_other():
    cache_store(refresh_record("dev", "dev-refresh"))
    assert cache_get("prod") is None


def test_an_entry_is_a_record_plus_stored_at():
    cache_store(refresh_record("prod", "r"))

    data = json.loads(token_cache_path().read_text(encoding="utf-8"))
    assert data["version"] == 2
    entry = data["environments"]["prod"]
    assert isinstance(entry.pop("stored_at"), int)
    assert entry == refresh_record("prod", "r").to_json()
    assert credentials.get("store", "prod") == refresh_record("prod", "r")


def test_store_replaces_the_environment_s_entry_only():
    cache_store(refresh_record("prod", "prod-refresh"))
    cache_store(refresh_record("dev", "old"))
    cache_store(refresh_record("dev", "new"))

    assert cache_get("dev")["request"]["refresh_token"] == "new"
    assert cache_get("prod")["request"]["refresh_token"] == "prod-refresh"


def test_erase_removes_an_equal_record_and_leaves_the_others():
    cache_store(refresh_record("prod", "prod-refresh"))
    cache_store(refresh_record("dev", "dev-refresh"))

    assert cache_erase(refresh_record("dev", "dev-refresh")) is True

    assert cache_get("dev") is None
    assert cache_get("prod")["request"]["refresh_token"] == "prod-refresh"


def test_erasing_a_superseded_record_keeps_the_newer_one():
    cache_store(refresh_record("prod", "newer"))

    assert cache_erase(refresh_record("prod", "older")) is False

    assert cache_get("prod")["request"]["refresh_token"] == "newer"


def test_erasing_with_nothing_stored_removes_nothing():
    assert cache_erase(refresh_record("prod", "r")) is False


@pytest.mark.posix
def test_the_cache_is_not_world_readable():
    cache_store(refresh_record("prod", "r"))
    path = token_cache_path()

    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700


def test_a_corrupt_cache_is_treated_as_empty():
    ensure_config_dir()
    token_cache_path().write_text("{not json", encoding="utf-8")
    assert cache_get("prod") is None


def test_writing_the_cache_leaves_no_temporary_behind():
    cache_store(refresh_record("prod", "r"))
    leftovers = [p.name for p in token_cache_path().parent.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_a_stored_record_is_a_usable_answer_from_another_helper(fake_helper):
    """`jq -c .environments.prod tokens.json` is a complete record."""
    cache_store(refresh_record("prod", "r"))
    copied = json.loads(token_cache_path().read_text(encoding="utf-8"))["environments"]["prod"]
    helper = fake_helper().answer(copied)

    assert credentials.get(helper.string, "prod") == refresh_record("prod", "r")


def test_an_earlier_entry_is_answered_as_a_refresh_token_record():
    ensure_config_dir()
    token_cache_path().write_text(
        json.dumps(
            {
                "version": 1,
                "environments": {
                    "dev": {"client_id": "freepod-cli-dev", "refresh_token": "v1", "stored_at": 1}
                },
            }
        ),
        encoding="utf-8",
    )

    assert credentials.get("store", "dev") == refresh_record("dev", "v1")
    assert cache_erase(refresh_record("dev", "v1")) is True
    assert cache_get("dev") is None
