"""`x-caelus-immutable`: a created deployment holds the value, and no update may
change or drop it (deployment-immutable-values)."""

from __future__ import annotations

import json
from uuid import UUID

import pytest
from sqlmodel import select

from app.models import DeploymentORM, DeploymentReleaseORM
from tests.conftest import (
    auth_header,
    client,  # noqa: F401
    create_free_plan_template,
    create_user,
    db_session,  # noqa: F401
)
from tests.test_deployment_identity import _queued_jobs, _ready, _release_count

OWNER = "owner@example.com"


def _schema(*, marked: bool = True, declares: bool = True) -> dict:
    auth: dict = {"access": {"type": "string"}}
    if declares:
        auth["enabled"] = {"type": "boolean", "default": False}
        if marked:
            auth["enabled"]["x-caelus-immutable"] = True
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "host": {"type": "string", "title": "hostname"},
            "image": {"type": "string"},
            "auth": {"type": "object", "additionalProperties": False, "properties": auth},
        },
    }


def _template(client, product_id: int, version: str, schema: dict) -> int:
    resp = client.post(
        f"/api/products/{product_id}/templates",
        json={"chart_ref": "oci://example/chart", "chart_version": version, "values_schema_json": schema},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


@pytest.fixture
def product(client, db_session):
    user_id = create_user(client, OWNER)["id"]
    product_id = client.post("/api/products", json={"name": "Nextcloud", "description": "d"}).json()["id"]
    return user_id, product_id, create_free_plan_template(db_session, product_id)


def _canonical(client, product_id: int, template_id: int) -> None:
    client.put(f"/api/products/{product_id}", json={"template_id": template_id})


def _create(client, product, template_id: int, user_values: dict | None) -> dict:
    user_id, _, plan_id = product
    body = {"desired_template_id": template_id, "plan_template_id": plan_id}
    if user_values is not None:
        body["user_values_json"] = user_values
    resp = client.post(f"/api/users/{user_id}/deployments", json=body, headers=auth_header(OWNER))
    assert resp.status_code == 201, resp.text
    return resp.json()["deployment"]


def _put(client, product, deployment_id, **body):
    return client.put(
        f"/api/users/{product[0]}/deployments/{deployment_id}", json=body, headers=auth_header(OWNER)
    )


def _stored(db_session, deployment_id) -> dict | None:
    db_session.expire_all()
    return db_session.get(DeploymentORM, UUID(str(deployment_id))).user_values_json


def _first_release_values(db_session, deployment_id) -> dict | None:
    return db_session.exec(
        select(DeploymentReleaseORM.values_json)
        .where(DeploymentReleaseORM.deployment_id == UUID(str(deployment_id)))
        .where(DeploymentReleaseORM.number == 1)
    ).one()


@pytest.fixture
def held(client, db_session, product):
    """A ready deployment holding `auth.enabled: false` on a marking template."""
    template_id = _template(client, product[1], "1.0.0", _schema())
    _canonical(client, product[1], template_id)
    created = _create(client, product, template_id, {"host": "a.example.com", "auth": {"enabled": False}})
    _ready(db_session, created["id"])
    return created["id"], template_id


def _assert_refused(resp, db_session, deployment_id, releases: int = 1) -> None:
    assert (resp.status_code, resp.json()["code"]) == (409, "immutable_value"), resp.text
    assert "auth.enabled" in resp.json()["detail"]
    assert _release_count(db_session, deployment_id) == releases
    assert _queued_jobs(db_session, deployment_id) == 0
    assert _stored(db_session, deployment_id) == {"host": "a.example.com", "auth": {"enabled": False}}


def test_changing_a_held_value_is_refused(client, db_session, product, held):
    deployment_id, _ = held
    resp = _put(client, product, deployment_id, user_values_json={"host": "a.example.com", "auth": {"enabled": True}})
    _assert_refused(resp, db_session, deployment_id)


@pytest.mark.parametrize(
    "values",
    [{"host": "a.example.com"}, {"host": "a.example.com", "auth": {"access": "listed"}}],
    ids=["object dropped", "member dropped"],
)
def test_removing_a_held_value_is_refused(client, db_session, product, held, values):
    deployment_id, _ = held
    _assert_refused(_put(client, product, deployment_id, user_values_json=values), db_session, deployment_id)


def test_sending_a_held_value_back_unchanged_is_accepted(client, db_session, product, held):
    deployment_id, _ = held
    values = {"host": "a.example.com", "image": "nextcloud:31", "auth": {"enabled": False}}
    resp = _put(client, product, deployment_id, user_values_json=values)
    assert resp.status_code == 200, resp.text
    assert _stored(db_session, deployment_id) == values
    assert _release_count(db_session, deployment_id) == 2


def test_an_update_carrying_no_values_keeps_the_held_one(client, db_session, product, held):
    deployment_id, _ = held
    assert _put(client, product, deployment_id, name="Renamed").status_code == 200
    assert _stored(db_session, deployment_id) == {"host": "a.example.com", "auth": {"enabled": False}}


def test_a_value_the_deployment_does_not_hold_may_be_set_once(client, db_session, product):
    unmarked = _template(client, product[1], "1.0.0", _schema(declares=False))
    _canonical(client, product[1], unmarked)
    created = _create(client, product, unmarked, {"host": "a.example.com"})
    _ready(db_session, created["id"])
    marking = _template(client, product[1], "2.0.0", _schema())

    moved = _put(
        client, product, created["id"],
        desired_template_id=marking, user_values_json={"host": "a.example.com", "auth": {"enabled": False}},
    )
    assert moved.status_code == 200, moved.text
    assert _stored(db_session, created["id"]) == {"host": "a.example.com", "auth": {"enabled": False}}
    _ready(db_session, created["id"])

    resp = _put(client, product, created["id"], user_values_json={"host": "a.example.com", "auth": {"enabled": True}})
    _assert_refused(resp, db_session, created["id"], releases=2)


@pytest.mark.parametrize("declares", [True, False], ids=["unmarked", "undeclared"])
def test_a_move_to_a_template_without_the_marker_may_change_it(client, db_session, product, held, declares):
    deployment_id, _ = held
    target = _template(client, product[1], "2.0.0", _schema(marked=False, declares=declares))
    values = {"host": "a.example.com", "auth": {"enabled": True}} if declares else {"host": "a.example.com"}
    resp = _put(client, product, deployment_id, desired_template_id=target, user_values_json=values)
    assert resp.status_code == 200, resp.text
    assert _stored(db_session, deployment_id) == values


def test_a_move_to_a_marking_template_keeps_the_held_value(client, db_session, product, held):
    deployment_id, _ = held
    target = _template(client, product[1], "2.0.0", _schema())
    resp = _put(
        client, product, deployment_id,
        desired_template_id=target, user_values_json={"host": "a.example.com", "auth": {"enabled": True}},
    )
    _assert_refused(resp, db_session, deployment_id)


def test_an_admin_cli_update_is_refused_like_the_owners(cli_runner, client, db_session, product, held):
    deployment_id, _ = held
    runner, app = cli_runner
    result = runner.invoke(
        app,
        [
            "update-deployment", "--user-id", str(product[0]), "--deployment-id", str(deployment_id),
            "--user-values-json", json.dumps({"host": "a.example.com", "auth": {"enabled": True}}),
        ],
    )
    assert result.exit_code == 1
    assert "'auth.enabled' was chosen when this app was deployed" in result.output
    assert _release_count(db_session, deployment_id) == 1
    assert _stored(db_session, deployment_id) == {"host": "a.example.com", "auth": {"enabled": False}}


def test_a_create_that_omits_the_value_holds_the_default(client, db_session, product):
    template_id = _template(client, product[1], "1.0.0", _schema())
    _canonical(client, product[1], template_id)
    created = _create(client, product, template_id, {"host": "a.example.com", "auth": {"access": "listed"}})

    expected = {"host": "a.example.com", "auth": {"access": "listed", "enabled": False}}
    assert created["user_values_json"] == expected
    assert _stored(db_session, created["id"]) == expected
    assert _first_release_values(db_session, created["id"]) == expected

    _ready(db_session, created["id"])
    resp = _put(client, product, created["id"], user_values_json={**expected, "auth": {"enabled": True}})
    assert (resp.status_code, resp.json()["code"]) == (409, "immutable_value")


def test_a_create_that_sends_the_value_holds_it(client, db_session, product):
    template_id = _template(client, product[1], "1.0.0", _schema())
    _canonical(client, product[1], template_id)
    created = _create(client, product, template_id, {"host": "a.example.com", "auth": {"enabled": True}})
    assert _stored(db_session, created["id"]) == {"host": "a.example.com", "auth": {"enabled": True}}


def test_a_create_without_any_values_holds_the_default(client, db_session, product):
    template_id = _template(client, product[1], "1.0.0", _schema())
    _canonical(client, product[1], template_id)
    created = _create(client, product, template_id, None)
    assert _stored(db_session, created["id"]) == {"auth": {"enabled": False}}


def test_a_create_on_an_unmarked_template_stores_what_was_sent(client, db_session, product):
    template_id = _template(client, product[1], "1.0.0", _schema(marked=False))
    _canonical(client, product[1], template_id)
    created = _create(client, product, template_id, {"host": "a.example.com"})
    assert _stored(db_session, created["id"]) == {"host": "a.example.com"}
