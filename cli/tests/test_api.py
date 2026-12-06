"""The API client and the status-code contract.

Every row of the table in `freepod.api` gets a test: the client decides by the
edge's Bearer challenge, and a plausible-looking "fix" to one row breaks another.
"""

from __future__ import annotations

import httpx
import pytest

from freepod import AuthenticationError, FreepodError, PermissionError_
from freepod.config import ENVIRONMENTS

from conftest import (
    StubSession,
    refresh_record,
    store_credential,
    stored_refresh_token,
    write_user_config,
    edge_refusal,
    expired,
    json_response,
    no_credential,
    outside_group,
    sequence,
    text_response,
)


# --------------------------------------------------------------------------
# Transport basics (task 4.1)
# --------------------------------------------------------------------------


def test_the_base_url_comes_from_the_environment(make_api):
    api, recorder, _ = make_api(sequence(json_response(200, {"id": 1})))
    api.get("/api/me")
    assert str(recorder.requests[0].url) == "https://freepod.eu/api/me"


def test_the_dev_environment_targets_the_dev_api(make_api, dev_env):
    api, recorder, _ = make_api(
        sequence(json_response(200, {"id": 1})), environment=dev_env
    )
    api.get("/api/me")
    assert str(recorder.requests[0].url) == "https://dev.freepod.eu/api/me"


def test_the_request_carries_the_bearer_token(make_api):
    api, recorder, _ = make_api(sequence(json_response(200, {"id": 1})))
    api.get("/api/me")
    assert recorder.requests[0].headers["authorization"] == "Bearer token-1"


def test_a_session_with_no_token_sends_no_authorization_header(make_api):
    session = StubSession(access_token=None)
    api, recorder, _ = make_api(sequence(json_response(200, {})), session=session)
    api.get("/api/products")
    assert "authorization" not in recorder.requests[0].headers


def test_me_rejects_a_response_without_an_id(make_api):
    api, _, _ = make_api(sequence(json_response(200, {"email": "e@example.com"})))
    with pytest.raises(FreepodError, match="unexpected /api/me response"):
        api.me()


# --------------------------------------------------------------------------
# 401 with error="invalid_token": refresh once and retry
# --------------------------------------------------------------------------


def test_an_expired_access_token_is_recovered_silently(make_api):
    api, recorder, session = make_api(
        sequence(expired(), json_response(200, {"id": 7, "email": "e@example.com"}))
    )

    assert api.me()["id"] == 7

    assert session.refreshes == 1
    assert session.logins == 0
    assert recorder.calls == 2
    # The retry must carry the *new* token, not the one that was just refused.
    assert recorder.auth_headers() == ["Bearer token-1", "Bearer token-2"]


def redeem_by_refresh_token(monkeypatch, rejected=()):
    """A token endpoint that issues `at-<refresh token>`, and rejects some."""
    from freepod import auth
    from freepod.auth import OAuthError

    def post_form(url, fields, timeout=30):
        if fields["refresh_token"] in rejected:
            raise OAuthError("Token is not active", code="invalid_grant", status=400)
        return {"access_token": f"at-{fields['refresh_token']}"}

    monkeypatch.setattr(auth, "post_form", post_form)


def test_a_credential_replaced_during_a_command_is_picked_up(make_api, monkeypatch, fake_helper):
    from freepod.auth import Session

    helper = fake_helper().answer(refresh_record("prod", "before"))
    write_user_config([helper.string])
    redeem_by_refresh_token(monkeypatch)
    session = Session(ENVIRONMENTS["prod"], timeout=10)
    session.authenticate(interactive=False)
    api, recorder, _ = make_api(sequence(expired(), json_response(200, {"id": 7})), session=session)

    helper.answer(refresh_record("prod", "after"))
    assert api.me()["id"] == 7

    assert recorder.auth_headers() == ["Bearer at-before", "Bearer at-after"]


def test_a_rejected_refresh_falls_back_to_a_full_login(make_api, monkeypatch):
    from freepod.auth import Session

    store_credential("prod", "revoked")
    redeem_by_refresh_token(monkeypatch)
    session = Session(ENVIRONMENTS["prod"], timeout=10)
    session.authenticate(interactive=False)
    redeem_by_refresh_token(monkeypatch, rejected={"revoked"})
    logins = []

    def login(self):
        logins.append(True)
        self.access_token = "login-token"

    monkeypatch.setattr(Session, "login", login)
    api, recorder, _ = make_api(sequence(expired(), json_response(200, {"id": 7})), session=session)

    assert api.me()["id"] == 7

    assert logins == [True]
    assert stored_refresh_token("prod") is None
    assert recorder.auth_headers() == ["Bearer at-revoked", "Bearer login-token"]


