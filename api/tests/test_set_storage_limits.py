"""Changing and reading an app's limits through the service, REST and `caelus`
(deployment-storage-limits)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from uuid import uuid4

import pytest
import yaml
from sqlmodel import Session, select

from app.config import get_settings
from app.models import (
    AuditLogORM,
    DeploymentORM,
    DeploymentReleaseORM,
    DeploymentStorageORM,
    StorageKind,
    UserORM,
)
from app.models.core import DeploymentReconcileJobORM
from app.services import power, storage
from app.services.errors import CaelusException, DeploymentInProgressException, InvalidInputException
from app.services.jobs import JobService
from app.services.reconcile import DeploymentReconciler
from tests.conftest import ADMIN_EMAIL, auth_header
from tests.provisioner_utils import FakeProvisioner
from tests.test_storage import DATABASE, DISK, GIB, OBJECTS, count_selects, make_app, row


def _jobs(session, deployment_id) -> list[str]:
    session.expire_all()
    return [
        j.reason
        for j in session.exec(
            select(DeploymentReconcileJobORM).where(DeploymentReconcileJobORM.deployment_id == deployment_id)
        )
    ]


def _audit(session) -> list[AuditLogORM]:
    return list(session.exec(select(AuditLogORM).order_by(AuditLogORM.id)))


def _limits(session, deployment_id) -> tuple:
    session.expire_all()
    d = session.get(DeploymentORM, deployment_id)
    return d.disk_limit_bytes, d.database_limit_bytes, d.object_limit_bytes


def _measure(session, app, kind, used, usable=None, notified=None) -> None:
    session.add(
        DeploymentStorageORM(
            deployment_id=app.id,
            kind=kind,
            used_bytes=int(used * GIB),
            usable_bytes=None if usable is None else int(usable * GIB),
            measured_at=datetime(2027, 1, 1),
            notified_percent=notified,
        )
    )
    session.commit()


def _set(session, app, *, as_owner=True, **gib):
    return storage.set_storage_limits(
        session,
        user_id=app.user_id,
        deployment_id=app.id,
        actor=session.get(UserORM, app.user_id) if as_owner else None,
        limits={StorageKind(kind): int(size * GIB) for kind, size in gib.items()},
    )


def _patch(client, app, email=None, **body):
    return client.patch(
        f"/api/users/{app.user_id}/deployments/{app.id}/storage-limits",
        json=body,
        headers=auth_header(email or app.user.email),
    )


@pytest.fixture
def app(db_session):
    return make_app(db_session, database=True, objects=True)


# ── What may be set ───────────────────────────────────────────────────────


def test_raising_a_disk(db_session, app):
    _measure(db_session, app, DISK, 8.1, 9.73, notified=80)
    releases = len(db_session.exec(select(DeploymentReleaseORM)).all())
    read = _set(db_session, app, disk=50)
    [disk] = [s for s in read.storage if s.kind == DISK]
    assert (disk.limit_bytes, disk.percent, read.status) == (50 * GIB, 18, "ready")
    assert _jobs(db_session, app.id) == ["storage"]
    assert len(db_session.exec(select(DeploymentReleaseORM)).all()) == releases
    [entry] = _audit(db_session)
    assert (entry.user_id, entry.actor_user_id, entry.action) == (
        app.user_id, app.user_id, "storage.limits_changed",
    )
    assert entry.detail == {
        "deployment_id": str(app.id),
        "disk": {"from": 10 * GIB, "to": 50 * GIB},
    }


def test_the_same_limits_again_change_nothing(db_session, app):
    assert _set(db_session, app, disk=10).id == app.id
    assert (_jobs(db_session, app.id), _audit(db_session)) == ([], [])


def test_a_limit_that_equals_the_default_is_recorded(db_session, app):
    assert _limits(db_session, app.id) == (10 * GIB, None, None)
    _set(db_session, app, as_owner=False, objects=10)
    assert _limits(db_session, app.id) == (10 * GIB, None, 10 * GIB)
    assert _jobs(db_session, app.id) == ["storage"]
    [entry] = _audit(db_session)
    assert (entry.actor_user_id, entry.detail["objects"]) == (None, {"from": None, "to": 10 * GIB})


@pytest.mark.parametrize("email", [None, ADMIN_EMAIL], ids=["owner", "administrator"])
@pytest.mark.parametrize("kind", list(StorageKind))
def test_no_limit_goes_down(client, db_session, app, kind, email):
    setattr(app, kind.limit_field, 50 * GIB)
    db_session.commit()
    resp = _patch(client, app, email, **{kind.limit_field: 20 * GIB})
    assert (resp.status_code, resp.json()["code"]) == (422, "limit_too_low")


@pytest.mark.parametrize(
    "limits, code",
    [
        ({"disk": 9}, "limit_too_low"),
        ({"objects": 9}, "limit_too_low"),
        ({"disk": 251}, "limit_too_high"),
        ({"database": 20}, "limit_too_high"),
        ({"objects": 101}, "limit_too_high"),
        ({"database": 2, "objects": 5}, "limit_too_low"),
    ],
)
def test_impossible_limits_change_nothing(client, db_session, app, limits, code):
    before = _limits(db_session, app.id)
    resp = _patch(client, app, **{StorageKind(k).limit_field: v * GIB for k, v in limits.items()})
    assert (resp.status_code, resp.json().get("code")) == (422, code)
    assert _limits(db_session, app.id) == before
    assert (_jobs(db_session, app.id), _audit(db_session)) == ([], [])


def test_a_kind_that_the_app_does_not_have(db_session):
    app = make_app(db_session, claim=None)
    for kind in ("disk", "database", "objects"):
        with pytest.raises(InvalidInputException) as refused:
            _set(db_session, app, **{kind: 20})
        assert refused.value.code == "no_such_storage"


def test_only_administrators_and_the_platform_go_beyond_the_maximum(client, db_session, app):
    resp = _patch(client, app, ADMIN_EMAIL, database_limit_bytes=20 * GIB)
    assert resp.status_code == 200, resp.text
    [database] = [s for s in resp.json()["storage"] if s["kind"] == "database"]
    assert (database["limit_bytes"], database["max_bytes"]) == (20 * GIB, 20 * GIB)
    _finish(db_session)
    # The owner keeps it, but can't raise it.
    assert _patch(client, app, database_limit_bytes=20 * GIB).status_code == 200
    resp = _patch(client, app, database_limit_bytes=21 * GIB)
    assert resp.json()["code"] == "limit_too_high"


def _finish(session) -> None:
    for job in session.exec(select(DeploymentReconcileJobORM)):
        job.status = "done"
        session.add(job)
    session.commit()


def test_an_account_without_a_payment_method_cannot_raise_a_free_limit(db_session, app, monkeypatch):
    free = get_settings().model_copy(update={"free_disk_limit_bytes": 5 * GIB})
    monkeypatch.setattr(storage, "get_settings", lambda: free)
    with pytest.raises(InvalidInputException) as refused:
        _set(db_session, app, disk=11)
    assert refused.value.code == "limit_too_high"
    [disk, *_] = storage.reads(db_session, [app])[app.id]
    assert disk.max_bytes == disk.limit_bytes == 10 * GIB


@pytest.mark.parametrize(
    "gib, notified", [(12, 80), (50, None), (10.5, 100)], ids=["a little", "a lot", "hardly"]
)
def test_an_email_can_be_sent_again_after_raising(db_session, app, gib, notified):
    _measure(db_session, app, DISK, 9.73, 9.73, notified=100)
    _set(db_session, app, disk=gib)
    assert row(db_session, app.id).notified_percent == notified


# ── When ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", ["provisioning", "deleting"])
def test_an_app_that_is_changing_is_refused(client, db_session, app, status):
    app.status = status
    db_session.commit()
    resp = _patch(client, app, disk_limit_bytes=50 * GIB)
    assert (resp.status_code, resp.json()["code"]) == (409, "deployment_not_ready")


def test_an_app_whose_removal_failed_is_refused(client, db_session, app):
    app.status, app.deleted_at = "error", datetime.now(UTC)
    db_session.commit()
    resp = _patch(client, app, disk_limit_bytes=50 * GIB)
    assert (resp.status_code, resp.json()["code"]) == (409, "deployment_not_ready")
    assert _jobs(db_session, app.id) == []


def test_maintenance_is_refused(client, db_session, app):
    power.begin_maintenance(db_session, deployment_id=app.id)
    _finish(db_session)
    resp = _patch(client, app, disk_limit_bytes=50 * GIB)
    assert (resp.status_code, resp.json()["code"]) == (409, "under_maintenance")


@pytest.mark.parametrize("status", ["ready", "error"])
def test_an_open_job_is_refused_and_leaves_nothing_behind(client, db_session, app, status):
    app.status = status
    _measure(db_session, app, DISK, 8.1, 9.73, notified=80)
    JobService(db_session).enqueue_job(deployment_id=app.id, reason="update")
    db_session.commit()
    releases = len(db_session.exec(select(DeploymentReleaseORM)).all())
    assert _patch(client, app, disk_limit_bytes=50 * GIB).status_code == 409
    assert _limits(db_session, app.id)[0] == 10 * GIB
    assert row(db_session, app.id).notified_percent == 80
    assert (_jobs(db_session, app.id), _audit(db_session)) == (["update"], [])
    assert len(db_session.exec(select(DeploymentReleaseORM)).all()) == releases


def test_a_failed_app_gets_a_new_release(db_session, app):
    app.status, app.last_error = "error", "disk full"
    db_session.commit()
    before = app.desired_release_id
    read = _set(db_session, app, disk=50)
    assert read.status == "provisioning"
    db_session.expire_all()
    release = app.desired_release
    assert release.id != before
    assert (release.template_id, release.number) == (app.desired_template_id, 2)
    assert _limits(db_session, app.id)[0] == 50 * GIB
    assert _jobs(db_session, app.id) == ["update"]
    assert len(_audit(db_session)) == 1


def test_two_changes_at_once(test_database, db_session, app):
    user_id, deployment_id = app.user_id, app.id

    def change(gib: int):
        with Session(test_database.engine) as session:
            try:
                storage.set_storage_limits(
                    session, user_id=user_id, deployment_id=deployment_id, actor=None, limits={DISK: gib * GIB}
                )
                return gib
            except CaelusException as exc:
                return exc

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(change, (20, 30)))
    [won] = [r for r in results if isinstance(r, int)]
    [lost] = [r for r in results if not isinstance(r, int)]
    # The later one finds a job, or a disk that is already larger.
    assert isinstance(lost, DeploymentInProgressException) or lost.code == "limit_too_low"
    assert _limits(db_session, deployment_id)[0] == won * GIB
    assert (len(_jobs(db_session, deployment_id)), len(_audit(db_session))) == (1, 1)


@pytest.mark.parametrize("status", ["ready", "error"])
def test_the_reconcile_gives_the_chart_the_new_size(db_session, status):
    app = make_app(db_session, status=status)
    release = app.desired_release_id
    _set(db_session, app, disk=50)
    provisioner = FakeProvisioner()
    DeploymentReconciler(session=db_session, provisioner=provisioner).reconcile(app.id)
    [values] = [c[1]["values"] for c in provisioner.calls if c[0] == "helm_upgrade_install"]
    assert values["caelus"]["plan"]["storageSize"] == "50Gi"
    db_session.expire_all()
    assert app.status == "ready"
    assert (app.applied_release_id == release) == (status == "ready")


# ── REST ──────────────────────────────────────────────────────────────────


def test_who_may_change_limits(client, db_session, app):
    other = make_app(db_session)
    assert _patch(client, app, other.user.email, disk_limit_bytes=50 * GIB).status_code == 403
    missing = client.patch(
        f"/api/users/{app.user_id}/deployments/{uuid4()}/storage-limits",
        json={"disk_limit_bytes": GIB},
        headers=auth_header(app.user.email),
    )
    assert missing.status_code == 404
    resp = _patch(client, app, disk_limit_bytes=50 * GIB)
    assert resp.status_code == 200, resp.text
    assert resp.json()["storage"][0]["limit_bytes"] == 50 * GIB


@pytest.mark.parametrize(
    "body", [{"disk_limit_bytes": 0}, {"disk_limit_bytes": 2**63}, {"disk": 5}, {"image": "x"}]
)
def test_a_malformed_request(client, app, body):
    assert _patch(client, app, **body).status_code == 422


# ── Reading ───────────────────────────────────────────────────────────────


def test_the_read_shows_each_kind_in_order(client, db_session, app):
    _measure(db_session, app, DISK, 8.1, 9.73)
    _measure(db_session, app, OBJECTS, 1)
    url = f"/api/users/{app.user_id}/deployments"
    headers = auth_header(app.user.email)
    expected = [
        {"kind": "disk", "used_bytes": int(8.1 * GIB), "limit_bytes": 10 * GIB, "percent": 83,
         "max_bytes": 250 * GIB, "measured_at": "2027-01-01T00:00:00"},
        {"kind": "database", "used_bytes": None, "limit_bytes": GIB, "percent": None,
         "max_bytes": 10 * GIB, "measured_at": None},
        {"kind": "objects", "used_bytes": GIB, "limit_bytes": 10 * GIB, "percent": 10,
         "max_bytes": 100 * GIB, "measured_at": "2027-01-01T00:00:00"},
    ]
    assert client.get(f"{url}/{app.id}", headers=headers).json()["storage"] == expected
    assert client.get(url, headers=headers).json()[0]["storage"] == expected


def test_an_app_without_storage(client, db_session):
    app = make_app(db_session, claim=None)
    url = f"/api/users/{app.user_id}/deployments/{app.id}"
    assert client.get(url, headers=auth_header(app.user.email)).json()["storage"] == []


def test_the_list_reads_the_same_for_one_app_and_for_many(db_session):
    from app.services.deployments import list_deployments

    def count():
        db_session.expunge_all()
        return count_selects(db_session, lambda: list_deployments(db_session))

    make_app(db_session)
    one = count()
    for _ in range(4):
        make_app(db_session)
    assert count() == one


# ── caelus ────────────────────────────────────────────────────────────────


def test_the_command_goes_beyond_the_maximum_and_prints_the_app(cli_runner, db_session, app):
    runner, cli_app = cli_runner
    command = ["set-storage-limits", "--user-id", str(app.user_id), "--deployment-id", str(app.id)]
    result = runner.invoke(cli_app, [*command, "--disk-gb", "50", "--database-gb", "20"])
    assert result.exit_code == 0, result.output
    printed = {s["kind"]: s["limit_bytes"] for s in yaml.safe_load(result.stdout)["storage"]}
    assert printed == {"disk": 50 * GIB, "database": 20 * GIB, "objects": 10 * GIB}
    assert _jobs(db_session, app.id) == ["storage"]
    assert _audit(db_session)[0].actor_user_id is None
    _finish(db_session)
    result = runner.invoke(cli_app, [*command, "--disk-gb", "20"])
    assert result.exit_code == 1
    assert "limit_too_low" in result.stderr
