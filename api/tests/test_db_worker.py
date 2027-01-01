"""The database housekeeping worker: the quota tick and its guards."""

from __future__ import annotations

import psycopg
import pytest
from datetime import UTC, datetime, timedelta
from sqlalchemy import event
from sqlmodel import Session, select

from app import db_worker
from app.config import CaelusSettings
from app.models import DeploymentORM, DeploymentStorageORM, NotificationORM, StorageKind
from app.services import relational_storage as rs
from app.services.errors import IntegrityException
from tests import tenant_cluster
from tests.conftest import TEST_DATABASE_URL
from tests.test_relational_storage import (  # noqa: F401  (fixtures)
    KEY,
    _bootstrapped_cluster,
    _clean_cluster,
    _connect_as_tenant,
    _deployment,
    _keyring,
    _sizes,
    settings,
    tenant_db,
)


@pytest.fixture
def session(test_database, db_session):
    with Session(test_database.engine) as session:
        yield session


def _tick_at(session, tenant_db, settings, deployment, percent: float) -> db_worker.TickResult:
    """Sweep as though every database were `percent` of this one's allowance."""
    size = int(rs.resolve_quota_bytes(deployment) * percent / 100)
    with _sizes(tenant_db, lambda _name: size):
        return db_worker.quota_tick(session, tenant_db=tenant_db, settings=settings)


# ── Tick guarding ─────────────────────────────────────────────────────────


def test_a_failing_tick_does_not_stop_the_others():
    """Purge performs the only irreversible operation here, so a bug in one
    tick must not take quota enforcement down with it."""
    ran: list[str] = []

    def boom() -> db_worker.TickResult:
        ran.append("boom")
        raise RuntimeError("tick exploded")

    def fine() -> db_worker.TickResult:
        ran.append("fine")
        return db_worker.TickResult(name="fine", swept=1)

    results = db_worker.run_ticks([boom, fine])

    assert ran == ["boom", "fine"]
    assert [r.name for r in results] == ["fine"]


def test_one_deployments_failure_does_not_abandon_the_fleet(
    session, tenant_db, settings, monkeypatch
):
    healthy = _deployment(session)
    rs.ensure_database(session, healthy, tenant_db=tenant_db, settings=settings)
    broken = _deployment(session)
    rs.ensure_database(session, broken, tenant_db=tenant_db, settings=settings)

    real = rs.evaluate_quota_state

    def evaluate(session_, deployment, **kwargs):
        if deployment.id == broken.id:
            raise RuntimeError("measurement blew up")
        return real(session_, deployment, **kwargs)

    monkeypatch.setattr(rs, "evaluate_quota_state", evaluate)
    monkeypatch.setattr(db_worker.relational_storage, "evaluate_quota_state", evaluate)

    result = db_worker.quota_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.swept == 1
    assert str(broken.id) in result.failed


# ── The sweep ─────────────────────────────────────────────────────────────


def test_the_sweep_walks_a_deployment_up_the_ladder_and_back(
    session, tenant_db, settings
):
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    assert _tick_at(session, tenant_db, settings, deployment, 10).swept == 1
    assert rs.get_record(session, deployment).quota_state == rs.QUOTA_OK

    for percent, expected in (
        (85, rs.QUOTA_WARNED),
        (100, rs.QUOTA_READONLY),
        (150, rs.QUOTA_BLOCKED),
        (120, rs.QUOTA_READONLY),
        (10, rs.QUOTA_OK),
    ):
        result = _tick_at(session, tenant_db, settings, deployment, percent)
        assert rs.get_record(session, deployment).quota_state == expected
        assert str(deployment.id) in result.changed

    # Back at the bottom the tenant writes again, which is the property the
    # state name is standing in for.
    with _connect_as_tenant(credentials) as conn:
        conn.execute("CREATE TABLE writable_again (id int)")


def test_a_deployment_awaiting_purge_is_left_alone(session, tenant_db, settings):
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    rs.teardown_database(session, deployment, tenant_db=tenant_db, settings=settings)

    result = db_worker.quota_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.swept == 0
    assert not tenant_db.fetchval(
        "SELECT rolcanlogin FROM pg_roles WHERE rolname = %s", (credentials.user,)
    )


# ── What a sweep costs, and what it still repairs ─────────────────────────


