"""The owner lists every delegate with its selection (`deployment-selection`)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.models import DeploymentORM
from tests.conftest import create_user, make_bare_deployment
from tests.test_deployment_api_scopes import STUDIO, with_grant
from tests.test_deployment_selection import OTHER, OWNER, grant, person, through


def url(owner: int) -> str:
    return f"/api/users/{owner}/delegations"


@pytest.fixture
def account(client, db_session):
    """Two studios, the first created first, holding blog and shop; the second
    holding nothing; and a Nextcloud that holds blog without any grant."""
    owner = create_user(client, OWNER)["id"]
    first = with_grant(db_session, make_bare_deployment(db_session, owner), STUDIO)
    second = with_grant(db_session, make_bare_deployment(db_session, owner), STUDIO)
    first.created_at = datetime.now(UTC) - timedelta(days=2)
    second.created_at = datetime.now(UTC) - timedelta(days=1)
    db_session.commit()
    blog, shop, nextcloud = (make_bare_deployment(db_session, owner) for _ in range(3))
    grant(db_session, first.id, blog.id)
    grant(db_session, first.id, shop.id)
    grant(db_session, nextcloud.id, blog.id)
    return owner, first, second, blog, shop


def test_two_studios_oldest_first(client, account):
    owner, first, second, blog, shop = account
    resp = client.get(url(owner), headers=person())
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "delegates": [
            {"deployment_id": str(first.id), "deployments": [str(blog.id), str(shop.id)]},
            {"deployment_id": str(second.id), "deployments": []},
        ]
    }


@pytest.mark.parametrize("status", ["deleting", "deleted"])
def test_a_studio_being_deleted_is_left_out(client, db_session, account, status):
    owner, first, second, _, _ = account
    db_session.get(DeploymentORM, first.id).status = status
    db_session.commit()
    delegates = client.get(url(owner), headers=person()).json()["delegates"]
    assert [d["deployment_id"] for d in delegates] == [str(second.id)]


def test_a_studio_whose_deletion_failed_is_left_out(client, db_session, account):
    owner, first, second, _, _ = account
    deployment = db_session.get(DeploymentORM, first.id)
    deployment.status = "error"
    deployment.deleted_at = datetime.now(UTC)
    db_session.commit()
    delegates = client.get(url(owner), headers=person()).json()["delegates"]
    assert [d["deployment_id"] for d in delegates] == [str(second.id)]


def test_a_deleted_app_is_skipped_within_a_selection(client, db_session, account):
    owner, first, _, blog, shop = account
    db_session.get(DeploymentORM, blog.id).status = "deleted"
    db_session.commit()
    delegates = client.get(url(owner), headers=person()).json()["delegates"]
    assert delegates[0] == {"deployment_id": str(first.id), "deployments": [str(shop.id)]}


def test_an_app_being_deleted_keeps_its_place(client, db_session, account):
    owner, _, _, blog, shop = account
    db_session.get(DeploymentORM, blog.id).status = "deleting"
    db_session.commit()
    delegates = client.get(url(owner), headers=person()).json()["delegates"]
    assert delegates[0]["deployments"] == [str(blog.id), str(shop.id)]


def test_an_account_without_delegates(client):
    owner = create_user(client, OTHER)["id"]
    assert client.get(url(owner), headers=person(OTHER)).json() == {"delegates": []}


def test_a_delegate_caller_is_refused(client, account):
    owner, first, *_ = account
    resp = client.get(url(owner), headers=through(first.id))
    assert resp.status_code == 403
    assert resp.json()["code"] == "delegate_refused"


def test_another_person_is_refused(client, account):
    owner = account[0]
    create_user(client, OTHER)
    assert client.get(url(owner), headers=person(OTHER)).status_code == 403


def test_an_administrator_reads_another_account(client, account):
    owner = account[0]
    assert client.get(url(owner)).json() == client.get(url(owner), headers=person()).json()
