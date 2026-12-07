"""A key records the delegate that added it, and a delegate sees and deletes
only its own keys (`ssh-key-data-model`, `ssh-key-api`)."""

from __future__ import annotations

from urllib.parse import quote

import pytest
from sqlmodel import select

from app.models import SshKeyORM
from tests.conftest import create_user, make_bare_deployment
from tests.test_deployment_selection import OWNER, person, through
from tests.test_ssh_keys_api import pub


@pytest.fixture
def studio(client, db_session):
    owner = create_user(client, OWNER)["id"]
    return owner, make_bare_deployment(db_session, owner).id


def url(owner: int, fingerprint: str | None = None) -> str:
    base = f"/api/users/{owner}/ssh-keys"
    return base if fingerprint is None else f"{base}/{quote(fingerprint, safe='')}"


def add(client, owner, headers, key: str) -> dict:
    resp = client.post(url(owner), json={"public_key": key, "label": "Laptop"}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_a_studios_key_records_its_delegate(client, db_session, studio, tmp_path):
    owner, studio_id = studio
    key = add(client, owner, through(studio_id), pub(tmp_path))
    assert key["delegate"] == f"deployment:{studio_id}"
    assert db_session.exec(select(SshKeyORM)).one().delegate_id == studio_id


def test_a_persons_key_records_none(client, db_session, studio, tmp_path):
    owner, _ = studio
    key = add(client, owner, person(), pub(tmp_path))
    assert key["delegate"] is None
    assert db_session.exec(select(SshKeyORM)).one().delegate_id is None


def test_the_owner_sees_whose_key_it_is(client, studio, tmp_path):
    owner, studio_id = studio
    laptop = add(client, owner, person(), pub(tmp_path))
    agent = add(client, owner, through(studio_id), pub(tmp_path))
    listed = {k["fingerprint"]: k["delegate"] for k in client.get(url(owner), headers=person()).json()}
    assert listed == {laptop["fingerprint"]: None, agent["fingerprint"]: f"deployment:{studio_id}"}


def test_a_studios_listing_omits_the_owners_key(client, studio, tmp_path):
    owner, studio_id = studio
    add(client, owner, person(), pub(tmp_path))
    agent = add(client, owner, through(studio_id), pub(tmp_path))
    listed = client.get(url(owner), headers=through(studio_id)).json()
    assert [k["fingerprint"] for k in listed] == [agent["fingerprint"]]


def test_a_studio_reads_its_own_key_but_not_the_owners(client, studio, tmp_path):
    owner, studio_id = studio
    laptop = add(client, owner, person(), pub(tmp_path))
    agent = add(client, owner, through(studio_id), pub(tmp_path))
    assert client.get(url(owner, agent["fingerprint"]), headers=through(studio_id)).status_code == 200
    assert client.get(url(owner, laptop["fingerprint"]), headers=through(studio_id)).status_code == 404


def test_another_studios_key_is_not_found(client, db_session, studio, tmp_path):
    owner, studio_id = studio
    other = make_bare_deployment(db_session, owner).id
    theirs = add(client, owner, through(other), pub(tmp_path))
    assert client.get(url(owner, theirs["fingerprint"]), headers=through(studio_id)).status_code == 404
    assert client.get(url(owner), headers=through(studio_id)).json() == []


def test_deleting_the_owners_key_through_a_studio_is_not_found(client, db_session, studio, tmp_path):
    owner, studio_id = studio
    laptop = add(client, owner, person(), pub(tmp_path))
    resp = client.delete(url(owner, laptop["fingerprint"]), headers=through(studio_id))
    assert resp.status_code == 404
    assert db_session.exec(select(SshKeyORM.fingerprint)).all() == [laptop["fingerprint"]]


def test_a_studio_deletes_its_own_key(client, db_session, studio, tmp_path):
    owner, studio_id = studio
    agent = add(client, owner, through(studio_id), pub(tmp_path))
    assert client.delete(url(owner, agent["fingerprint"]), headers=through(studio_id)).status_code == 204
    assert db_session.exec(select(SshKeyORM)).all() == []


def test_a_duplicate_through_a_studio_keeps_its_delegate_and_names_no_label(
    client, db_session, studio, tmp_path
):
    owner, studio_id = studio
    key = pub(tmp_path)
    laptop = add(client, owner, person(), key)
    resp = client.post(url(owner), json={"public_key": key}, headers=through(studio_id))
    assert resp.status_code == 409
    assert resp.json()["code"] == "duplicate_key"
    assert "Laptop" not in resp.json()["detail"]
    assert laptop["fingerprint"] in resp.json()["detail"]
    assert db_session.exec(select(SshKeyORM)).one().delegate_id is None


def test_a_persons_duplicate_still_names_the_label(client, studio, tmp_path):
    owner, studio_id = studio
    key = pub(tmp_path)
    add(client, owner, through(studio_id), key)
    resp = client.post(url(owner), json={"public_key": key}, headers=person())
    assert resp.status_code == 409
    assert "Laptop" in resp.json()["detail"]
