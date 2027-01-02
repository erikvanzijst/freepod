"""Deployment reads report power from the database alone
(deployment-power-data-model)."""

from __future__ import annotations

import subprocess
from datetime import datetime

import pytest
from sqlalchemy import event

from app.models import DeploymentORM
from app.models.core import DeploymentPowerORM
from app.services import deployments as deployment_service
from tests.conftest import ADMIN_EMAIL, make_bare_deployment

NO_DATES = {"starts_again_at": None, "can_start_at": None, "kept_until": None}


def _admin_id(db_session) -> int:
    from app.models import UserORM
    from sqlmodel import select

    return db_session.exec(select(UserORM).where(UserORM.email == ADMIN_EMAIL)).one().id


def _power(db_session, deployment: DeploymentORM, state: str, reason: str = "manual") -> DeploymentPowerORM:
    row = DeploymentPowerORM(deployment_id=deployment.id, state=state, reason=reason)
    db_session.add(row)
    db_session.flush()
    return row


def _set(db_session, deployment, *, desired=None, applied=None) -> None:
    deployment.desired_power_id = desired.id if desired is not None else None
    deployment.applied_power_id = applied.id if applied is not None else None
    db_session.add(deployment)
    db_session.commit()


def _read(client, deployment) -> dict:
    resp = client.get(f"/api/users/{deployment.user_id}/deployments/{deployment.id}")
    assert resp.status_code == 200, resp.text
    return resp.json()["power"]


def test_a_never_stopped_deployment_reads_running(client, db_session):
    deployment = make_bare_deployment(db_session, _admin_id(db_session))
    assert _read(client, deployment) == {"desired": "running", "applied": "running", "reason": None, **NO_DATES}


def test_a_stopping_deployment(client, db_session):
    deployment = make_bare_deployment(db_session, _admin_id(db_session))
    stop = _power(db_session, deployment, "stopped")
    _set(db_session, deployment, desired=stop)
    assert _read(client, deployment) == {"desired": "stopped", "applied": "running", "reason": "manual", **NO_DATES}


def test_a_stopped_deployment(client, db_session):
    deployment = make_bare_deployment(db_session, _admin_id(db_session))
    stop = _power(db_session, deployment, "stopped", reason="payment")
    _set(db_session, deployment, desired=stop, applied=stop)
    read = _read(client, deployment)
    assert (read["desired"], read["applied"], read["reason"]) == ("stopped", "stopped", "payment")


def test_a_starting_deployment_has_no_reason(client, db_session):
    deployment = make_bare_deployment(db_session, _admin_id(db_session))
    stop = _power(db_session, deployment, "stopped")
    start = _power(db_session, deployment, "running")
    _set(db_session, deployment, desired=start, applied=stop)
    assert _read(client, deployment) == {"desired": "running", "applied": "stopped", "reason": None, **NO_DATES}


@pytest.mark.parametrize(
    ("covered", "held", "starts_again_at", "kept_until"),
    [
        (True, datetime(2027, 1, 31, 23, 59), "2027-02-01", None),
        (True, datetime(2027, 12, 5), "2028-01-01", None),
        (False, datetime(2027, 1, 2, 0, 0), None, "2027-03-03"),
        (False, datetime(2027, 1, 2, 23, 59), None, "2027-03-03"),
    ],
)
def test_a_held_deployment_has_one_date(client, db_session, covered, held, starts_again_at, kept_until):
    deployment = make_bare_deployment(db_session, _admin_id(db_session))
    deployment.desired_template.product.free_allowance = covered
    stop = _power(db_session, deployment, "stopped", reason="payment")
    stop.created_at = held
    _set(db_session, deployment, desired=stop, applied=stop)
    read = _read(client, deployment)
    assert (read["starts_again_at"], read["kept_until"]) == (starts_again_at, kept_until)


@pytest.mark.parametrize(
    ("before", "covered", "starts_again_at", "can_start_at", "kept_until"),
    [
        ([("stopped", None)], True, None, "2027-02-01", None),
        ([("stopped", None), ("running", None)], True, "2027-02-01", None, None),
        ([("running", None), ("stopped", "no room")], True, "2027-02-01", None, None),
        ([("stopped", None), ("running", "it crashes")], True, None, "2027-02-01", None),
        ([("stopped", None)], False, None, None, "2027-03-21"),
    ],
)
def test_a_held_deployment_that_its_owner_had_stopped(
    client, db_session, before, covered, starts_again_at, can_start_at, kept_until
):
    deployment = make_bare_deployment(db_session, _admin_id(db_session))
    deployment.desired_template.product.free_allowance = covered
    for state, error in before:
        row = _power(db_session, deployment, state)
        row.ended_at, row.error = datetime(2027, 1, 5), error
    held = _power(db_session, deployment, "stopped", reason="payment")
    held.created_at = datetime(2027, 1, 20)
    _set(db_session, deployment, desired=held, applied=held)
    expected = {
        "starts_again_at": starts_again_at, "can_start_at": can_start_at, "kept_until": kept_until,
    }
    listed = client.get(f"/api/users/{deployment.user_id}/deployments").json()
    for read in (_read(client, deployment), *(d["power"] for d in listed if d["id"] == str(deployment.id))):
        assert {key: read[key] for key in expected} == expected
    assert len(listed) == 1


@pytest.fixture
def no_kubectl(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError(f"a deployment read ran a command: {args!r}")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)


def _statements_listing(db_session, user_id: int) -> tuple[list[str], list]:
    statements: list[str] = []

    def record(conn, cursor, statement, *args):
        statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        db_session.expire_all()
        reads = deployment_service.list_deployments(db_session, user_id=user_id)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return statements, reads


def test_listing_reads_power_without_a_query_per_deployment(db_session, client, no_kubectl):
    user_id = _admin_id(db_session)
    first = make_bare_deployment(db_session, user_id)
    stop = _power(db_session, first, "stopped", reason="payment")
    _set(db_session, first, desired=stop)
    single, reads = _statements_listing(db_session, user_id)
    assert reads[0].power.starts_again_at is not None

    for state, reason in (("stopped", "manual"), ("running", "manual"), ("stopped", "payment")):
        deployment = make_bare_deployment(db_session, user_id)
        row = _power(db_session, deployment, state, reason=reason)
        _set(db_session, deployment, desired=row, applied=row)

    many, reads = _statements_listing(db_session, user_id)
    assert len(many) == len(single)
    assert "deployment_power" in many[0]
    assert sorted((r.power.desired, r.power.applied) for r in reads) == [
        ("running", "running"),
        ("stopped", "running"),
        ("stopped", "stopped"),
        ("stopped", "stopped"),
    ]


def test_power_rows_are_removed_with_their_deployment(db_session, client):
    from sqlalchemy import delete, func, select

    deployment = make_bare_deployment(db_session, _admin_id(db_session))
    stop = _power(db_session, deployment, "stopped")
    _set(db_session, deployment, desired=stop, applied=stop)
    deployment_id = deployment.id

    db_session.execute(delete(DeploymentORM).where(DeploymentORM.id == deployment_id))
    db_session.commit()
    remaining = db_session.execute(
        select(func.count()).select_from(DeploymentPowerORM).where(DeploymentPowerORM.deployment_id == deployment_id)
    ).scalar()
    assert remaining == 0
