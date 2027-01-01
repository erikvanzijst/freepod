"""The housekeeping worker: periodic sweeps over the tenant cluster, and the sizes
of disks and buckets.

One process, several ticks, each on its own cadence.

**Ticks share a process but not a `try`.** Purge performs the only irreversible
operation in this subsystem and a bug there must not stop quota enforcement, or
the reverse, so a tick that raises is logged and its neighbors still run.

No keyring verification at startup, unlike the API and `caelus worker`: every
tick connects as the platform admin and none of them decrypts a tenant password
(design D10).
"""

from __future__ import annotations

import logging
import os
import signal
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable

from sqlmodel import Session, select

from app.config import CaelusSettings, get_settings
from app.db import session_scope
from app.models import DeploymentDatabaseORM, DeploymentORM, DeploymentStorageORM, StorageKind
from app.services import app_access, object_storage, relational_storage
from app.services import storage as storage_service
from app.services.postgres_admin import PostgresAdminClient
from app.services.reconcile_constants import DEPLOYMENT_STATUS_DELETED
from app.services.usage.buckets import SIZE_SERIES
from app.services.usage.prometheus import PrometheusClient

logger = logging.getLogger(__name__)


@dataclass
class TickResult:
    """What one sweep did, for the operator watching the log."""

    name: str
    swept: int = 0
    changed: dict[str, str] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    orphans: dict[str, list[str]] = field(default_factory=dict)


