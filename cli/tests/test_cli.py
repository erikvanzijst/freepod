"""The command surface: login, logout, whoami, and the flags every command wires up."""

from __future__ import annotations

import pytest

from freepod import EXIT_NOT_AUTHENTICATED, EXIT_OK, EXIT_USAGE
from freepod.cli import main

from conftest import (
    DISCOVERY,
    json_response,
    no_credential,
    refresh_record,
    sequence,
    store_credential,
    stored_refresh_token,
    write_user_config,
)


ME = {"id": 7, "email": "erik@example.com", "is_admin": False}


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def test_help_exits_zero(capsys):
    assert main(["--help"]) == EXIT_OK
    assert "login" in capsys.readouterr().out


@pytest.mark.parametrize(
    "command", ["login", "logout", "whoami", "init", "deploy", "delete", "builds"]
)
def test_every_command_has_help(command, capsys):
    assert main([command, "--help"]) == EXIT_OK
    capsys.readouterr()


def test_an_unknown_environment_is_a_usage_error(capsys):
    assert main(["--env", "staging", "logout"]) == EXIT_USAGE
    assert "staging" in capsys.readouterr().err


def test_an_unknown_command_is_a_usage_error(capsys):
    assert main(["frobnicate"]) == EXIT_USAGE
    capsys.readouterr()


# --------------------------------------------------------------------------
# Negative flags
#
# `--no-gitignore` and `--no-wait` name the *departure* from the default, so
# the default they depart from has to survive a click upgrade. It did not:
# `flag_value=False, default=True` yields True on click 8.1 and False on 8.3,
# which silently inverts both. These pin the resolved value rather than the
# spelling, so either declaration passes only if it behaves.
# --------------------------------------------------------------------------


@pytest.fixture
def capture_deploy(monkeypatch, cached_credential):
    """Run `deploy` far enough to see the arguments it assembled."""
    seen = {}

    def fake_deploy(_api, _env_name, **kwargs):
        seen.update(kwargs)
        return "https://myapp.freepod.eu"

    monkeypatch.setattr("freepod.cli.deploy_module.deploy", fake_deploy)
    return seen


@pytest.fixture
def capture_delete(monkeypatch, cached_credential):
    """Run `delete` far enough to see the arguments it assembled."""
    seen = {}

    def fake_delete(_api, _env_name, **kwargs):
        seen.update(kwargs)
        return True

    monkeypatch.setattr("freepod.cli.delete_module.delete", fake_delete)
    return seen


def test_deploy_honors_gitignore_unless_told_not_to(capture_deploy, capsys):
    assert main(["deploy"]) == EXIT_OK
    assert capture_deploy["honor_gitignore"] is True
    capsys.readouterr()


def test_no_gitignore_turns_it_off(capture_deploy, capsys):
    assert main(["deploy", "--no-gitignore"]) == EXIT_OK
    assert capture_deploy["honor_gitignore"] is False
    capsys.readouterr()


def test_delete_follows_the_teardown_unless_told_not_to(capture_delete, capsys):
    assert main(["delete"]) == EXIT_OK
    assert capture_delete["wait"] is True
    capsys.readouterr()


def test_no_wait_returns_once_the_teardown_is_scheduled(capture_delete, capsys):
    assert main(["delete", "--no-wait"]) == EXIT_OK
    assert capture_delete["wait"] is False
    capsys.readouterr()


def test_delete_confirms_unless_yes_is_given(capture_delete, capsys):
    assert main(["delete"]) == EXIT_OK
    assert capture_delete["assume_yes"] is False

    assert main(["delete", "--yes"]) == EXIT_OK
    assert capture_delete["assume_yes"] is True
    capsys.readouterr()


# --------------------------------------------------------------------------
# logout
# --------------------------------------------------------------------------


def test_logout_discards_the_cached_credential(capsys):
    store_credential("prod", "prod-refresh")

    assert main(["logout"]) == EXIT_OK

    assert stored_refresh_token("prod") is None
    assert "Removed the stored credential." in capsys.readouterr().err


def test_logout_with_nothing_cached_says_so(capsys):
    assert main(["logout"]) == EXIT_OK
    assert "No stored credential." in capsys.readouterr().err


