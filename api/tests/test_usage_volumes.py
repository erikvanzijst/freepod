"""The volume storage source: which volumes are recorded, for which windows, and as whom."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event
from sqlmodel import select

from app.config import CaelusSettings, get_settings
from app.models import UsageMetricORM, UsageSampleORM, UsageSubjectORM
from app.models.core import DeploymentPowerORM
from app.services.usage import sampler
from app.services.usage.containers import OpenCostSource
from app.services.usage.prometheus import PrometheusClient
from app.services.usage.sampler import last_recorded_window, record_source_window, sample_once
from app.services.usage.volumes import VolumeSizeSource
from tests.conftest import make_accepted_user, make_bare_deployment
from tests.test_usage_sampler import _client as opencost_client
from tests.test_usage_sampler import tenants  # noqa: F401
from tests.usage_fixtures import seeded_catalog  # noqa: F401

HOUR = 3600
GIB = 2**30
NAMESPACE = "caelus-dev"
NOW = datetime(2026, 12, 20, 14, 30)
WINDOW = datetime(2026, 12, 20, 13)
POSITION = VolumeSizeSource.position_metrics


@pytest.fixture
def settings() -> CaelusSettings:
    return CaelusSettings(
        **{
            **get_settings().model_dump(),
            "usage_window_seconds": HOUR,
            "usage_settle_seconds": 300,
            "usage_first_run_lookback_seconds": 6 * HOUR,
            "usage_max_windows_per_pass": 24,
        }
    )


class FakePrometheus:
    """Answers the source's two queries per window from scripted state.

    `covered` says which window ends the exporter listed its pool over, in which
    namespace; `sizes` maps a window end to each volume's `(pv, claim namespace)` and
    average size in bytes.
    """

    def __init__(self, *, covered=lambda end, namespace: True, sizes=None):
        self.covered = covered
        self.sizes = sizes or (lambda end, namespace: {})
        self.queries: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        query = request.url.params["query"]
        end = datetime.strptime(request.url.params["time"], "%Y-%m-%dT%H:%M:%SZ")
        self.queries.append(query)
        namespace = query.split('namespace="', 1)[1].split('"', 1)[0]
        if query.startswith("count("):
            result = [{"metric": {}, "value": [0, "1"]}] if self.covered(end, namespace) else []
        else:
            result = [
                {"metric": {"pv": pv, "claim_namespace": ns}, "value": [0, str(size)]}
                for (pv, ns), size in self.sizes(end, namespace).items()
            ]
        return httpx.Response(200, json={"data": {"result": result}})

    def source(self, namespace: str = NAMESPACE) -> VolumeSizeSource:
        client = PrometheusClient(
            "http://prometheus", client=httpx.Client(transport=httpx.MockTransport(self.handler))
        )
        return VolumeSizeSource(client, namespace=namespace)


def _deployment(session):
    user = make_accepted_user(session, f"{uuid4().hex[:8]}@example.com")
    return make_bare_deployment(session, user.id)


def _volume(deployment) -> tuple[str, str]:
    """A fresh PersistentVolume in the deployment's namespace."""
    return f"pvc-{uuid4()}", deployment.namespace


def _samples(session) -> dict[tuple[str, datetime], Decimal]:
    rows = session.exec(
        select(UsageSubjectORM.ref, UsageSampleORM.window_start, UsageSampleORM.value)
        .join(UsageSubjectORM, UsageSubjectORM.id == UsageSampleORM.subject_id)
        .join(UsageMetricORM, UsageMetricORM.id == UsageSampleORM.metric_id)
        .where(UsageMetricORM.name == "volume_byte_hours")
    ).all()
    return {(ref, start): value for ref, start, value in rows}


def _run(session, settings, fake: FakePrometheus, *, now: datetime = NOW):
    return sample_once(session, None, now=now, settings=settings, sources=[fake.source()])


# values


def test_a_volume_of_constant_size_records_its_size_times_the_window(
    db_session, seeded_catalog, settings
):
    volume = _volume(_deployment(db_session))
    _run(db_session, settings, FakePrometheus(sizes=lambda end, ns: {volume: 2 * GIB}))

    recorded = _samples(db_session)
    assert recorded[(volume[0], WINDOW)] == Decimal(2 * GIB)
    # Six windows from the lookback, 08:00 through 13:00.
    assert len(recorded) == 6


def test_an_empty_volume_is_not_recorded(db_session, seeded_catalog, settings):
    volume = _volume(_deployment(db_session))
    _run(db_session, settings, FakePrometheus(sizes=lambda end, ns: {volume: 0}))

    assert _samples(db_session) == {}
    assert not db_session.exec(select(UsageSubjectORM)).all()
    # Measured as empty, which is progress.
    assert last_recorded_window(db_session, POSITION) is None


