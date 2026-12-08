"""Storing a template through the API refuses a grant above the deployment
credential's ceiling (`deployment-credentials`)."""

from __future__ import annotations

import pytest


def _product(client) -> int:
    response = client.post("/api/products", json={"name": "grant-product", "description": "d"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _store(client, product_id: int, system_values: dict):
    return client.post(
        f"/api/products/{product_id}/templates",
        json={"chart_ref": "oci://example/chart", "chart_version": "1.0.0", "system_values_json": system_values},
    )


@pytest.mark.parametrize(
    ("scopes", "named"),
    [(["account:write"], "account:write"), (["deployments:write", "admin"], "admin"), ("deployments:write", "list")],
    ids=["account", "admin", "a string"],
)
def test_a_bad_grant_is_refused_naming_it(client, scopes, named):
    response = _store(client, _product(client), {"api": {"scopes": scopes}})
    assert response.status_code == 400, response.text
    assert named in response.text


def test_a_valid_grant_is_stored(client):
    response = _store(client, _product(client), {"api": {"scopes": ["deployments:write", "git:write"]}})
    assert response.status_code == 201, response.text
    assert response.json()["system_values_json"]["api"]["scopes"] == ["deployments:write", "git:write"]
