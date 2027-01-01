"""What counts as full, measuring it, and the emails about it (storage-fullness)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import event
from sqlmodel import Session, select

from app import db_worker
from app.config import CaelusSettings
from app.models import DeploymentORM, DeploymentStorageORM, NotificationORM, StorageKind, UserORM
from app.services import storage
from app.services.usage.prometheus import PrometheusException
from tests.conftest import make_bare_deployment

GIB = 1024**3
DISK, DATABASE, OBJECTS = StorageKind.DISK, StorageKind.DATABASE, StorageKind.OBJECTS
SETTINGS = CaelusSettings(
    prometheus_base_url="http://prometheus.test",
    usage_bucket_namespace="garage-test",
    base_url="https://freepod.test",
    _env_file=None,
)


@pytest.fixture(autouse=True)
def _dashboard(monkeypatch):
    """Emails link to the dashboard only where it is served over HTTPS."""
    monkeypatch.setattr("app.services.notifications.get_settings", lambda: SETTINGS)


def make_app(
    session: Session,
    *,
    claim: str | None = "library",
    database: bool = False,
    objects: bool = False,
    name: str = "Immich",
    **fields,
) -> DeploymentORM:
    """A deployment with the kinds of storage asked for. Commits."""
    user = UserORM(email=f"{uuid4().hex[:8]}@example.com")
    session.add(user)
    session.commit()
    deployment = make_bare_deployment(session, user.id)
    template = deployment.desired_template
    template.system_values_json = {
        "relationalStorage": {"enabled": database},
        "objectStorage": {"enabled": objects},
    }
    template.product.disk_claim = claim
    session.add_all([template, template.product])
    values = {
        "display_name": name,
        "hostname": f"{deployment.name}.example.test",
        "disk_limit_bytes": 10 * GIB if claim else None,
    }
    for key, value in (values | fields).items():
        setattr(deployment, key, value)
    session.add(deployment)
    session.commit()
    session.refresh(deployment)
    return deployment


def row(session: Session, deployment_id, kind: StorageKind = DISK) -> DeploymentStorageORM | None:
    session.expire_all()
    return session.get(DeploymentStorageORM, (deployment_id, kind))


def emails(session: Session) -> list[NotificationORM]:
    return list(session.exec(select(NotificationORM).order_by(NotificationORM.created_at)))


# ── The rules ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "used, limit, usable, percent",
    [
        (9.73, 10, 9.73, 100),
        (0.93, 1, 0.93, 100),
        (8.1, 50, 9.73, 18),
        (7.94, 10, None, 79),
        (9.96, 10, None, 100),
    ],
)
def test_percent_full(used, limit, usable, percent):
    usable = None if usable is None else int(usable * GIB)
    assert storage.percent_full(int(used * GIB), limit * GIB, usable) == percent


def test_each_level_is_news_once_per_climb():
    notified, sent = None, []
    for percent in (50, 79, 80, 99, 81, 78, 70, 81, 100, 150, 85, 100, 69, 80, 20, 100, 90):
        due, notified = storage.notice(percent, notified)
        sent.append(due)
    assert sent == [
        None, None, 80, None, None, None, None, None, 100, None, None, None, None, 80, None, 100, None,
    ]


@pytest.mark.parametrize("kind, default, highest", [(DISK, 10, 250), (DATABASE, 1, 10), (OBJECTS, 10, 100)])
def test_what_an_account_may_choose(kind, default, highest):
    without, paying = UserORM(email="a@b.c"), UserORM(email="a@b.c", mollie_customer_id="cst_1")
    for user in (without, paying):
        assert storage.allowed(user, kind, SETTINGS) == (default * GIB, highest * GIB)

    free = CaelusSettings(**{f"free_{kind.limit_field}": GIB // 2}, _env_file=None)
    assert storage.allowed(without, kind, free) == (GIB // 2, GIB // 2)
    assert storage.allowed(paying, kind, free) == (default * GIB, highest * GIB)


@pytest.mark.parametrize("prefix", ["default", "free"])
@pytest.mark.parametrize("kind", list(StorageKind))
def test_no_limit_may_be_above_the_maximum(prefix, kind):
    with pytest.raises(ValidationError, match=f"{prefix}_{kind.limit_field} is above"):
        CaelusSettings(**{f"{prefix}_{kind.limit_field}": 251 * GIB}, _env_file=None)


# ── Emails ────────────────────────────────────────────────────────────────


def _email(session, deployment, kind, used, usable=None, settings=SETTINGS) -> NotificationORM:
    before = {e.id for e in emails(session)}
    storage.record(session, deployment, kind, int(used * GIB), usable, settings=settings)
    session.commit()
    [new] = [e for e in emails(session) if e.id not in before]
    return new


def test_a_disk_that_fills_up(db_session):
    app = make_app(db_session)
    app_url = f"https://freepod.test/?search={app.hostname}"

    warning = _email(db_session, app, DISK, 8.1)
    assert (warning.kind, warning.recipient_user_id) == ("storage.limit_warning", app.user_id)
    assert warning.subject == "Immich: disk is 81% full"
    assert warning.heading == "Immich's disk is 81% full"
    assert warning.body == (
        f"Immich at <https://{app.hostname}> is using **8.1 GB** of its **10 GB** disk. "
        "When it's full, Immich keeps running but can't save anything new.\n\n"
        "Raising the limit gives Immich more room to grow and doesn't cost anything. "
        "We only charge for what you use."
    )
    assert (warning.action_label, warning.action_url) == ("Raise the limit", app_url)
    assert warning.reason == "You received this email because you own Immich on Freepod."

    full = _email(db_session, app, DISK, 9.73, int(9.73 * GIB))
    assert full.kind == "storage.limit_reached"
    assert (full.subject, full.heading) == ("Immich: disk is full", "Immich's disk is full")
    assert full.body == (
        f"Immich at <https://{app.hostname}> has filled its **10 GB** disk. It's still running, "
        "but it can't save anything new.\n\n"
        "Raising the limit gives Immich more room to grow and doesn't cost anything. "
        "We only charge for what you use. You can also delete files you no longer need."
    )


def test_a_database_and_objects_that_fill_up(db_session):
    app = make_app(db_session, claim=None, database=True, objects=True, name="Notes")
    warning = _email(db_session, app, DATABASE, 0.82)
    assert warning.subject == "Notes: database is 82% full"
    assert "is using **840 MB** of its **1 GB** database." in warning.body
    full = _email(db_session, app, DATABASE, 1)
    assert full.body.endswith(
        "You can also [delete data you no longer need]"
        "(https://freepod.test/docs/developers/storage/postgresql#storage-limit)."
    )
    warning = _email(db_session, app, OBJECTS, 8)
    assert warning.subject == "Notes: object storage is 80% full"
    assert "is using **8 GB** of its **10 GB** of object storage." in warning.body


def test_a_limit_that_cannot_be_raised(db_session):
    app = make_app(db_session, database=True, disk_limit_bytes=250 * GIB, database_limit_bytes=10 * GIB)
    warning = _email(db_session, app, DISK, 201)
    assert warning.body.endswith(
        "To make room, delete files you no longer need, or contact support for a higher limit."
    )
    assert warning.action_label == "Open your dashboard"
    full = _email(db_session, app, DATABASE, 10)
    assert "To make room, [delete data you no longer need](https://" in full.body


def test_a_name_is_text_and_stands_in_for_a_missing_hostname(db_session):
    app = make_app(db_session, name="A [b](c) & d", hostname=None)
    warning = _email(db_session, app, DISK, 8.1)
    assert warning.subject == "A [b](c) & d: disk is 81% full"
    assert warning.body.startswith(r"A \[b\]\(c\) \& d is using **8.1 GB**")
    assert warning.action_url == "https://freepod.test/?search=A%20%5Bb%5D%28c%29%20%26%20d"


def test_recording_without_notifying_leaves_the_email_to_the_next_measurement(db_session):
    app = make_app(db_session)
    assert storage.record(db_session, app, DISK, 9 * GIB, notify=False, settings=SETTINGS) == 90
    db_session.commit()
    assert (emails(db_session), row(db_session, app.id).notified_percent) == ([], None)
    assert _email(db_session, app, DISK, 9).subject == "Immich: disk is 90% full"
    storage.record(db_session, app, DISK, 9 * GIB, settings=SETTINGS)
    db_session.commit()
    assert len(emails(db_session)) == 1


# ── The sweep ─────────────────────────────────────────────────────────────


class FakePrometheus:
    """Answers the sweep's two queries."""

    def __init__(self, disks=(), buckets=()):
        self.disks, self.buckets, self.queries = list(disks), list(buckets), []

    def query(self, promql, at):
        self.queries.append(promql)
        if "caelus_bucket_bytes" in promql:
            return [{"metric": {"bucket": b}, "value": [0, str(size)]} for b, size in self.buckets]
        return [
            {
                "metric": {
                    "__name__": f"kubelet_volume_stats_{what}_bytes",
                    "namespace": namespace,
                    "persistentvolumeclaim": claim,
                },
                "value": [0, str(size)],
            }
            for namespace, claim, used, available in self.disks
            for what, size in (("used", used), ("available", available))
        ]