def test_a_volume_shrunk_mid_window_is_recorded_at_its_average(
    db_session, seeded_catalog, settings
):
    """Files deleted half-way through 14:00: Prometheus averages the window, and the
    windows after it record the smaller size."""
    volume = _volume(_deployment(db_session))

    def sizes(end, ns):
        if end <= datetime(2026, 12, 20, 14):
            return {volume: 2 * GIB}
        return {volume: 3 * GIB // 2} if end == datetime(2026, 12, 20, 15) else {volume: GIB}

    _run(db_session, settings, FakePrometheus(sizes=sizes), now=datetime(2026, 12, 20, 16, 30))

    recorded = _samples(db_session)
    assert recorded[(volume[0], WINDOW)] == Decimal(2 * GIB)
    assert recorded[(volume[0], datetime(2026, 12, 20, 14))] == Decimal(3 * GIB // 2)
    assert recorded[(volume[0], datetime(2026, 12, 20, 15))] == Decimal(GIB)


def test_the_value_query_averages_a_volume_split_by_an_exporter_restart(
    db_session, seeded_catalog, settings
):
    """A restart mid-window publishes the same volume from a new `instance`; the average
    must be over all of its samples, as one series per volume."""
    fake = FakePrometheus()
    _run(db_session, settings, fake)
    values = [q for q in fake.queries if not q.startswith("count(")]
    assert values
    for query in values:
        assert "sum by (pv, claim_namespace) (sum_over_time(caelus_volume_bytes{" in query
        assert "/ sum by (pv, claim_namespace) (count_over_time(caelus_volume_bytes{" in query


# stopped deployments


def test_a_stopped_deployments_volumes_keep_accruing(db_session, seeded_catalog, settings):
    """Stopped since before the lookback: every window is still recorded, at its size."""
    deployment = _deployment(db_session)
    db_session.add(
        DeploymentPowerORM(
            deployment_id=deployment.id,
            state="stopped",
            reason="manual",
            created_at=datetime(2026, 12, 13),
            started_at=datetime(2026, 12, 13),
            ended_at=datetime(2026, 12, 13, 0, 1),
        )
    )
    db_session.commit()
    volume = _volume(deployment)

    _run(db_session, settings, FakePrometheus(sizes=lambda end, ns: {volume: GIB}))

    recorded = _samples(db_session)
    assert len(recorded) == 6
    assert set(recorded.values()) == {Decimal(GIB)}


# usable windows


def test_a_window_without_the_exporter_records_nothing_and_moves_nothing(
    db_session, seeded_catalog, settings
):
    volume = _volume(_deployment(db_session))
    fake = FakePrometheus(covered=lambda end, ns: False, sizes=lambda end, ns: {volume: GIB})

    run = _run(db_session, settings, fake)

    assert run.windows_recorded == 0 and run.windows_skipped == 1
    assert not db_session.exec(select(UsageSampleORM)).all()
    assert last_recorded_window(db_session, POSITION) is None


def test_the_window_is_recorded_once_measurements_cover_it(db_session, seeded_catalog, settings):
    volume = _volume(_deployment(db_session))
    _run(db_session, settings, FakePrometheus(covered=lambda end, ns: False))

    _run(db_session, settings, FakePrometheus(sizes=lambda end, ns: {volume: GIB}))

    assert _samples(db_session)[(volume[0], WINDOW)] == Decimal(GIB)


def test_an_environment_without_tenant_volumes_still_has_usable_windows(
    db_session, seeded_catalog, settings
):
    run = _run(db_session, settings, FakePrometheus())

    assert run.windows_recorded == 6 and run.windows_skipped == 0
    assert not db_session.exec(select(UsageSampleORM)).all()


def test_another_environments_exporter_does_not_make_a_window_usable(
    db_session, seeded_catalog, settings
):
    volume = _volume(_deployment(db_session))
    fake = FakePrometheus(
        covered=lambda end, ns: ns == "caelus",
        sizes=lambda end, ns: {volume: GIB} if ns == "caelus" else {},
    )

    run = _run(db_session, settings, fake)

    assert run.windows_skipped == 1
    assert _samples(db_session) == {}
    assert fake.queries and all(f'namespace="{NAMESPACE}"' in q for q in fake.queries)


def test_the_source_refuses_to_run_unscoped():
    with pytest.raises(ValueError):
        VolumeSizeSource(PrometheusClient("http://prometheus"), namespace="")


# attribution


def test_a_volume_is_a_pv_subject_attributed_through_its_claims_namespace(
    db_session, seeded_catalog, settings
):
    deployment = _deployment(db_session)
    pv, claim_namespace = _volume(deployment)
    _run(db_session, settings, FakePrometheus(sizes=lambda end, ns: {(pv, claim_namespace): GIB}))

    subject = db_session.exec(select(UsageSubjectORM).where(UsageSubjectORM.ref == pv)).one()
    assert (subject.kind, subject.namespace, subject.deployment_id) == (
        "pv",
        deployment.namespace,
        deployment.id,
    )


def test_a_deployments_volumes_are_separate_subjects(db_session, seeded_catalog, settings):
    """A catalog app's own database volume is recorded beside its data volume."""
    deployment = _deployment(db_session)
    data, database = _volume(deployment), _volume(deployment)
    _run(
        db_session,
        settings,
        FakePrometheus(sizes=lambda end, ns: {data: 3 * GIB, database: GIB}),
    )

    recorded = _samples(db_session)
    assert recorded[(data[0], WINDOW)] == Decimal(3 * GIB)
    assert recorded[(database[0], WINDOW)] == Decimal(GIB)


@pytest.mark.parametrize(
    "namespace",
    ["caelus-garage-dev", "caelus-dev", "monitoring", "tenant-db-dev", "registry", ""],
)
def test_platform_volumes_are_dropped_and_the_others_recorded(
    db_session, seeded_catalog, settings, namespace
):
    known = _volume(_deployment(db_session))
    platform = (f"pvc-{uuid4()}", namespace)
    _run(db_session, settings, FakePrometheus(sizes=lambda end, ns: {known: GIB, platform: GIB}))

    assert {ref for ref, _ in _samples(db_session)} == {known[0]}
    assert last_recorded_window(db_session, POSITION) == WINDOW


@pytest.mark.parametrize(
    "deleted_at, recorded",
    [
        (datetime(2026, 12, 20, 13, 20), False),  # mid-window
        (datetime(2026, 12, 20, 14), True),  # exactly as the window ends
        (datetime(2026, 12, 20, 14, 10), True),  # after the window
    ],
)
def test_a_window_ending_after_deletion_is_not_recorded(
    db_session, seeded_catalog, deleted_at, recorded
):
    deployment = _deployment(db_session)
    deployment.deleted_at = deleted_at
    db_session.add(deployment)
    db_session.commit()
    volume = _volume(deployment)
    source = FakePrometheus(sizes=lambda end, ns: {volume: GIB}).source()

    observed = source.read(db_session, WINDOW, window_seconds=HOUR)
    assert bool(list(observed)) is recorded


def test_catch_up_records_the_windows_before_deletion(db_session, seeded_catalog, settings):
    """Recording stopped at 10:00, the deployment was deleted at 14:20, and recording
    resumed at 16:00: 10:00-14:00 are recorded, 14:00-15:00 is not."""
    deployment = _deployment(db_session)
    deployment.deleted_at = datetime(2026, 12, 20, 14, 20)
    db_session.add(deployment)
    db_session.commit()
    volume = _volume(deployment)
    fake = FakePrometheus(sizes=lambda end, ns: {volume: GIB})
    _run(db_session, settings, fake, now=datetime(2026, 12, 20, 10, 30))

    _run(db_session, settings, fake, now=datetime(2026, 12, 20, 16, 30))

    windows = {start for _, start in _samples(db_session)}
    assert {datetime(2026, 12, 20, h) for h in (10, 11, 12, 13)} <= windows
    assert not {datetime(2026, 12, 20, 14), datetime(2026, 12, 20, 15)} & windows


# registration and independence


def test_the_volume_source_is_registered_only_when_its_namespace_is_set(settings):
    client = opencost_client()
    unset = settings.model_copy(update={"usage_volume_namespace": ""})
    configured = settings.model_copy(update={"usage_volume_namespace": NAMESPACE})

    assert "volumes" not in [s.name for s in sampler.default_sources(client, unset)]
    sources = sampler.default_sources(client, configured)
    (volumes,) = [s for s in sources if s.name == "volumes"]
    assert volumes.namespace == NAMESPACE


def test_a_stalled_volume_source_does_not_hold_back_the_others(
    db_session, seeded_catalog, tenants, settings  # noqa: F811
):
    volumes = FakePrometheus(covered=lambda end, ns: False).source()
    containers = OpenCostSource(opencost_client(), environment="dev")

    run = sample_once(db_session, None, now=NOW, settings=settings, sources=[volumes, containers])

    assert run.windows_skipped == 1
    assert last_recorded_window(db_session, POSITION) is None
    assert last_recorded_window(db_session) == WINDOW


# cost per window


def test_confirmation_is_one_statement_per_chunk_of_volumes(db_session, seeded_catalog):
    """2,500 volumes, most in namespaces no deployment holds: three joins, then the
    ledger's own subject upsert and sample insert for the one chunk that resolves."""
    known = [_volume(_deployment(db_session)) for _ in range(3)]
    sizes = {(f"pvc-{uuid4()}", f"ns-{uuid4().hex[:8]}"): GIB for _ in range(2500 - len(known))}
    sizes |= {v: GIB for v in known}
    source = FakePrometheus(sizes=lambda end, ns: sizes).source()

    statements: list[str] = []

    def count(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        written = record_source_window(
            db_session, source, WINDOW, window_seconds=HOUR, observed_at=NOW
        )
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert written == len(known)
    joins = [s for s in statements if "unnest(CAST(%(pvs)s" in s]
    assert len(joins) == 3
    others = [s for s in statements if s not in joins]
    # The catalog read, then one upsert of subjects and one insert of samples.
    assert len(others) == 3, others