def test_logout_states_that_it_revokes_nothing(capsys):
    main(["logout"])
    stderr = capsys.readouterr().err
    assert "stays valid until you revoke it" in stderr
    assert "https://keycloak.freepod.eu/realms/freepod/account" in stderr


def test_logout_targets_only_the_selected_environment(capsys):
    store_credential("prod", "prod-refresh")
    store_credential("dev", "dev-refresh")

    assert main(["--env", "dev", "logout"]) == EXIT_OK

    assert stored_refresh_token("dev") is None
    assert stored_refresh_token("prod") == "prod-refresh"
    capsys.readouterr()


# --------------------------------------------------------------------------
# Environment inference from the project file
# --------------------------------------------------------------------------


def test_the_project_file_selects_the_environment(capsys, tmp_path, monkeypatch):
    """The reported friction: a project on dev must not need `--env dev`."""
    from freepod.project import Project

    store_credential("prod", "prod-refresh")
    store_credential("dev", "dev-refresh")
    Project(root=tmp_path, env="dev", fields={"hostname": "a"}).save()
    monkeypatch.chdir(tmp_path)

    assert main(["logout"]) == EXIT_OK

    assert stored_refresh_token("dev") is None
    assert stored_refresh_token("prod") == "prod-refresh"
    capsys.readouterr()


def test_an_explicit_env_overrides_the_project_file(capsys, tmp_path, monkeypatch):
    from freepod.project import Project

    store_credential("prod", "prod-refresh")
    store_credential("dev", "dev-refresh")
    Project(root=tmp_path, env="dev", fields={"hostname": "a"}).save()
    monkeypatch.chdir(tmp_path)

    assert main(["--env", "prod", "logout"]) == EXIT_OK

    assert stored_refresh_token("prod") is None
    assert stored_refresh_token("dev") == "dev-refresh"
    capsys.readouterr()


def test_a_project_file_without_an_environment_stays_on_prod(capsys, tmp_path, monkeypatch):
    """Absent means prod, so the variable cannot pull the project elsewhere."""
    from freepod.project import Project

    store_credential("prod", "prod-refresh")
    store_credential("dev", "dev-refresh")
    Project(root=tmp_path, fields={"hostname": "a"}).save()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FREEPOD_ENV", "dev")

    assert main(["logout"]) == EXIT_OK

    assert stored_refresh_token("prod") is None
    assert stored_refresh_token("dev") == "dev-refresh"
    capsys.readouterr()