def sweep(session, prometheus, settings=SETTINGS):
    return db_worker.storage_tick(session, settings=settings, prometheus=prometheus)


def test_disks_and_buckets_are_recorded(db_session):
    app = make_app(db_session, claim="data-{release}-0", objects=True)
    deployment_id, namespace, name = app.id, app.namespace, app.name
    prometheus = FakePrometheus(
        disks=[
            (namespace, f"data-{name}-0", 3 * GIB, 6 * GIB),
            (namespace, "postgres", 1, 1),
            ("elsewhere", f"data-{name}-0", 9, 9),
        ],
        buckets=[(f"dep-{deployment_id}", 5), (f"dep-{uuid4()}", 7)],
    )
    result = sweep(db_session, prometheus)
    assert (result.swept, result.failed) == (1, {})
    disk = row(db_session, deployment_id)
    assert (disk.used_bytes, disk.usable_bytes) == (3 * GIB, 9 * GIB)
    objects = row(db_session, deployment_id, OBJECTS)
    assert (objects.used_bytes, objects.usable_bytes) == (5, None)
    assert len(db_session.exec(select(DeploymentStorageORM)).all()) == 2
    assert 'namespace="garage-test"' in prometheus.queries[1]


def test_an_app_that_is_not_measured_keeps_its_last_size(db_session):
    app = make_app(db_session)
    deployment_id, namespace = app.id, app.namespace
    sweep(db_session, FakePrometheus([(namespace, "library", 3 * GIB, 6 * GIB)]))
    before = row(db_session, deployment_id).measured_at
    assert sweep(db_session, FakePrometheus()).swept == 0
    after = row(db_session, deployment_id)
    assert (after.used_bytes, after.measured_at) == (3 * GIB, before)