def _can_log_in(tenant_db, credentials) -> bool:
    return tenant_db.fetchval(
        "SELECT rolcanlogin FROM pg_roles WHERE rolname = %s", (credentials.user,)
    )


def test_unchanged_databases_cost_the_same_for_one_and_for_many(
    session, tenant_db, settings, monkeypatch
):
    deployment = _deployment(session)
    rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    connect, execute = psycopg.connect, psycopg.Connection.execute

    def second_sweep() -> list[str]:
        _tick_at(session, tenant_db, settings, deployment, 85)
        seen: list[str] = []

        def spy_connect(**kwargs):
            seen.append("connect")
            return connect(**kwargs)

        def spy_execute(self, statement, params=None):
            seen.append(statement.as_string())
            return execute(self, statement, params)

        def spy_own(_conn, _cursor, statement, *_args):
            seen.append(statement)

        event.listen(session.get_bind(), "before_cursor_execute", spy_own)
        try:
            with monkeypatch.context() as patch:
                patch.setattr(psycopg, "connect", spy_connect)
                patch.setattr(psycopg.Connection, "execute", spy_execute)
                _tick_at(session, tenant_db, settings, deployment, 85)
        finally:
            event.remove(session.get_bind(), "before_cursor_execute", spy_own)
        return seen

    one = second_sweep()
    for _ in range(3):
        rs.ensure_database(session, _deployment(session), tenant_db=tenant_db, settings=settings)
    many = second_sweep()

    assert one.count("connect") == 1
    assert not any("ALTER" in statement for statement in one)
    assert len(many) == len(one)


@pytest.mark.parametrize(
    "percent, tampering, expected",
    [
        (100, "RESET default_transaction_read_only", "on"),
        (100, "SET default_transaction_read_only = off", "on"),
        (10, "SET default_transaction_read_only = on", None),
    ],
)
def test_a_changed_read_only_setting_is_put_back(
    session, tenant_db, settings, percent, tampering, expected
):
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    _tick_at(session, tenant_db, settings, deployment, percent)

    with _connect_as_tenant(credentials, autocommit=True) as conn:
        conn.execute("SET default_transaction_read_only = off")
        conn.execute(f"ALTER DATABASE {credentials.database} {tampering}")
    _tick_at(session, tenant_db, settings, deployment, percent)

    found = tenant_db.database_settings(credentials.database)
    assert found.get("default_transaction_read_only") == expected


@pytest.mark.parametrize("percent, tampering, expected", [(10, "NOLOGIN", True), (150, "LOGIN", False)])
def test_a_changed_login_is_put_back(session, tenant_db, settings, percent, tampering, expected):
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    _tick_at(session, tenant_db, settings, deployment, percent)

    tenant_db.execute(f"ALTER ROLE {{role}} {tampering}", identifiers={"role": credentials.user})
    _tick_at(session, tenant_db, settings, deployment, percent)

    assert _can_log_in(tenant_db, credentials) is expected


def test_a_teardown_during_the_sweep_is_not_undone(
    session, test_database, tenant_db, settings, monkeypatch
):
    """The sweep lists the databases first, so its list can be out of date."""
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    deployment_id = deployment.id
    real = tenant_db.database_statuses

    def statuses(names):
        with Session(test_database.engine) as other:
            torn_down = other.get(DeploymentORM, deployment_id)
            rs.teardown_database(other, torn_down, tenant_db=tenant_db, settings=settings)
        return real(names)

    monkeypatch.setattr(tenant_db, "database_statuses", statuses)
    result = db_worker.quota_tick(session, tenant_db=tenant_db, settings=settings)

    assert (result.changed, result.failed) == ({}, {})
    assert not _can_log_in(tenant_db, credentials)


def test_an_unchanged_database_is_still_measured(session, tenant_db, settings):
    """The dashboard and the client show when that was."""
    deployment = _deployment(session)
    rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    _tick_at(session, tenant_db, settings, deployment, 10)

    def stored() -> DeploymentStorageORM:
        session.expire_all()
        return session.get(DeploymentStorageORM, (deployment.id, StorageKind.DATABASE))

    before = stored().used_bytes
    long_ago = datetime(2026, 1, 1)
    stored().measured_at = long_ago
    session.commit()
    _tick_at(session, tenant_db, settings, deployment, 10)

    assert stored().used_bytes == before
    assert stored().measured_at > long_ago