def test_a_broken_project_file_does_not_break_a_command_without_one(capsys, tmp_path, monkeypatch):
    """Inference is best-effort: `logout` has no business in the project, so a
    broken file falls back to the ordinary default rather than failing."""
    (tmp_path / ".freepod.json").write_text("{not json", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert main(["logout"]) == EXIT_OK
    assert "No stored credential." in capsys.readouterr().err


def test_an_unknown_environment_in_the_file_does_not_break_other_commands(
    capsys, tmp_path, monkeypatch
):
    """A name this client does not know must not brick the directory: `init
    --force` is the only way to repair the file, and it runs through the same
    group callback as everything else."""
    from freepod.project import Project

    Project(root=tmp_path, env="staging").save()
    monkeypatch.chdir(tmp_path)

    assert main(["logout"]) == EXIT_OK
    assert "No stored credential." in capsys.readouterr().err


def test_an_empty_env_is_a_usage_error(capsys, tmp_path, monkeypatch):
    """An unset shell variable expands to this. Falling through to prod would
    deploy on the strength of a variable the script believed it had set."""
    from freepod import EXIT_USAGE

    monkeypatch.chdir(tmp_path)

    assert main(["--env", "", "whoami"]) == EXIT_USAGE
    assert "--env was given an empty value" in capsys.readouterr().err


# --------------------------------------------------------------------------
# whoami
# --------------------------------------------------------------------------


def test_whoami_reports_the_identity(stub_api, cached_credential, capsys):
    stub_api(sequence(json_response(200, ME)))

    assert main(["whoami"]) == EXIT_OK

    stdout = capsys.readouterr().out
    assert "erik@example.com" in stdout
    assert "user id" not in stdout


def test_whoami_without_a_credential_exits_three(capsys):
    assert main(["whoami"]) == EXIT_NOT_AUTHENTICATED
    assert "not authenticated" in capsys.readouterr().err


def test_whoami_never_opens_a_browser(monkeypatch, capsys):
    from freepod.auth import Session

    monkeypatch.setattr(
        Session, "login", lambda self: pytest.fail("whoami must not start a login")
    )
    assert main(["whoami"]) == EXIT_NOT_AUTHENTICATED
    capsys.readouterr()


def test_whoami_keeps_diagnostics_off_stdout(stub_api, cached_credential, capsys):
    """A redirected stdout carries only the result."""
    stub_api(sequence(json_response(200, ME)))

    main(["whoami"])

    captured = capsys.readouterr()
    assert captured.out == "erik@example.com\n"


def test_whoami_does_not_name_the_environment(stub_api, cached_credential, capsys):
    stub_api(sequence(json_response(200, ME)))

    main(["whoami"])

    captured = capsys.readouterr()
    assert "prod" not in captured.out + captured.err


def test_the_env_option_is_hidden_but_still_accepted(capsys):
    main(["--help"])
    out = capsys.readouterr().out
    assert "--env" not in out
    assert "FREEPOD_ENV" not in out
    assert "dev" not in out

    assert main(["--env", "dev", "logout"]) == EXIT_OK
    assert "for 'dev'" in capsys.readouterr().err


def test_whoami_surfaces_a_401_as_not_authenticated(stub_api, cached_credential, capsys):
    stub_api(sequence(no_credential()))

    assert main(["whoami"]) == EXIT_NOT_AUTHENTICATED
    assert "401" in capsys.readouterr().err


# --------------------------------------------------------------------------
# login
# --------------------------------------------------------------------------


def test_login_reuses_a_valid_cached_credential(stub_api, cached_credential, monkeypatch, capsys):
    from freepod.auth import Session

    monkeypatch.setattr(
        Session, "login", lambda self: pytest.fail("a valid credential must not prompt a login")
    )
    stub_api(sequence(json_response(200, ME)))

    assert main(["login"]) == EXIT_OK

    stderr = capsys.readouterr().err
    assert "Signed in as erik@example.com" in stderr
    assert "credential : store" in stderr


def test_login_force_ignores_the_cache(stub_api, cached_credential, monkeypatch, capsys):
    from freepod.auth import Session

    logins = []

    def fake_login(self):
        logins.append(True)
        self.access_token = "fresh-at"
        self.flow_used = "device"

    monkeypatch.setattr(Session, "login", fake_login)
    stub_api(sequence(json_response(200, ME)))

    assert main(["login", "--force"]) == EXIT_OK

    assert logins == [True]
    capsys.readouterr()


def test_login_reports_which_flow_it_used(stub_api, cached_credential, monkeypatch, capsys):
    from freepod.auth import Session

    def fake_login(self):
        self.access_token = "fresh-at"
        self.flow_used = "device"

    monkeypatch.setattr(Session, "login", fake_login)
    stub_api(sequence(json_response(200, ME)))

    main(["login", "--force"])

    assert "flow       : device" in capsys.readouterr().err


def test_login_passes_the_forced_flow_through(monkeypatch, stub_api, capsys):
    from freepod.auth import Session

    seen = {}

    def fake_login(self):
        seen["flow"] = self.choose_flow()[0]
        self.access_token = "fresh-at"

    monkeypatch.setattr(Session, "login", fake_login)
    monkeypatch.setattr(
        "freepod.auth.detect_browser",
        lambda: pytest.fail("detection must not run when the flow is forced"),
    )
    stub_api(sequence(json_response(200, ME)))

    main(["login", "--device"])

    assert seen["flow"] == "device"
    capsys.readouterr()


def test_login_writes_no_token_to_either_stream(stub_api, cached_credential, capsys):
    stub_api(sequence(json_response(200, ME)))

    main(["--verbose", "login"])

    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert "fresh-at" not in combined
    assert "prod-refresh" not in combined


def test_the_timeout_flag_reaches_the_login_wait(monkeypatch, stub_api, capsys):
    from freepod.auth import Session

    seen = {}

    def fake_login(self):
        seen["timeout"] = self.timeout
        self.access_token = "fresh-at"

    monkeypatch.setattr(Session, "login", fake_login)
    stub_api(sequence(json_response(200, ME)))

    main(["--timeout", "42", "login"])

    assert seen["timeout"] == 42
    capsys.readouterr()


def test_the_login_wait_defaults_to_its_own_value(monkeypatch, stub_api, capsys):
    from freepod.auth import Session
    from freepod.config import LOGIN_WAIT_SECONDS

    seen = {}

    def fake_login(self):
        seen["timeout"] = self.timeout
        self.access_token = "fresh-at"

    monkeypatch.setattr(Session, "login", fake_login)
    stub_api(sequence(json_response(200, ME)))

    main(["login"])

    assert seen["timeout"] == LOGIN_WAIT_SECONDS
    capsys.readouterr()


# --------------------------------------------------------------------------
# Credential helpers at the command surface
# --------------------------------------------------------------------------


PROVISIONED = {
    "environment": "prod",
    "token_endpoint": "https://freepod.eu/api/oauth/token",
    "request": {
        "grant_type": "client_credentials",
        "client_id": "fpd-client",
        "client_secret": "CLIENT-SECRET-VALUE",
    },
}


def token_endpoint(monkeypatch, issued="PROVISIONED-ACCESS-TOKEN"):
    from freepod import auth

    posted = []

    def post_form(url, fields, timeout=30):
        posted.append({"url": url, **fields})
        return {"access_token": issued, "token_type": "Bearer", "expires_in": 300}

    monkeypatch.setattr(auth, "post_form", post_form)
    return posted


def recording_api(stub_api):
    requests = []

    def handler(request):
        requests.append(request)
        return json_response(200, ME)

    stub_api(handler)
    return requests


def test_a_client_credentials_helper_needs_no_login(stub_api, monkeypatch, fake_helper, capsys):
    from freepod.auth import Session

    helper = fake_helper("provisioned").answer(PROVISIONED)
    monkeypatch.setenv("FREEPOD_CREDENTIAL_HELPER", helper.string)
    monkeypatch.setattr(Session, "login", lambda self: pytest.fail("no login"))
    posted = token_endpoint(monkeypatch)
    requests = recording_api(stub_api)

    assert main(["whoami"]) == EXIT_OK

    assert capsys.readouterr().out.strip() == "erik@example.com"
    assert posted == [{"url": PROVISIONED["token_endpoint"], **PROVISIONED["request"]}]
    assert requests[0].headers["authorization"] == "Bearer PROVISIONED-ACCESS-TOKEN"
    assert helper.operations() == ["get"]


def test_a_sign_in_from_an_earlier_client_survives_the_upgrade(stub_api, monkeypatch, capsys):
    import json

    from freepod import auth
    from freepod.auth import Session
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
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(Session, "login", lambda self: pytest.fail("no login after an upgrade"))
    posted = []

    def post_form(url, fields, timeout=30):
        posted.append({"url": url, **fields})
        return {"access_token": "at", "refresh_token": "rotated"}

    monkeypatch.setattr(auth, "post_form", post_form)
    stub_api(sequence(json_response(200, ME)))

    assert main(["whoami"]) == EXIT_OK

    assert posted[0]["url"] == DISCOVERY["token_endpoint"]
    assert posted[0]["refresh_token"] == "v1-refresh"
    cache = json.loads(token_cache_path().read_text(encoding="utf-8"))
    assert cache["version"] == 2
    assert cache["environments"]["prod"]["request"]["refresh_token"] == "rotated"
    capsys.readouterr()


def fresh_login(monkeypatch, discovery):
    """Let `Session.login` run for real, with the browser flow stubbed."""
    from freepod import auth

    flows = []

    def flow(env, endpoints, timeout, verbose=False):
        flows.append(env.name)
        return {"access_token": "LOGIN-ACCESS-TOKEN", "refresh_token": "LOGIN-REFRESH-TOKEN"}

    monkeypatch.setattr(auth, "loopback_flow", flow)
    monkeypatch.setattr(auth, "detect_browser", lambda: (True, "browser available (test)"))
    return flows


def test_login_stores_the_credential(stub_api, monkeypatch, discovery, capsys):
    flows = fresh_login(monkeypatch, discovery)
    stub_api(sequence(json_response(200, ME)))

    assert main(["login"]) == EXIT_OK

    assert flows == ["prod"]
    assert stored_refresh_token("prod") == "LOGIN-REFRESH-TOKEN"
    stderr = capsys.readouterr().err
    assert "credential : fresh login" in stderr
    assert "LOGIN-REFRESH-TOKEN" not in stderr and "LOGIN-ACCESS-TOKEN" not in stderr


def test_login_reaches_two_helpers(stub_api, monkeypatch, discovery, fake_helper, capsys):
    first, second = fake_helper("first"), fake_helper("second")
    write_user_config([first.string, second.string])
    fresh_login(monkeypatch, discovery)
    stub_api(sequence(json_response(200, ME)))

    assert main(["login"]) == EXIT_OK

    expected = refresh_record("prod", "LOGIN-REFRESH-TOKEN").to_json()
    expected["token_endpoint"] = DISCOVERY["token_endpoint"]
    for helper in (first, second):
        assert [call["input"] for call in helper.calls("store")] == [expected]
    assert stored_refresh_token("prod") is None
    capsys.readouterr()


def test_login_names_the_helper_it_reused(stub_api, monkeypatch, fake_helper, capsys):
    from freepod.auth import Session

    empty = fake_helper("empty")
    provisioned = fake_helper("provisioned").answer(PROVISIONED)
    write_user_config([empty.string, provisioned.string])
    token_endpoint(monkeypatch)
    monkeypatch.setattr(Session, "login", lambda self: pytest.fail("no flow may start"))
    stub_api(sequence(json_response(200, ME)))

    assert main(["login"]) == EXIT_OK

    stderr = capsys.readouterr().err
    assert "Signed in as erik@example.com" in stderr
    assert f"credential : {provisioned.string}" in stderr
    assert "CLIENT-SECRET-VALUE" not in stderr
    assert "PROVISIONED-ACCESS-TOKEN" not in stderr


def test_login_force_starts_a_flow_and_stores_it(stub_api, monkeypatch, discovery, fake_helper, capsys):
    provisioned = fake_helper("provisioned").answer(PROVISIONED)
    write_user_config(["store", provisioned.string])
    flows = fresh_login(monkeypatch, discovery)
    stub_api(sequence(json_response(200, ME)))

    assert main(["login", "--force"]) == EXIT_OK

    assert flows == ["prod"]
    assert stored_refresh_token("prod") == "LOGIN-REFRESH-TOKEN"
    assert provisioned.operations() == ["store"]
    capsys.readouterr()


def test_whoami_verbose_names_the_credential_source(stub_api, monkeypatch, fake_helper, capsys):
    provisioned = fake_helper("provisioned").answer(PROVISIONED)
    monkeypatch.setenv("FREEPOD_CREDENTIAL_HELPER", provisioned.string)
    token_endpoint(monkeypatch)
    stub_api(sequence(json_response(200, ME)))

    assert main(["--verbose", "whoami"]) == EXIT_OK

    captured = capsys.readouterr()
    assert f"credential : {provisioned.string}" in captured.err
    combined = captured.out + captured.err
    assert "CLIENT-SECRET-VALUE" not in combined
    assert "PROVISIONED-ACCESS-TOKEN" not in combined


def test_logout_asks_another_helper_to_erase(monkeypatch, fake_helper, capsys):
    provisioned = fake_helper("provisioned").answer(PROVISIONED)
    write_user_config([provisioned.string])

    assert main(["logout"]) == EXIT_OK

    stderr = capsys.readouterr().err
    assert f"Asked `{provisioned.string}` to erase the credential." in stderr
    assert "Removed" not in stderr
    assert "stays valid until you revoke it" in stderr
    assert [call["input"] for call in provisioned.calls("erase")] == [PROVISIONED]


def test_logout_erases_through_every_helper(monkeypatch, fake_helper, capsys):
    other = fake_helper("other")
    write_user_config(["store", other.string])
    store_credential("prod", "prod-refresh")

    assert main(["logout"]) == EXIT_OK

    stderr = capsys.readouterr().err
    assert "Removed the stored credential." in stderr
    assert "Asked" not in stderr
    assert stored_refresh_token("prod") is None
    assert [call["input"] for call in other.calls("erase")] == [
        refresh_record("prod", "prod-refresh").to_json()
    ]


def test_logout_with_nothing_stored_erases_nothing(monkeypatch, fake_helper, capsys):
    first, second = fake_helper("first"), fake_helper("second")
    write_user_config([first.string, second.string])

    assert main(["logout"]) == EXIT_OK

    assert "No stored credential." in capsys.readouterr().err
    assert first.operations() == ["get"]
    assert second.operations() == ["get"]
