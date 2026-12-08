"""A deployment's read model carries its grant (`deployment-credentials`)."""

from __future__ import annotations

import pytest

from app.models import DeploymentORM, ProductTemplateVersionORM
from tests.conftest import create_user, make_bare_deployment
from tests.test_deployment_selection import OWNER, person

STUDIO = {"api": {"scopes": ["git:write", "deployments:write"]}}


def with_grant(session, deployment: DeploymentORM, system_values) -> DeploymentORM:
    deployment.desired_template.system_values_json = system_values
    session.commit()
    return deployment


@pytest.fixture
def account(client, db_session):
    owner = create_user(client, OWNER)["id"]
    studio = with_grant(db_session, make_bare_deployment(db_session, owner), STUDIO)
    nextcloud = make_bare_deployment(db_session, owner)
    return owner, studio, nextcloud


def test_the_single_read_carries_the_grant_sorted(client, account):
    owner, studio, nextcloud = account
    resp = client.get(f"/api/users/{owner}/deployments/{studio.id}", headers=person())
    assert resp.json()["api_scopes"] == ["deployments:write", "git:write"]
    resp = client.get(f"/api/users/{owner}/deployments/{nextcloud.id}", headers=person())
    assert resp.json()["api_scopes"] == []


def test_the_owners_listing_carries_the_grant(client, account):
    owner, studio, nextcloud = account
    listed = {d["id"]: d["api_scopes"] for d in client.get(f"/api/users/{owner}/deployments", headers=person()).json()}
    assert listed == {str(studio.id): ["deployments:write", "git:write"], str(nextcloud.id): []}


def test_the_admin_listing_carries_the_grant(client, account):
    _, studio, _ = account
    listed = {d["id"]: d["api_scopes"] for d in client.get("/api/deployments").json()}
    assert listed[str(studio.id)] == ["deployments:write", "git:write"]


def test_a_template_without_a_grant_gives_none(client, db_session, account):
    owner, studio, _ = account
    template = ProductTemplateVersionORM(
        product_id=studio.desired_template.product_id, chart_ref="oci://example/chart", chart_version="1.0.1"
    )
    db_session.add(template)
    db_session.flush()
    studio.desired_template_id = template.id
    db_session.commit()
    resp = client.get(f"/api/users/{owner}/deployments/{studio.id}", headers=person())
    assert resp.json()["api_scopes"] == []


def test_scopes_above_the_ceiling_are_not_reported(client, db_session, account):
    owner, studio, _ = account
    with_grant(db_session, studio, {"api": {"scopes": ["deployments:read", "*"]}})
    resp = client.get(f"/api/users/{owner}/deployments/{studio.id}", headers=person())
    assert resp.json()["api_scopes"] == ["deployments:read"]
