"""The edge→API identity contract: the ``X-Freepod-*`` set with its credential
kind."""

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


def test_old_set_is_anonymous():
    assert _caller_headers(request(OLD)) is None
    assert _caller_headers(request({**OLD, "X-Freepod-Credential": "session"})) is None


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


@pytest.mark.parametrize("raw", ["", "%20%20", "alice%40example.com", "Alice@Example.com"])
def test_a_blank_name_or_the_email_fallback_is_no_name(raw):
    assert get_caller_name(request({**FREEPOD, "X-Freepod-Name": raw})) is None


def test_caller_name_is_trimmed():
    assert get_caller_name(request({**FREEPOD, "X-Freepod-Name": "%20Alice%20"})) == "Alice"


def test_caller_name_absent():
    assert get_caller_name(request(FREEPOD)) is None
    assert get_caller_name(request({**OLD, "X-Freepod-Name": "Mallory"})) is None
    assert get_caller_name(request({"X-Freepod-Name": "Mallory"})) is None


def test_old_header_alone_is_unauthenticated_through_the_api(client):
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
    assert resp.status_code == 404


def test_identity_without_credential_is_anonymous_through_the_api(client):
    resp = client.get("/api/me", headers={"X-Freepod-Credential": ""})
    assert resp.status_code == 404
