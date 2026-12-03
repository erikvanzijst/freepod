"""The edge→API identity contract: the ``X-Freepod-*`` set with its credential
kind, and the ``X-Auth-Request-*`` set accepted while oauth2-proxy still fronts
an environment (platform-auth-on-app-auth D10)."""

from __future__ import annotations

import pytest
from starlette.requests import Request

from app.deps import _caller_headers, get_caller_name


def request(headers: dict[str, str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/me",
            "headers": [(k.lower().encode(), v.encode("utf-8")) for k, v in headers.items()],
        }
    )


FREEPOD = {
    "X-Freepod-Email": "Alice@Example.com",
    "X-Freepod-User": "3f2a",
    "X-Freepod-Credential": "session",
}
OLD = {"X-Auth-Request-Email": "bob@example.com", "X-Auth-Request-User": "b0b"}


@pytest.mark.parametrize("credential", ["session", "bearer"])
def test_freepod_set(credential):
    assert _caller_headers(request({**FREEPOD, "X-Freepod-Credential": credential})) == (
        "alice@example.com",
        "3f2a",
        credential,
    )


@pytest.mark.parametrize("credential", [None, "", "Session", "token", "session,bearer"])
def test_identity_without_a_known_credential_kind_is_anonymous(credential):
    headers = dict(FREEPOD)
    if credential is None:
        del headers["X-Freepod-Credential"]
    else:
        headers["X-Freepod-Credential"] = credential
    assert _caller_headers(request(headers)) is None


def test_old_set_reads_as_a_session():
    assert _caller_headers(request(OLD)) == ("bob@example.com", "b0b", "session")


def test_old_set_ignores_a_credential_header():
    assert _caller_headers(request({**OLD, "X-Freepod-Credential": "bearer"})) == (
        "bob@example.com",
        "b0b",
        "session",
    )


def test_new_set_wins_whole():
    assert _caller_headers(request({**OLD, "X-Freepod-Email": "alice@example.com", "X-Freepod-Credential": "bearer"})) == (
        "alice@example.com",
        None,
        "bearer",
    )


def test_new_set_with_a_bad_credential_does_not_fall_back():
    assert _caller_headers(request({**OLD, "X-Freepod-Email": "alice@example.com"})) is None


def test_no_identity():
    assert _caller_headers(request({})) is None
    assert _caller_headers(request({"X-Freepod-Email": " ", "X-Freepod-Credential": "session"})) is None


@pytest.mark.parametrize(
    ("raw", "name"),
    [
        ("Alice%20%C3%85ngstr%C3%B6m", "Alice Ångström"),
        ("A%2BB", "A+B"),
        ("A+B", "A+B"),
        ("%E7%8E%8B%E5%B0%8F%E6%98%8E", "王小明"),
    ],
)
def test_caller_name_is_percent_decoded(raw, name):
    assert get_caller_name(request({**FREEPOD, "X-Freepod-Name": raw})) == name


def test_caller_name_is_capped():
    assert get_caller_name(request({**FREEPOD, "X-Freepod-Name": "a" * 500})) == "a" * 200


def test_caller_name_absent():
    assert get_caller_name(request(FREEPOD)) is None
    assert get_caller_name(request({**OLD, "X-Freepod-Name": "Mallory"})) is None
    assert get_caller_name(request({"X-Freepod-Name": "Mallory"})) is None


def test_old_header_alone_identifies_through_the_api(client):
    """The fallback, end to end: an X-Auth-Request-* request reaches the caller."""
    resp = client.get(
        "/api/me",
        headers={
            "X-Freepod-Email": "",
            "X-Freepod-User": "",
            "X-Freepod-Credential": "",
            "X-Auth-Request-Email": "fallback@example.com",
            "X-Auth-Request-User": "kc-fallback",
        },
    )
    assert resp.status_code == 200
    assert resp.json()["email"] == "fallback@example.com"


def test_identity_without_credential_is_anonymous_through_the_api(client):
    resp = client.get("/api/me", headers={"X-Freepod-Credential": ""})
    assert resp.status_code == 404
