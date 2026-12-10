"""The build cache volume pool (build-cache-volumes; design in the
build-cache-volume-pool change).

The database decides; the cluster follows. A lease is recorded in the claim's
transaction, every cluster object is named from the slot row, and the sweep is
the only thing that deletes one.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Callable
from uuid import UUID

from sqlalchemy import exists, update
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from app.config import CaelusSettings
from app.models import BuildORM, DeploymentORM
from app.models.build_cache import (
    SPARE_FAILED,
    SPARE_PENDING,
    SPARE_SEEDED,
    SPARE_SEEDING,
    BuildCacheVolumeORM,
)
from app.services.build_constants import BUILD_STATUS_QUEUED, BUILD_STATUS_RUNNING
from app.services.build_jobs import (
    BuildJobClient,
    cache_pvc_manifest,
    cache_pvc_name,
    job_is_complete,
    job_is_failed,
    seed_job_manifest,
    seed_job_name,
)
from app.services.reconcile_constants import (
    DEPLOYMENT_STATUS_DELETED,
    DEPLOYMENT_STATUS_DELETING,
)

logger = logging.getLogger(__name__)

SEED_REPAIR_WINDOW = timedelta(minutes=5)
SEED_RETRY_AFTER = timedelta(hours=1)
RELEASED_GRACE = timedelta(minutes=10)


@dataclass(frozen=True)
class Lease:
    slot: int
    generation: int
    reused: bool

    @property
    def pvc(self) -> str:
        return cache_pvc_name(self.slot, self.generation)


@dataclass
class SweepResult:
    reclaimed: list[int] = field(default_factory=list)
    retired: list[int] = field(default_factory=list)
    respared: list[int] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    seeds_started: list[str] = field(default_factory=list)
    seeds_finished: dict[str, str] = field(default_factory=dict)


def _naive(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(UTC).replace(tzinfo=None)


def _new_row(slot: int) -> dict:
    return {
        "slot": slot,
        "next_generation": 2,
        "generation": 0,
        "spare_generation": 1,
        "owner_id": None,
        "deployment_id": None,
        "clean": False,
        "retired": False,
        "spare_state": SPARE_PENDING,
    }


def _locked_rows(session: Session, size: int) -> list[BuildCacheVolumeORM]:
    if size > 0:
        session.execute(
            insert(BuildCacheVolumeORM)
            .values([_new_row(slot) for slot in range(size)])
            .on_conflict_do_nothing(index_elements=["slot"])
        )
    return list(
        session.exec(
            select(BuildCacheVolumeORM)
            .order_by(BuildCacheVolumeORM.slot)  # type: ignore[arg-type]
            .with_for_update()
        ).all()
    )


def _busy_slots(session: Session) -> set[int]:
    return set(
        session.exec(
            select(BuildORM.cache_slot).where(
                BuildORM.status == BUILD_STATUS_RUNNING,
                BuildORM.cache_slot.is_not(None),  # type: ignore[union-attr]
            )
        ).all()
    )


def _replace_spare(row: BuildCacheVolumeORM) -> None:
    row.spare_generation = row.mint()
    row.spare_state = SPARE_PENDING
    row.spare_builder = None
    row.spare_attempted_at = None


def _advance(row: BuildCacheVolumeORM) -> None:
    """Move the slot to a volume no tenant build has mounted."""
    if row.spare_state == SPARE_SEEDED:
        row.generation = row.spare_generation
        _replace_spare(row)
    else:
        row.generation = row.mint()


# ---------------------------------------------------------------------------
# Leasing
# ---------------------------------------------------------------------------


def _choose(
    free: list[BuildCacheVolumeORM], deployment_id: UUID
) -> BuildCacheVolumeORM | None:
    own = [r for r in free if r.deployment_id == deployment_id]
    if own:
        return own[0]
    stateless = [r for r in free if r.owner_id is None]
    if stateless:
        return sorted(stateless, key=lambda r: (not r.clean, r.slot))[0]
    if free:
        return sorted(free, key=lambda r: (r.last_used_at or datetime.min, r.slot))[0]
    return None


def lease(
    session: Session,
    build: BuildORM,
    *,
    owner_id: int,
    settings: CaelusSettings,
    now: datetime,
) -> Lease | None:
    """Give `build` a pool volume, in the caller's transaction, or None for an emptyDir."""
    size = settings.build_cache_volumes
    if size <= 0:
        return None
    rows = [r for r in _locked_rows(session, size) if r.slot < size]
    for row in rows:
        row.retired = False
    busy = _busy_slots(session)
    row = _choose([r for r in rows if r.slot not in busy], build.deployment_id)
    if row is None:
        return None

    reused = row.clean and (
        row.owner_id is None or (row.owner_id == owner_id and not build.no_cache)
    )
    if not reused:
        _advance(row)
    row.owner_id = owner_id
    row.deployment_id = build.deployment_id
    row.last_used_at = _naive(now)
    row.clean = False
    build.cache_slot = row.slot
    build.cache_generation = row.generation
    session.add(row)
    session.add(build)
    return Lease(slot=row.slot, generation=row.generation, reused=reused)