def test_a_database_that_is_gone_is_reported_and_skipped(session, tenant_db, settings):
    healthy, broken = _deployment(session), _deployment(session)
    for deployment in (healthy, broken):
        credentials = rs.ensure_database(
            session, deployment, tenant_db=tenant_db, settings=settings
        )
    with tenant_db.session(autocommit=True) as conn, conn.as_role(credentials.user):
        conn.execute("DROP DATABASE {name}", identifiers={"name": credentials.database})

    result = db_worker.quota_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.swept == 1
    assert list(result.failed) == [str(broken.id)]


# ── Threshold notices ──────────────────────────────────────────────────────


@pytest.fixture
def sent(test_database):
    """The quota notices queued so far, read on a session of their own."""

    def read() -> list[NotificationORM]:
        with Session(test_database.engine) as other:
            return list(
                other.exec(
                    select(NotificationORM)
                    .where(NotificationORM.kind.startswith("storage."))
                    .order_by(NotificationORM.created_at)
                ).all()
            )

    return read


def test_each_level_is_emailed_once(session, tenant_db, settings, sent):
    deployment = _deployment(session)
    rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    subjects = []
    for percent in (85, 95, 82, 101, 160, 10, 85):
        _tick_at(session, tenant_db, settings, deployment, percent)
        subjects.append(len(sent()))

    assert subjects == [1, 1, 1, 2, 2, 2, 3]
    assert [n.kind for n in sent()] == [
        "storage.limit_warning", "storage.limit_reached", "storage.limit_warning",
    ]
    assert sent()[0].subject.endswith(": database is 85% full")
    assert sent()[0].recipient_user_id == deployment.user_id
    assert [n.state for n in sent()] == ["pending"] * 3


def test_a_reconcile_evaluation_sends_nothing(session, tenant_db, settings, sent):
    deployment = _deployment(session)
    rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    size = int(rs.resolve_quota_bytes(deployment) * 0.95)
    with _sizes(tenant_db, lambda _name: size):
        rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)

    assert sent() == []


# ── Purge ─────────────────────────────────────────────────────────────────


def _due_for_purge(session, deployment, tenant_db, settings, *, days_ago: float = 1):
    """Tear down, then move the deadline into the past."""
    rs.teardown_database(session, deployment, tenant_db=tenant_db, settings=settings)
    record = rs.get_record(session, deployment)
    record.purge_after = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days_ago)
    session.add(record)
    session.commit()
    return record


def test_a_due_deployment_is_destroyed(session, tenant_db, settings):
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    _due_for_purge(session, deployment, tenant_db, settings)

    result = db_worker.purge_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.swept == 1
    assert not tenant_db.database_exists(credentials.database)
    assert not tenant_db.role_exists(credentials.user)
    # The row goes with the objects: its absence is what "not provisioned"
    # means, and leaving it would make the orphan sweep lie.
    assert rs.get_record(session, deployment) is None


def test_a_deployment_inside_its_grace_period_is_left_alone(session, tenant_db, settings):
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    rs.teardown_database(session, deployment, tenant_db=tenant_db, settings=settings)

    result = db_worker.purge_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.swept == 0
    assert tenant_db.database_exists(credentials.database)
    assert rs.get_record(session, deployment) is not None


def test_a_live_deployment_is_never_purged(session, tenant_db, settings):
    """No `purge_after` at all: the deployment was never deleted."""
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)

    assert db_worker.purge_tick(session, tenant_db=tenant_db, settings=settings).swept == 0
    assert tenant_db.database_exists(credentials.database)


def test_purging_a_row_that_is_not_due_is_refused(session, tenant_db, settings):
    """The guard lives with the destruction, not only in the query that finds
    it: a caller with a bad clock must not be able to skip the window."""
    deployment = _deployment(session)
    rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    rs.teardown_database(session, deployment, tenant_db=tenant_db, settings=settings)
    record = rs.get_record(session, deployment)

    with pytest.raises(IntegrityException):
        rs.purge_database(session, record, tenant_db=tenant_db, settings=settings)

    record.purge_after = None
    session.add(record)
    session.commit()
    with pytest.raises(IntegrityException):
        rs.purge_database(session, record, tenant_db=tenant_db, settings=settings)