def test_a_failed_renewal_falls_back_to_a_full_login(make_api):
    session = StubSession(refresh_succeeds=False)
    api, recorder, _ = make_api(sequence(expired(), json_response(200, {"id": 7})), session=session)

    assert api.me()["id"] == 7

    assert session.refreshes == 1
    assert session.logins == 1
    assert recorder.auth_headers()[1] == "Bearer login-token-1"


def test_a_second_invalid_token_after_refreshing_stops(make_api):
    """The rule that keeps a token the edge never accepts from becoming a login loop."""
    api, recorder, session = make_api(sequence(expired()))

    with pytest.raises(AuthenticationError) as raised:
        api.get("/api/me")

    assert session.refreshes == 1
    assert recorder.calls == 2, "one original attempt, one retry, then stop"
    assert "even after refreshing" in str(raised.value)
    assert "freepod login" in str(raised.value)


def test_a_never_accepted_token_does_not_loop_on_logins(make_api):
    session = StubSession(refresh_succeeds=False)
    api, recorder, _ = make_api(sequence(expired()), session=session)

    with pytest.raises(AuthenticationError):
        api.get("/api/me")

    assert session.logins == 1
    assert recorder.calls == 2


@pytest.mark.parametrize(
    "challenge",
    [
        'Bearer realm="freepod", error="invalid_token"',
        'Bearer error="invalid_token", realm="freepod"',
        'bearer realm="freepod",error="invalid_token"',
    ],
)
def test_the_challenge_is_parsed_by_parameter_not_position(make_api, challenge):
    refusal = httpx.Response(401, content=b"", headers={"WWW-Authenticate": challenge})
    api, _, session = make_api(sequence(refusal, json_response(200, {"id": 7})))
    assert api.me()["id"] == 7
    assert session.refreshes == 1


# --------------------------------------------------------------------------
# 401 without an error code: no credential, stop and name the login command
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "refusal",
    [no_credential(), text_response(401, "Unauthorized\n")],
    ids=["bare-challenge", "no-challenge"],
)
def test_a_401_without_an_error_code_stops_and_does_not_reauthenticate(make_api, refusal):
    api, recorder, session = make_api(sequence(refusal))

    with pytest.raises(AuthenticationError) as raised:
        api.get("/api/me")

    assert "freepod login" in str(raised.value)
    assert session.refreshes == 0
    assert session.logins == 0
    assert recorder.calls == 1


def test_another_error_code_on_a_401_is_not_a_refresh(make_api):
    api, recorder, session = make_api(sequence(edge_refusal(401, "invalid_request")))

    with pytest.raises(AuthenticationError):
        api.get("/api/me")

    assert session.refreshes == 0
    assert recorder.calls == 1


def test_a_401_exits_three(make_api):
    from freepod import EXIT_NOT_AUTHENTICATED

    api, _, _ = make_api(sequence(no_credential()))
    with pytest.raises(AuthenticationError) as raised:
        api.get("/api/me")
    assert raised.value.exit_code == EXIT_NOT_AUTHENTICATED


# --------------------------------------------------------------------------
# 403 with error="insufficient_scope": outside the environment's group
# --------------------------------------------------------------------------


def test_outside_the_group_stops_without_reauthenticating(make_api, dev_env):
    api, recorder, session = make_api(sequence(outside_group()), environment=dev_env)

    with pytest.raises(AuthenticationError) as raised:
        api.get("/api/me")

    message = str(raised.value)
    assert "freepod-dev" in message
    assert "change nothing" in message
    assert session.refreshes == 0
    assert session.logins == 0
    assert recorder.calls == 1


def test_outside_the_group_on_prod_reports_the_edge_explanation(make_api):
    api, _, _ = make_api(sequence(outside_group()))

    with pytest.raises(AuthenticationError) as raised:
        api.get("/api/me")

    assert "members of freepod-dev" in str(raised.value)


# --------------------------------------------------------------------------
# 403 from the API (JSON `detail`): a permission error
# --------------------------------------------------------------------------


def test_an_api_403_stops_without_refreshing(make_api):
    api, recorder, session = make_api(
        sequence(json_response(403, {"detail": "Not permitted for this user"}))
    )

    with pytest.raises(PermissionError_, match="Not permitted for this user"):
        api.get("/api/users/2/deployments")

    assert session.refreshes == 0, "an API 403 is a permission error, not a stale token"
    assert session.logins == 0
    assert recorder.calls == 1


def test_an_api_403_is_not_an_authentication_error(make_api):
    """It must not be caught by anything that would trigger a login."""
    api, _, _ = make_api(sequence(json_response(403, {"detail": "Admin only"})))

    with pytest.raises(PermissionError_) as raised:
        api.get("/api/admin/things")

    assert not isinstance(raised.value, AuthenticationError)