def test_only_a_changed_size_is_written(db_session):
    idle, busy = make_app(db_session, objects=True), make_app(db_session)
    idle_disk, bucket = (idle.namespace, "library", 3 * GIB, 6 * GIB), (f"dep-{idle.id}", 5)
    busy_id, busy_namespace = busy.id, busy.namespace

    def run(used):
        disks = [idle_disk, (busy_namespace, "library", used, 9 * GIB - used)]
        return count_statements(
            db_session,
            ("INSERT", "UPDATE"),
            lambda: sweep(db_session, FakePrometheus(disks, [bucket])),
        )

    assert run(GIB) == 3
    assert run(GIB) == 0
    assert run(GIB + 1) == 1
    assert row(db_session, busy_id).used_bytes == GIB + 1


def test_an_unchanged_size_is_still_emailed_about(db_session):
    """Such as one that a reconcile recorded, which doesn't email."""
    app = make_app(db_session)
    namespace = app.namespace
    storage.record(db_session, app, DISK, 8 * GIB, 10 * GIB, notify=False, settings=SETTINGS)
    db_session.commit()
    for _ in range(2):
        sweep(db_session, FakePrometheus([(namespace, "library", 8 * GIB, 2 * GIB)]))
        assert len(emails(db_session)) == 1


@pytest.mark.parametrize("fields", [{"status": "deleted"}, {"status": "error"}])
def test_a_deleted_app_is_skipped(db_session, fields):
    from app.models.core import _utcnow

    app = make_app(db_session, deleted_at=_utcnow(), **fields)
    deployment_id, namespace = app.id, app.namespace
    assert sweep(db_session, FakePrometheus([(namespace, "library", 9 * GIB, 0)])).swept == 0
    assert row(db_session, deployment_id) is None


def test_one_app_that_fails_does_not_stop_the_others(db_session, monkeypatch):
    apps = [make_app(db_session) for _ in range(3)]
    ids, disks = [a.id for a in apps], [(a.namespace, "library", GIB, 8 * GIB) for a in apps]
    real = storage.record

    def record(session, deployment, *args, **kwargs):
        if deployment.id == ids[1]:
            raise RuntimeError("no")
        return real(session, deployment, *args, **kwargs)

    monkeypatch.setattr(storage, "record", record)
    result = sweep(db_session, FakePrometheus(disks))
    assert (result.swept, list(result.failed)) == (2, [str(ids[1])])
    assert [row(db_session, i) is not None for i in ids] == [True, False, True]


def test_an_unreachable_prometheus_changes_nothing(db_session):
    app = make_app(db_session)
    deployment_id = app.id

    class Down:
        def query(self, promql, at):
            raise PrometheusException("down")

    assert db_worker.run_ticks([lambda: sweep(db_session, Down())]) == []
    assert row(db_session, deployment_id) is None


def test_what_is_not_configured_is_not_asked(db_session):
    make_app(db_session, objects=True)
    prometheus = FakePrometheus()
    sweep(db_session, prometheus, SETTINGS.model_copy(update={"usage_bucket_namespace": ""}))
    assert len(prometheus.queries) == 1
    sweep(db_session, prometheus, SETTINGS.model_copy(update={"prometheus_base_url": ""}))
    assert len(prometheus.queries) == 1


def count_statements(session, verbs: tuple[str, ...], run) -> int:
    seen = []

    def listen(conn, cursor, statement, *args):
        if statement.lstrip().upper().startswith(verbs):
            seen.append(statement)

    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", listen)
    try:
        run()
    finally:
        event.remove(engine, "before_cursor_execute", listen)
    return len(seen)


def count_selects(session, run) -> int:
    return count_statements(session, ("SELECT",), run)


def test_the_sweep_reads_the_same_for_one_app_and_for_many(db_session):
    def disks():
        return [(d.namespace, "library", 9 * GIB, 0) for d in db_session.exec(select(DeploymentORM))]

    make_app(db_session)
    prometheus = FakePrometheus(disks())
    db_session.expunge_all()
    one = count_selects(db_session, lambda: sweep(db_session, prometheus))
    for _ in range(4):
        make_app(db_session)
    prometheus = FakePrometheus(disks())
    db_session.expunge_all()
    assert count_selects(db_session, lambda: sweep(db_session, prometheus)) == one
    assert len(emails(db_session)) == 5
    assert len(prometheus.queries) == 2