def test_a_run_is_capped(session, tenant_db, settings, monkeypatch):
    """A clock that jumped must not cascade into destroying the whole fleet."""
    for _ in range(3):
        deployment = _deployment(session)
        rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
        _due_for_purge(session, deployment, tenant_db, settings)

    capped = CaelusSettings(
        **{**settings.model_dump(), "db_worker_max_purges_per_run": 2}, _env_file=None
    )
    assert db_worker.purge_tick(session, tenant_db=tenant_db, settings=capped).swept == 2
    # The rest are still there for the next run, not lost.
    assert db_worker.purge_tick(session, tenant_db=tenant_db, settings=capped).swept == 1


def test_a_purge_succeeds_while_sessions_are_connected(session, tenant_db, settings):
    """`DROP DATABASE` fails outright while anyone is connected, which is why
    it is WITH (FORCE) and why it lives in a re-runnable tick."""
    deployment = _deployment(session)
    credentials = rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    conn = _connect_as_tenant(credentials)
    try:
        conn.execute("SELECT 1")
        _due_for_purge(session, deployment, tenant_db, settings)
        assert db_worker.purge_tick(session, tenant_db=tenant_db, settings=settings).swept == 1
    finally:
        conn.close()
    assert not tenant_db.database_exists(credentials.database)


# ── Orphans ───────────────────────────────────────────────────────────────


def test_a_role_without_a_database_is_reported(session, tenant_db, settings):
    """The partial-provisioning case: the role is created before the database
    and both before the row, so a worker killed in between leaves either."""
    tenant_db.execute("CREATE ROLE dpl_orphanrole NOLOGIN")

    result = db_worker.orphan_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.orphans["roles"] == ["dpl_orphanrole"]
    assert result.orphans["databases"] == []
    assert result.swept == 1


def test_a_provisioned_deployment_is_not_an_orphan(session, tenant_db, settings):
    deployment = _deployment(session)
    rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)

    result = db_worker.orphan_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.orphans == {"databases": [], "roles": []}


def test_the_orphan_sweep_destroys_nothing(session, tenant_db, settings):
    tenant_db.execute("CREATE ROLE dpl_orphanrole NOLOGIN")
    db_worker.orphan_tick(session, tenant_db=tenant_db, settings=settings)
    assert tenant_db.role_exists("dpl_orphanrole")


def test_a_deployment_awaiting_purge_is_not_an_orphan(session, tenant_db, settings):
    """Its row still accounts for it, which is the whole reason the row
    outlives the deployment."""
    deployment = _deployment(session)
    rs.ensure_database(session, deployment, tenant_db=tenant_db, settings=settings)
    rs.teardown_database(session, deployment, tenant_db=tenant_db, settings=settings)

    result = db_worker.orphan_tick(session, tenant_db=tenant_db, settings=settings)

    assert result.orphans == {"databases": [], "roles": []}


# ── Startup ───────────────────────────────────────────────────────────────


def test_every_tick_runs_on_the_first_pass(monkeypatch, settings):
    """A restart is also a full sweep: nothing waits a day to run once."""
    ran: list[str] = []

    def record(name):
        def tick(session, **kwargs):
            ran.append(name)
            return db_worker.TickResult(name=name)

        return tick

    monkeypatch.setattr(db_worker, "quota_tick", record("quota"))
    monkeypatch.setattr(db_worker, "purge_tick", record("purge"))
    monkeypatch.setattr(db_worker, "orphan_tick", record("orphan"))
    monkeypatch.setattr(db_worker, "storage_tick", record("storage"))

    db_worker.run_db_worker(settings=settings, tenant_db=object(), max_passes=1)

    assert ran == ["quota", "storage", "purge", "orphan"]


def test_the_worker_starts_without_a_keyring(cli_runner, monkeypatch, settings):
    """Unlike the API and `caelus worker`: it decrypts nothing, so a keyring
    problem must not stop quota enforcement."""
    runner, cli_app = cli_runner
    monkeypatch.setattr(
        "app.services.var_crypto.get_settings",
        lambda: CaelusSettings(var_encryption_keys=[], _env_file=None),
    )
    passes: list[int] = []

    def run(*, settings=None, tenant_db=None, emit=None, max_passes=None):
        passes.append(1)

    monkeypatch.setattr("app.db_worker.run_db_worker", run)
    result = runner.invoke(cli_app, ["db-worker"])

    assert result.exit_code == 0, getattr(result, "stderr", result.output)
    assert passes == [1]