def replace_lost_volume(session: Session, build: BuildORM) -> None:
    """The running build's volume is being deleted: move it to the slot's next
    volume, and commit. The slot is this build's alone while it runs."""
    row = session.exec(
        select(BuildCacheVolumeORM)
        .where(BuildCacheVolumeORM.slot == build.cache_slot)
        .with_for_update()
    ).one()
    if row.generation == build.cache_generation:
        _advance(row)
    build.cache_generation = row.generation
    session.add(row)
    session.add(build)
    session.commit()


def mark_clean(session: Session, build: BuildORM) -> None:
    """The build's container ended by itself, so its volume may be reused."""
    if build.cache_slot is None or build.cache_generation is None:
        return
    session.execute(
        update(BuildCacheVolumeORM)
        .where(
            BuildCacheVolumeORM.slot == build.cache_slot,
            BuildCacheVolumeORM.generation == build.cache_generation,
        )
        .values(clean=True)
    )


# ---------------------------------------------------------------------------
# The sweep
# ---------------------------------------------------------------------------


def _held_by_deleted_deployment(session: Session, row: BuildCacheVolumeORM) -> bool:
    return bool(
        session.exec(
            select(
                exists().where(
                    BuildORM.cache_slot == row.slot,
                    BuildORM.cache_generation == row.generation,
                    BuildORM.deployment_id == DeploymentORM.id,
                    DeploymentORM.status.in_(  # type: ignore[attr-defined]
                        (DEPLOYMENT_STATUS_DELETING, DEPLOYMENT_STATUS_DELETED)
                    ),
                )
            )
        ).one()
    )


def _reconcile_rows(session: Session, settings: CaelusSettings, result: SweepResult) -> None:
    size = settings.build_cache_volumes
    rows = _locked_rows(session, size)
    busy = _busy_slots(session)
    for row in rows:
        if row.slot >= size:
            if not row.retired:
                row.generation = row.mint()
                _replace_spare(row)
                row.owner_id = None
                row.deployment_id = None
                row.clean = False
                row.retired = True
                result.retired.append(row.slot)
            continue
        row.retired = False
        if row.slot not in busy and _held_by_deleted_deployment(session, row):
            seeded = row.spare_state == SPARE_SEEDED
            _advance(row)
            row.owner_id = None
            row.deployment_id = None
            row.clean = seeded
            result.reclaimed.append(row.slot)
        if row.spare_state == SPARE_SEEDED and row.spare_builder != settings.builder_image:
            _replace_spare(row)
            result.respared.append(row.slot)
        session.add(row)
    session.commit()


def _keep_set(session: Session, settings: CaelusSettings) -> tuple[set[str], set[str]]:
    rows = session.exec(
        select(BuildCacheVolumeORM).where(
            BuildCacheVolumeORM.slot < settings.build_cache_volumes,
            BuildCacheVolumeORM.retired.is_(False),  # type: ignore[attr-defined]
        )
    ).all()
    pvcs: set[str] = set()
    jobs: set[str] = set()
    for row in rows:
        pvcs.add(cache_pvc_name(row.slot, row.generation))
        pvcs.add(cache_pvc_name(row.slot, row.spare_generation))
        if row.spare_state == SPARE_SEEDING:
            jobs.add(seed_job_name(row.slot, row.spare_generation))
    session.commit()
    return pvcs, jobs


