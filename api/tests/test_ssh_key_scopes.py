"""An SSH key records the scopes of the credential that added it
(`ssh-key-data-model`, `ssh-key-api`)."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from sqlmodel import select
from starlette.testclient import TestClient

from app.db import get_session
from app.main import app
from app.models import SshKeyORM, UserORM
from tests.conftest import CURRENT_TOS_VERSION, auth_header, handle_for, subject_for
from tests.test_ssh_keys_api import pub

OWNER = "owner@example.com"


def scoped(scope: str) -> dict[str, str]:
    return {**auth_header(OWNER), "X-Freepod-Scope": scope}


@pytest.fixture
def owner(db_session):
    app.dependency_overrides[get_session] = lambda: (yield db_session)
    user = UserORM(
        email=OWNER,
        keycloak_subject=subject_for(OWNER),
        handle=handle_for(OWNER),
        tos_accepted_version=CURRENT_TOS_VERSION,
    )
    db_session.add(user)
    db_session.commit()
    with TestClient(app) as client:
        yield client, user
    app.dependency_overrides.clear()


def url(user_id: int, fingerprint: str | None = None) -> str:
    base = f"/api/users/{user_id}/ssh-keys"
    return base if fingerprint is None else f"{base}/{quote(fingerprint, safe='')}"


def add(client, user, tmp_path, scope: str) -> dict:
    resp = client.post(url(user.id), json={"public_key": pub(tmp_path)}, headers=scoped(scope))
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_a_scoped_caller_stores_its_scopes(owner, tmp_path, db_session):
    client, user = owner
    key = add(client, user, tmp_path, "deployments:write git:write")
    assert key["scopes"] == "deployments:write git:write"
    assert db_session.exec(select(SshKeyORM)).one().scopes == "deployments:write git:write"


def test_unknown_names_are_stored_unchanged(owner, tmp_path):
    client, user = owner
    key = add(client, user, tmp_path, "deployments:write billing:read")
    assert key["scopes"] == "deployments:write billing:read"


def test_the_owner_stores_star(owner, tmp_path):
    client, user = owner
    assert add(client, user, tmp_path, "*")["scopes"] == "*"


def test_a_submission_cannot_name_scopes(owner, tmp_path):
    client, user = owner
    resp = client.post(
        url(user.id), json={"public_key": pub(tmp_path), "scopes": "*"}, headers=scoped("*")
    )
    assert resp.status_code == 422


def test_a_duplicate_keeps_the_broader_scopes(owner, tmp_path, db_session):
    client, user = owner
    line = pub(tmp_path)
    resp = client.post(url(user.id), json={"public_key": line}, headers=scoped("*"))
    assert resp.status_code == 201
    resp = client.post(url(user.id), json={"public_key": line}, headers=scoped("deployments:write"))
    assert resp.status_code == 409
    db_session.expire_all()
    assert [k.scopes for k in db_session.exec(select(SshKeyORM)).all()] == ["*"]


def test_every_key_is_listed_with_its_scopes(owner, tmp_path):
    client, user = owner
    add(client, user, tmp_path, "*")
    add(client, user, tmp_path, "deployments:write git:write")
    for scope in ("*", "deployments:read"):
        listed = client.get(url(user.id), headers=scoped(scope)).json()
        assert [k["scopes"] for k in listed] == ["*", "deployments:write git:write"]
    single = client.get(url(user.id, listed[1]["fingerprint"]), headers=scoped("*")).json()
    assert single == listed[1]