def test_a_403_without_a_challenge_is_never_a_refresh(make_api):
    """oauth2-proxy refused an expired token this way; the client no longer reads it as one."""
    api, recorder, session = make_api(sequence(text_response(403)))

    with pytest.raises(PermissionError_):
        api.get("/api/me")

    assert session.refreshes == 0
    assert recorder.calls == 1


# --------------------------------------------------------------------------
# 404 "Not authenticated"
# --------------------------------------------------------------------------


def test_a_404_not_authenticated_is_reported_as_a_platform_condition(make_api):
    api, recorder, session = make_api(sequence(json_response(404, {"detail": "Not authenticated"})))

    with pytest.raises(FreepodError) as raised:
        api.get("/api/me")

    message = str(raised.value)
    assert "unexpected platform condition" in message
    assert "report" in message
    assert session.logins == 0, "this is a bug report, not a login prompt"
    assert not isinstance(raised.value, AuthenticationError)
    assert recorder.calls == 1


def test_an_ordinary_404_is_returned_to_the_caller(make_api):
    api, _, _ = make_api(sequence(json_response(404, {"detail": "Deployment not found"})))
    response = api.get("/api/users/1/deployments/999")
    assert response.status_code == 404


# --------------------------------------------------------------------------
# Replaying a request after a refresh
# --------------------------------------------------------------------------


def test_a_refresh_replays_the_request_byte_for_byte(make_api):
    """The retry must be the *same* request, headers included.

    Section 9 streams the build log with `Range: bytes={offset}-`. If a refresh
    mid-stream dropped or reset that header, the retry would re-fetch from
    offset 0 and print the whole log twice. `_send` pops `headers` out of its
    own kwargs, so this pins down that the mutation cannot leak back into the
    retry loop.
    """
    api, recorder, session = make_api(
        sequence(expired(), httpx.Response(206, content=b"more log output"))
    )
    caller_headers = {"Range": "bytes=1024-"}

    response = api.get("/api/builds/42/log", headers=caller_headers)

    assert response.status_code == 206
    assert session.refreshes == 1
    assert recorder.calls == 2

    ranges = [request.headers.get("range") for request in recorder.requests]
    assert ranges == ["bytes=1024-", "bytes=1024-"], "the retry lost or reset the byte range"

    # The other half, and the one a Range-only assertion would miss: the replay
    # must carry the *refreshed* credential. A merge that injected auth into the
    # caller's dict and then deferred to it would keep Range identical while
    # replaying the token that was just refused — and the bounded-refresh rule
    # would report that second refusal as an authentication error.
    assert recorder.auth_headers() == ["Bearer token-1", "Bearer token-2"]

    # Caller-supplied headers are read, never written.
    assert caller_headers == {"Range": "bytes=1024-"}


def test_caller_headers_do_not_leak_between_requests(make_api):
    """One request's headers must not accumulate onto the next.

    The realistic refactor that breaks this is hoisting `_headers()` into a
    base dict built once and dropping the defensive copy, at which point
    `update` writes into shared state and a `Range` outlives its request.
    """
    api, recorder, _ = make_api(sequence(json_response(200, {"id": 7})))

    api.get("/api/builds/42/log", headers={"Range": "bytes=1024-"})
    api.get("/api/me")

    assert recorder.requests[0].headers.get("range") == "bytes=1024-"
    assert recorder.requests[1].headers.get("range") is None


def test_a_refresh_replays_an_unsafe_body_unchanged(make_api):
    api, recorder, _ = make_api(
        sequence(expired(), json_response(201, {"id": "b1"}))
    )

    api.post("/api/builds", json={"artifact_id": "abc"})

    bodies = [request.content for request in recorder.requests]
    assert bodies[0] == bodies[1]


def test_the_refresh_budget_is_per_request_not_per_client(make_api):
    """A second request gets its own refresh; the bound is not a lifetime one."""
    api, _, session = make_api(
        sequence(
            expired(),
            json_response(200, {"id": 7}),
            expired(),
            json_response(200, {"id": 7}),
        )
    )

    api.me()
    api.me()

    assert session.refreshes == 2


# --------------------------------------------------------------------------
# Retries (task 4.5)
# --------------------------------------------------------------------------


def test_a_transient_server_error_on_a_read_is_retried(make_api):
    api, recorder, _ = make_api(
        sequence(text_response(503, "upstream down"), json_response(200, {"id": 7}))
    )

    assert api.me()["id"] == 7
    assert recorder.calls == 2