def sweep(
    session: Session,
    client: BuildJobClient,
    settings: CaelusSettings,
    *,
    now: datetime,
    pool_node: Callable[[], str | None] | None = None,
) -> SweepResult:
    """Bring the cluster in line with the slot rows. Runs at every pool size, 0 included."""
    result = SweepResult()
    _reconcile_rows(session, settings, result)

    # Listed before the keep-set is read: names only ever grow, so anything a
    # lease makes current in between was either kept already or not yet listed.
    pvcs = client.list_cache_pvcs()
    jobs = client.list_seed_jobs()
    keep_pvcs, keep_jobs = _keep_set(session, settings)
    for obj in jobs:
        if not obj.deleting and obj.name not in keep_jobs:
            client.delete_job(obj.name)
            result.deleted.append(obj.name)
    for obj in pvcs:
        if not obj.deleting and obj.name not in keep_pvcs:
            client.delete_pvc(obj.name)
            result.deleted.append(obj.name)

    for pv in client.list_released_cache_pvs(
        settings.build_cache_storage_class, released_before=now - RELEASED_GRACE
    ):
        logger.warning(
            "Build cache volume %s was released but not removed; its directory may remain on the node",
            pv,
        )

    if settings.build_cache_volumes > 0:
        node = pool_node or (lambda: client.build_pool_node(settings.build_node_pool))
        _advance_seeds(session, client, settings, now=now, pool_node=node, result=result)
        _start_seed(session, client, settings, now=now, pool_node=node, result=result)
    return result


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------


def _create_seed(
    client: BuildJobClient, settings: CaelusSettings, row: BuildCacheVolumeORM, node: str
) -> None:
    client.ensure_pvc(
        cache_pvc_manifest(
            slot=row.slot, generation=row.spare_generation, node=node, settings=settings
        )
    )
    client.ensure_job(
        seed_job_manifest(slot=row.slot, generation=row.spare_generation, settings=settings)
    )


def _advance_seeds(
    session: Session,
    client: BuildJobClient,
    settings: CaelusSettings,
    *,
    now: datetime,
    pool_node: Callable[[], str | None],
    result: SweepResult,
) -> None:
    rows = session.exec(
        select(BuildCacheVolumeORM)
        .where(
            BuildCacheVolumeORM.slot < settings.build_cache_volumes,
            BuildCacheVolumeORM.retired.is_(False),  # type: ignore[attr-defined]
            BuildCacheVolumeORM.spare_state == SPARE_SEEDING,
        )
        .with_for_update()
    ).all()
    repair: list[BuildCacheVolumeORM] = []
    for row in rows:
        name = seed_job_name(row.slot, row.spare_generation)
        job = client.get_job(name)
        if job is None:
            attempted = row.spare_attempted_at or datetime.min
            if _naive(now) - attempted < SEED_REPAIR_WINDOW:
                repair.append(row)
                continue
            row.spare_state = SPARE_FAILED
        elif job_is_complete(job):
            row.spare_state = SPARE_SEEDED
        elif job_is_failed(job):
            row.spare_state = SPARE_FAILED
        else:
            continue
        result.seeds_finished[name] = row.spare_state
        logger.info("Seed %s -> %s", name, row.spare_state)
        session.add(row)
    session.commit()
    for row in repair:
        node = pool_node()
        if node is not None:
            _create_seed(client, settings, row, node)


def _start_seed(
    session: Session,
    client: BuildJobClient,
    settings: CaelusSettings,
    *,
    now: datetime,
    pool_node: Callable[[], str | None],
    result: SweepResult,
) -> None:
    building = session.exec(
        select(
            exists().where(
                BuildORM.status.in_((BUILD_STATUS_QUEUED, BUILD_STATUS_RUNNING))  # type: ignore[attr-defined]
            )
        )
    ).one()
    if building:
        return
    rows = [
        r
        for r in _locked_rows(session, settings.build_cache_volumes)
        if r.slot < settings.build_cache_volumes and not r.retired
    ]
    if any(r.spare_state == SPARE_SEEDING for r in rows):
        session.commit()
        return
    stamp = _naive(now)
    row = next(
        (
            r
            for r in rows
            if r.spare_state == SPARE_PENDING
            or (
                r.spare_state == SPARE_FAILED
                and (r.spare_attempted_at or datetime.min) < stamp - SEED_RETRY_AFTER
            )
        ),
        None,
    )
    node = pool_node() if row is not None else None
    if row is None or node is None:
        session.commit()
        return
    if row.spare_state == SPARE_FAILED:
        _replace_spare(row)
    row.spare_state = SPARE_SEEDING
    row.spare_attempted_at = stamp
    row.spare_builder = settings.builder_image
    session.add(row)
    session.commit()
    _create_seed(client, settings, row, node)
    name = seed_job_name(row.slot, row.spare_generation)
    result.seeds_started.append(name)
    logger.info("Started seed %s", name)
