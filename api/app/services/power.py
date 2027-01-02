"""Stopping and starting a deployment (deployment-power-api), and holding it
stopped for maintenance (migrate-deployment-storage) or while nothing pays for it
(app-funding).

Each request records a power row and moves `desired_power_id` in one
transaction with the reconcile it enqueues; the reconciler applies it.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timedelta
from uuid import UUID

from sqlmodel import Session, select

from app.models import DeploymentORM, DeploymentRead
from app.models.core import DeploymentPowerORM, DeploymentReconcileJobORM
from app.services.errors import ConflictException, DeploymentInProgressException, NotFoundException
from app.services.jobs import JobService
from app.services.reconcile_constants import (
    DEPLOYMENT_STATUS_DELETED,
    DEPLOYMENT_STATUS_ERROR,
    DEPLOYMENT_STATUS_READY,
    JOB_REASON_POWER,
    JOB_STATUS_QUEUED,
    JOB_STATUS_RUNNING,
    POWER_REASON_MAINTENANCE,
    POWER_REASON_MANUAL,
    POWER_REASON_PAYMENT,
    POWER_STATE_RUNNING,
    POWER_STATE_STOPPED,
)

logger = logging.getLogger(__name__)

CODE_DEPLOYMENT_NOT_READY = "deployment_not_ready"
CODE_NOT_STARTABLE = "not_startable"
CODE_UNDER_MAINTENANCE = "under_maintenance"

# A hold or release that failed is tried again after a day, which can take a few minutes
# and a release each time. The next one within two days is that same attempt, repeated.
RETRY_AFTER = timedelta(days=1)
REPEAT_WITHIN = timedelta(days=2)

_APPLIED = (DeploymentPowerORM.ended_at.is_not(None), DeploymentPowerORM.error.is_(None))


def under_maintenance(deployment: DeploymentORM) -> bool:
    desired = deployment.desired_power
    return desired is not None and desired.reason == POWER_REASON_MAINTENANCE


def refuse_under_maintenance(deployment: DeploymentORM, action: str) -> None:
    if under_maintenance(deployment):
        raise ConflictException(
            f"Deployment is under maintenance and cannot be {action}; try again later",
            code=CODE_UNDER_MAINTENANCE,
        )


def stop_deployment(
    session: Session, *, user_id: int, deployment_id: UUID, actor_user_id: int | None
) -> DeploymentRead:
    return _change_power(
        session,
        user_id=user_id,
        deployment_id=deployment_id,
        actor_user_id=actor_user_id,
        target=POWER_STATE_STOPPED,
    )


def start_deployment(
    session: Session, *, user_id: int, deployment_id: UUID, actor_user_id: int | None
) -> DeploymentRead:
    return _change_power(
        session,
        user_id=user_id,
        deployment_id=deployment_id,
        actor_user_id=actor_user_id,
        target=POWER_STATE_RUNNING,
    )


def begin_maintenance(session: Session, *, deployment_id: UUID) -> DeploymentRead:
    """Stop a ready deployment for the platform, whatever its power, so that
    neither its owner nor an administrator can start or update it until
    `end_maintenance`. Repeating it while it lasts changes nothing."""
    try:
        deployment = locked_deployment(session, deployment_id=deployment_id)
        if under_maintenance(deployment):
            session.rollback()
            return _read(session, deployment_id)
        if deployment.status != DEPLOYMENT_STATUS_READY:
            raise ConflictException(
                f"Deployment is {deployment.status}; only a ready deployment can enter maintenance",
                code=CODE_DEPLOYMENT_NOT_READY,
            )
        _record(session, deployment, state=POWER_STATE_STOPPED, reason=POWER_REASON_MAINTENANCE)
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Began maintenance for deployment_id=%s", deployment_id)
    return _read(session, deployment_id)


def end_maintenance(session: Session, *, deployment_id: UUID) -> DeploymentRead:
    """Return a deployment under maintenance to the power it last had applied
    outside maintenance, running when it never had any. Also accepted for a
    failed deployment, which nobody else can change while it is held."""
    try:
        deployment = locked_deployment(session, deployment_id=deployment_id)
        if not under_maintenance(deployment):
            session.rollback()
            return _read(session, deployment_id)
        if deployment.status not in (DEPLOYMENT_STATUS_READY, DEPLOYMENT_STATUS_ERROR):
            raise ConflictException(
                f"Deployment is {deployment.status}; maintenance can end only once it is ready or failed",
                code=CODE_DEPLOYMENT_NOT_READY,
            )
        before = _power_before_maintenance(session, deployment_id)
        _record(
            session,
            deployment,
            state=before.state if before is not None else POWER_STATE_RUNNING,
            reason=before.reason if before is not None else POWER_REASON_MANUAL,
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    logger.info("Ended maintenance for deployment_id=%s", deployment_id)
    return _read(session, deployment_id)


def _power_before_maintenance(session: Session, deployment_id: UUID) -> DeploymentPowerORM | None:
    return _last_applied(session, deployment_id, DeploymentPowerORM.reason != POWER_REASON_MAINTENANCE)


def _last_applied(session: Session, deployment_id: UUID, *where) -> DeploymentPowerORM | None:
    """The newest row that was applied without an error, of those asked for."""
    return session.exec(
        select(DeploymentPowerORM)
        .where(
            DeploymentPowerORM.deployment_id == deployment_id,
            *_APPLIED,
            *where,
        )
        .order_by(DeploymentPowerORM.id.desc())
        .limit(1)
    ).one_or_none()


# ── While nothing pays for it ─────────────────────────────────────────────


def held_for_payment(deployment: DeploymentORM) -> bool:
    desired = deployment.desired_power
    return desired is not None and desired.reason == POWER_REASON_PAYMENT


def owners_choice(session: Session, deployment_id: UUID) -> str:
    """The power its owner last chose, whatever the platform did since."""
    stopped = _stopped_by_owner(session, [deployment_id])
    return POWER_STATE_STOPPED if stopped else POWER_STATE_RUNNING


def _stopped_by_owner(session: Session, deployment_ids: list[UUID]) -> set[UUID]:
    """Those whose newest `manual` row that was applied without an error is a stop."""
    chosen = session.exec(
        select(DeploymentPowerORM.deployment_id, DeploymentPowerORM.state)
        .distinct(DeploymentPowerORM.deployment_id)
        .where(
            DeploymentPowerORM.deployment_id.in_(deployment_ids),
            DeploymentPowerORM.reason == POWER_REASON_MANUAL,
            *_APPLIED,
        )
        .order_by(DeploymentPowerORM.deployment_id, DeploymentPowerORM.id.desc())
    )
    return {deployment_id for deployment_id, state in chosen if state == POWER_STATE_STOPPED}


def correct_dates(session: Session, reads: Iterable[DeploymentRead]) -> None:
    """Say when its owner can start it, of a deployment that won't start by itself because
    they had stopped it. At most one statement, whatever the number of reads."""
    waiting = [read for read in reads if read.power.starts_again_at is not None]
    if not waiting:
        return
    stopped = _stopped_by_owner(session, [read.id for read in waiting])
    for read in waiting:
        if read.id in stopped:
            read.power.can_start_at = read.power.starts_again_at
            read.power.starts_again_at = None


def can_hold(session: Session, deployment: DeploymentORM, *, now: datetime) -> bool:
    """Whether `hold` applies now. A hold that a failed start came after is made anew."""
    if under_maintenance(deployment) or not _settled(session, deployment):
        return False
    newest = _newest(session, deployment.id)
    if held_for_payment(deployment) and newest is not None and newest.id == deployment.desired_power_id:
        return False
    return not _failed_lately(deployment, newest, POWER_STATE_STOPPED, POWER_REASON_PAYMENT, now)


def can_release(session: Session, deployment: DeploymentORM, *, now: datetime) -> bool:
    """Whether `release` applies now."""
    if not held_for_payment(deployment) or not _settled(session, deployment):
        return False
    state = owners_choice(session, deployment.id)
    return not _failed_lately(
        deployment, _newest(session, deployment.id), state, POWER_REASON_MANUAL, now
    )


def hold(session: Session, deployment: DeploymentORM, *, now: datetime) -> bool:
    """Stop a deployment that nothing pays for, until `release`. False when this repeats
    an attempt that failed. For a deployment the caller locked; never commits."""
    return _set_by_platform(
        session, deployment, state=POWER_STATE_STOPPED, reason=POWER_REASON_PAYMENT, now=now
    )


def release(session: Session, deployment: DeploymentORM, *, now: datetime) -> bool:
    """Put back the power its owner last chose. Like `hold` otherwise."""
    return _set_by_platform(
        session,
        deployment,
        state=owners_choice(session, deployment.id),
        reason=POWER_REASON_MANUAL,
        now=now,
    )


def failed_since(
    session: Session, deployment: DeploymentORM, *, since: datetime
) -> DeploymentPowerORM | None:
    """The hold or release that failed since then, unless it repeated an earlier one."""
    rows = _newest_rows(session, deployment.id, 2)
    if not rows or rows[0].error is None or rows[0].ended_at is None or rows[0].ended_at < since:
        return None
    newest = rows[0]
    # A release that failed left the hold in place.
    released = newest.actor_user_id is None and held_for_payment(deployment)
    if newest.reason != POWER_REASON_PAYMENT and not released:
        return None
    before = rows[1] if len(rows) > 1 else None
    return None if _repeats(before, newest.state, newest.reason, newest.created_at) else newest


def _set_by_platform(
    session: Session, deployment: DeploymentORM, *, state: str, reason: str, now: datetime
) -> bool:
    from app.services.deployments import repeat_release

    first = not _repeats(_newest(session, deployment.id), state, reason, now)
    if deployment.desired_release_id != deployment.applied_release_id:
        # The reconciler never applies a failed release again.
        repeat_release(session, deployment)
    _record(session, deployment, state=state, reason=reason, created_at=now)
    logger.info(
        "Set power=%s reason=%s for deployment_id=%s first=%s", state, reason, deployment.id, first
    )
    return first


def _settled(session: Session, deployment: DeploymentORM) -> bool:
    """Whether it runs something, or could, and nothing is being done to it."""
    if deployment.deleted_at is not None:
        return False
    failed = deployment.status == DEPLOYMENT_STATUS_ERROR and deployment.applied_release_id
    if deployment.status != DEPLOYMENT_STATUS_READY and not failed:
        return False
    open_job = select(DeploymentReconcileJobORM.id).where(
        DeploymentReconcileJobORM.deployment_id == deployment.id,
        DeploymentReconcileJobORM.status.in_((JOB_STATUS_QUEUED, JOB_STATUS_RUNNING)),
    )
    return session.exec(open_job.limit(1)).first() is None


def _newest_rows(session: Session, deployment_id: UUID, count: int) -> list[DeploymentPowerORM]:
    return list(
        session.exec(
            select(DeploymentPowerORM)
            .where(DeploymentPowerORM.deployment_id == deployment_id)
            .order_by(DeploymentPowerORM.id.desc())
            .limit(count)
        )
    )


def _newest(session: Session, deployment_id: UUID) -> DeploymentPowerORM | None:
    return next(iter(_newest_rows(session, deployment_id, 1)), None)


def _failed(row: DeploymentPowerORM | None, state: str, reason: str, *, after: datetime) -> bool:
    return (
        row is not None
        and (row.state, row.reason) == (state, reason)
        and row.error is not None
        and row.ended_at is not None
        and row.ended_at > after
    )


def _failed_lately(
    deployment: DeploymentORM,
    newest: DeploymentPowerORM | None,
    state: str,
    reason: str,
    now: datetime,
) -> bool:
    return deployment.status == DEPLOYMENT_STATUS_ERROR and _failed(
        newest, state, reason, after=now - RETRY_AFTER
    )


def _repeats(before: DeploymentPowerORM | None, state: str, reason: str, now: datetime) -> bool:
    return _failed(before, state, reason, after=now - REPEAT_WITHIN)


def _record(
    session: Session,
    deployment: DeploymentORM,
    *,
    state: str,
    reason: str,
    actor_user_id: int | None = None,
    created_at: datetime | None = None,
) -> None:
    row = DeploymentPowerORM(
        deployment_id=deployment.id, state=state, reason=reason, actor_user_id=actor_user_id
    )
    if created_at is not None:
        row.created_at = created_at
    session.add(row)
    session.flush()
    deployment.desired_power_id = row.id
    session.add(deployment)
    JobService(session).enqueue_job(deployment_id=deployment.id, reason=JOB_REASON_POWER)
    session.expire(deployment, ["desired_power"])


def locked_deployment(
    session: Session, *, deployment_id: UUID, user_id: int | None = None
) -> DeploymentORM:
    # Lock by id alone: the entity query outer-joins its pointers, and
    # Postgres cannot lock the nullable side of an outer join.
    query = select(DeploymentORM.id).where(DeploymentORM.id == deployment_id)
    if user_id is not None:
        query = query.where(DeploymentORM.user_id == user_id)
    locked = session.exec(query.with_for_update()).one_or_none()
    if locked is None:
        raise NotFoundException("Deployment not found")
    deployment = session.exec(
        select(DeploymentORM)
        .where(DeploymentORM.id == deployment_id)
        .execution_options(populate_existing=True)
    ).one()
    if deployment.status == DEPLOYMENT_STATUS_DELETED:
        raise NotFoundException("Deployment not found")
    return deployment


def _change_power(
    session: Session,
    *,
    user_id: int,
    deployment_id: UUID,
    actor_user_id: int | None,
    target: str,
) -> DeploymentRead:
    try:
        deployment = locked_deployment(session, user_id=user_id, deployment_id=deployment_id)
        desired = deployment.desired_power
        desired_state = desired.state if desired is not None else POWER_STATE_RUNNING
        if desired_state == target:
            session.rollback()
            return _read(session, deployment_id)
        if target == POWER_STATE_RUNNING:
            refuse_under_maintenance(deployment, "started")
        if deployment.status != DEPLOYMENT_STATUS_READY:
            raise ConflictException(
                f"Deployment is {deployment.status}; only a ready deployment can be "
                f"{'stopped' if target == POWER_STATE_STOPPED else 'started'}",
                code=CODE_DEPLOYMENT_NOT_READY,
            )
        if target == POWER_STATE_RUNNING and desired is not None and desired.reason != POWER_REASON_MANUAL:
            raise ConflictException(
                f"Deployment is stopped for {desired.reason} and cannot be started",
                code=CODE_NOT_STARTABLE,
            )

        _record(session, deployment, state=target, reason=POWER_REASON_MANUAL, actor_user_id=actor_user_id)
        session.commit()
    except DeploymentInProgressException:
        session.rollback()
        logger.warning("Power change blocked by in-progress reconcile job deployment_id=%s", deployment_id)
        raise
    except Exception:
        session.rollback()
        raise
    logger.info(
        "Requested power=%s for deployment_id=%s user_id=%s actor_user_id=%s",
        target, deployment_id, user_id, actor_user_id,
    )
    return _read(session, deployment_id)


def _read(session: Session, deployment_id: UUID) -> DeploymentRead:
    from app.services.deployments import get_deployment

    session.expire_all()
    return get_deployment(session, deployment_id=deployment_id)