def quota_tick(
    session: Session,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> TickResult:
    """Measure every provisioned database and apply the state it lands in.

    Everything is read at once, so that a database where nothing changed costs no
    query of its own. One deployment's failure is recorded and skipped rather than
    abandoning the rest of the fleet.
    """
    settings = settings or get_settings()
    tenant_db = tenant_db or PostgresAdminClient.from_settings(settings)
    result = TickResult(name="quota")

    # Rows awaiting purge are deleted deployments; evaluating one would
    # re-assert the LOGIN its teardown removed.
    rows = session.exec(
        select(DeploymentDatabaseORM, DeploymentORM, DeploymentStorageORM)
        .join(DeploymentORM, DeploymentORM.id == DeploymentDatabaseORM.deployment_id)
        .outerjoin(
            DeploymentStorageORM,
            (DeploymentStorageORM.deployment_id == DeploymentORM.id)
            & (DeploymentStorageORM.kind == StorageKind.DATABASE.value),
        )
        .where(DeploymentDatabaseORM.purge_after.is_(None))
    ).all()
    # Detached, or each commit below would make the next one load again.
    session.expunge_all()
    statuses = tenant_db.database_statuses([record.db_name for record, _, _ in rows])

    measured = []
    for record, deployment, stored in rows:
        previous = record.quota_state
        try:
            state = relational_storage.evaluate_quota_state(
                session,
                deployment,
                tenant_db=tenant_db,
                settings=settings,
                record=record,
                status=statuses.get(record.db_name),
                stored=stored,
            )
        except Exception as exc:
            logger.exception("Quota evaluation failed deployment_id=%s", deployment.id)
            result.failed[str(deployment.id)] = str(exc)
            session.rollback()
            continue
        result.swept += 1
        measured.append(deployment.id)
        if state != previous:
            result.changed[str(deployment.id)] = f"{previous} -> {state}"
    # People are shown when their database was last measured.
    storage_service.touch(session, StorageKind.DATABASE, measured)
    session.commit()

    # Every sweep, including the ones that change nothing: on a small fleet
    # that is the only evidence the process is alive and reaching the cluster.
    logger.info(
        "Quota sweep complete: swept=%s changed=%s failed=%s",
        result.swept,
        len(result.changed),
        len(result.failed),
    )
    return result


DISK_SERIES = ("kubelet_volume_stats_used_bytes", "kubelet_volume_stats_available_bytes")


def _disk_sizes(prometheus: PrometheusClient, at: datetime) -> dict[tuple[str, str], tuple[int, int]]:
    """Used and usable bytes of every mounted volume, by namespace and claim."""
    found: dict[str, dict[tuple[str, str], int]] = {name: {} for name in DISK_SERIES}
    # `max by`, because some volumes are scraped twice.
    for series in prometheus.query(
        "max by (__name__, namespace, persistentvolumeclaim) "
        f'({{__name__=~"{"|".join(DISK_SERIES)}"}})',
        at,
    ):
        metric = series["metric"]
        claim = (metric.get("namespace", ""), metric.get("persistentvolumeclaim", ""))
        found[metric["__name__"]][claim] = int(float(series["value"][1]))
    used, available = (found[name] for name in DISK_SERIES)
    return {claim: (used[claim], used[claim] + available[claim]) for claim in used.keys() & available.keys()}


def _bucket_sizes(prometheus: PrometheusClient, namespace: str, at: datetime) -> dict[str, int]:
    result = prometheus.query(f'max by (bucket) ({SIZE_SERIES}{{namespace="{namespace}"}})', at)
    return {s["metric"].get("bucket", ""): int(float(s["value"][1])) for s in result}


def storage_tick(
    session: Session,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
    prometheus: PrometheusClient | None = None,
) -> TickResult:
    """Record the sizes of every app's disk and bucket that changed. What Prometheus
    doesn't report, such as a stopped app's disk, keeps its last size."""
    settings = settings or get_settings()
    result = TickResult(name="storage")
    if not settings.prometheus_base_url:
        return result
    prometheus = prometheus or PrometheusClient(settings.prometheus_base_url)
    now = datetime.now(UTC)
    disks = _disk_sizes(prometheus, now)
    bucket_namespace = settings.usage_bucket_namespace
    buckets = _bucket_sizes(prometheus, bucket_namespace, now) if bucket_namespace else {}

    deployments = session.exec(
        select(DeploymentORM).where(
            DeploymentORM.status != DEPLOYMENT_STATUS_DELETED, DeploymentORM.deleted_at.is_(None)
        )
    ).all()
    recorded = {
        (row.deployment_id, row.kind): row for row in session.exec(select(DeploymentStorageORM))
    }
    # Detached, or each commit below would make the next app load again.
    session.expunge_all()

    saved = 0
    for deployment in deployments:
        try:
            sizes: dict[StorageKind, tuple[int, int | None]] = {}
            for kind in storage_service.kinds(deployment):
                if kind is StorageKind.DISK:
                    claim = (deployment.namespace, storage_service.disk_claim(deployment))
                    if claim in disks:
                        sizes[kind] = disks[claim]
                elif kind is StorageKind.OBJECTS:
                    bucket = object_storage.bucket_name(deployment)
                    if bucket in buckets:
                        sizes[kind] = (buckets[bucket], None)
            # Most apps are idle, so most sizes are the same as a minute ago.
            news = {
                kind: size
                for kind, size in sizes.items()
                if not storage_service.is_recorded(
                    deployment, kind, *size, recorded.get((deployment.id, kind)), settings
                )
            }
            for kind, (used, usable) in news.items():
                storage_service.record(session, deployment, kind, used, usable, settings=settings)
            if news:
                session.commit()
                saved += len(news)
        except Exception as exc:
            logger.exception("Recording storage failed deployment_id=%s", deployment.id)
            result.failed[str(deployment.id)] = str(exc)
            session.rollback()
            continue
        result.swept += bool(sizes)

    logger.info(
        "Storage sweep complete: swept=%s saved=%s failed=%s", result.swept, saved, len(result.failed)
    )
    return result


def purge_tick(
    session: Session,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> TickResult:
    """Destroy the databases of deployments whose grace period has elapsed.

    The only irreversible work this process does. It is capped per run, refuses
    anything not yet due, and logs every drop with its deployment id.
    """
    settings = settings or get_settings()
    tenant_db = tenant_db or PostgresAdminClient.from_settings(settings)
    result = TickResult(name="purge")
    now = datetime.now(UTC).replace(tzinfo=None)

    due = session.exec(
        select(DeploymentDatabaseORM)
        .where(
            DeploymentDatabaseORM.purge_after.is_not(None),
            DeploymentDatabaseORM.purge_after <= now,
        )
        .order_by(DeploymentDatabaseORM.purge_after)
        .limit(settings.db_worker_max_purges_per_run)
    ).all()

    for record in due:
        deployment_id = str(record.deployment_id)
        try:
            relational_storage.purge_database(
                session, record, tenant_db=tenant_db, settings=settings
            )
        except Exception as exc:
            logger.exception("Purge failed deployment_id=%s", deployment_id)
            result.failed[deployment_id] = str(exc)
            session.rollback()
            continue
        result.swept += 1
        result.changed[deployment_id] = "purged"

    logger.info(
        "Purge sweep complete: purged=%s failed=%s due=%s",
        result.swept,
        len(result.failed),
        len(due),
    )
    return result


def orphan_tick(
    session: Session,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> TickResult:
    """Report cluster objects no row accounts for. Destroys nothing."""
    settings = settings or get_settings()
    tenant_db = tenant_db or PostgresAdminClient.from_settings(settings)
    result = TickResult(name="orphan")

    result.orphans = relational_storage.find_orphans(
        session, tenant_db=tenant_db, settings=settings
    )
    result.swept = sum(len(names) for names in result.orphans.values())
    if result.swept:
        logger.warning(
            "Orphaned tenant objects: databases=%s roles=%s",
            result.orphans["databases"],
            result.orphans["roles"],
        )
    else:
        logger.info("Orphan sweep complete: nothing unaccounted for")
    return result


def invitation_tick(
    session: Session,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> TickResult:
    """Forget access list invitations too old to count against any limit."""
    result = TickResult(name="invitations", swept=app_access.sweep_invitations(session))
    logger.info("Invitation sweep complete: forgot=%s", result.swept)
    return result


def run_ticks(ticks: list[Callable[[], TickResult]], *, emit: Any = None) -> list[TickResult]:
    """Run each tick, letting a failure in one stop only that one."""
    results: list[TickResult] = []
    for tick in ticks:
        try:
            result = tick()
        except Exception:
            logger.exception("Tick failed; continuing with the rest")
            continue
        results.append(result)
        if emit is not None and (result.swept or result.changed or result.failed):
            emit(
                {
                    "tick": result.name,
                    "swept": result.swept,
                    "changed": result.changed,
                    "failed": result.failed,
                }
            )
    return results


def run_db_worker(
    *,
    settings: CaelusSettings | None = None,
    tenant_db: PostgresAdminClient | None = None,
    emit: Any = None,
    max_passes: int | None = None,
) -> None:
    """Repeat the ticks until signalled.

    ``max_passes`` bounds the loop for tests; production leaves it unset.
    """
    settings = settings or get_settings()
    shutdown = False

    def _handle_signal(signum: int, frame: object) -> None:
        nonlocal shutdown
        shutdown = True
        logger.info("Caught signal %s, finishing pass then exiting (pid=%s)", signum, os.getpid())

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    # Each tick keeps its own cadence: quotas are customer-facing state and
    # move minute to minute, while purging and orphan-hunting are daily.
    schedule = [
        (quota_tick, settings.db_worker_quota_interval_seconds),
        (storage_tick, settings.db_worker_quota_interval_seconds),
        (purge_tick, settings.db_worker_purge_interval_seconds),
        (orphan_tick, settings.db_worker_orphan_interval_seconds),
        (invitation_tick, settings.db_worker_purge_interval_seconds),
    ]
    logger.info(
        "Database worker started: quota=%ss storage=%ss purge=%ss orphan=%ss invitations=%ss",
        *(interval for _, interval in schedule),
    )

    # Every tick runs on the first pass, so a restart is also a full sweep.
    due_at = {tick.__name__: 0.0 for tick, _ in schedule}
    passes = 0
    while not shutdown:
        now = time.monotonic()
        ready = [(tick, interval) for tick, interval in schedule if due_at[tick.__name__] <= now]
        if ready:
            with session_scope() as session:
                run_ticks(
                    [
                        _bind(tick, session, tenant_db=tenant_db, settings=settings)
                        for tick, _ in ready
                    ],
                    emit=emit,
                )
            for tick, interval in ready:
                due_at[tick.__name__] = time.monotonic() + interval

        passes += 1
        if max_passes is not None and passes >= max_passes:
            break
        sleep_until = min(due_at.values())
        while not shutdown and time.monotonic() < sleep_until:
            time.sleep(min(1.0, max(0.0, sleep_until - time.monotonic())))

    logger.info("Database worker stopped after %s pass(es)", passes)


def _bind(tick, session, **kwargs) -> Callable[[], TickResult]:
    """A zero-argument tick, so `run_ticks` guards each one identically."""
    return lambda: tick(session, **kwargs)