def test_read_retries_are_bounded(make_api):
    from freepod.api import MAX_ATTEMPTS

    api, recorder, _ = make_api(sequence(text_response(500, "boom")))

    response = api.get("/api/me")

    assert response.status_code == 500
    assert recorder.calls == MAX_ATTEMPTS


def test_an_unsafe_request_is_not_repeated(make_api):
    """A duplicate build or deployment is worse than a reported failure."""
    api, recorder, _ = make_api(sequence(text_response(500, "boom")))

    response = api.post("/api/builds", json={"artifact_id": "abc"})

    assert response.status_code == 500
    assert recorder.calls == 1


def test_an_unsafe_request_is_not_repeated_after_a_network_error(make_api):
    def handler(_request):
        raise httpx.ConnectError("connection refused")

    api, recorder, _ = make_api(handler)

    with pytest.raises(FreepodError, match="cannot reach"):
        api.post("/api/builds", json={"artifact_id": "abc"})

    assert recorder.calls == 1


def test_a_network_error_on_a_read_is_retried_then_reported(make_api):
    from freepod.api import MAX_ATTEMPTS

    def handler(_request):
        raise httpx.ConnectError("connection refused")

    api, recorder, _ = make_api(handler)

    with pytest.raises(FreepodError, match="cannot reach"):
        api.get("/api/me")

    assert recorder.calls == MAX_ATTEMPTS


def test_a_4xx_on_a_read_is_not_retried(make_api):
    api, recorder, _ = make_api(sequence(json_response(400, {"detail": "bad request"})))

    response = api.get("/api/me")

    assert response.status_code == 400
    assert recorder.calls == 1


# --------------------------------------------------------------------------
# Public routes: the asymmetry the contract exists to work around
# --------------------------------------------------------------------------


def test_a_skipped_route_answers_normally_whatever_the_token_is(make_api):
    """`/api/products` is a public path at the edge.

    It is answered anonymously however good or bad the credential is, so no
    part of the status-code contract ever fires there. That is why `GET /api/me`
    comes before any public read.
    """
    session = StubSession(access_token="expired-and-malformed")
    api, recorder, _ = make_api(sequence(json_response(200, [{"slug": "custom"}])), session=session)

    assert api.get_json("/api/products") == [{"slug": "custom"}]
    assert session.refreshes == 0
    assert recorder.calls == 1


# --------------------------------------------------------------------------
# Decoding
# --------------------------------------------------------------------------


def test_get_json_raises_on_a_non_successful_status(make_api):
    api, _, _ = make_api(sequence(json_response(409, {"detail": "operation in progress"})))

    with pytest.raises(FreepodError, match="operation in progress"):
        api.get_json("/api/users/1/deployments/2")


def test_get_json_raises_on_an_unparseable_body(make_api):
    api, _, _ = make_api(sequence(httpx.Response(200, content=b"<html>nope</html>")))

    with pytest.raises(FreepodError, match="unparseable"):
        api.get_json("/api/me")


def test_environments_are_isolated_by_construction():
    """No client can be built that talks to one environment with the other's id."""
    assert ENVIRONMENTS["dev"].api_base != ENVIRONMENTS["prod"].api_base
    assert ENVIRONMENTS["dev"].client_id != ENVIRONMENTS["prod"].client_id


# --------------------------------------------------------------------------
# The streaming path decides the same way
# --------------------------------------------------------------------------


def test_a_stream_refreshes_once_on_invalid_token(make_api):
    api, recorder, session = make_api(sequence(expired(), httpx.Response(200, content=b"log line\n")))

    with api.stream("GET", "/api/builds/42/log") as response:
        assert response.read() == b"log line\n"

    assert session.refreshes == 1
    assert recorder.auth_headers() == ["Bearer token-1", "Bearer token-2"]


def test_a_stream_stops_on_a_second_invalid_token(make_api):
    api, recorder, session = make_api(sequence(expired()))

    with pytest.raises(AuthenticationError, match="even after refreshing"):
        with api.stream("GET", "/api/builds/42/log"):
            pass

    assert session.refreshes == 1
    assert recorder.calls == 2


@pytest.mark.parametrize(
    ("refusal", "error"),
    [
        (no_credential(), AuthenticationError),
        (outside_group(), AuthenticationError),
        (json_response(403, {"detail": "Not yours"}), PermissionError_),
    ],
    ids=["no-credential", "outside-group", "api-403"],
)
def test_a_stream_stops_on_other_refusals(make_api, refusal, error):
    api, recorder, session = make_api(sequence(refusal))

    with pytest.raises(error):
        with api.stream("GET", "/api/builds/42/log"):
            pass

    assert session.refreshes == 0
    assert session.logins == 0
    assert recorder.calls == 1
