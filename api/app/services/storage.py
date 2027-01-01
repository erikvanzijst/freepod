"""How full an app's storage is, the emails about that, and changing its limits
(storage-fullness, deployment-storage-limits)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
import logging
from urllib.parse import quote
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from app.config import CaelusSettings, get_settings
from app.models import (
    AuditAction,
    AuditLogORM,
    DeploymentORM,
    DeploymentRead,
    DeploymentStorageORM,
    DeploymentUpdate,
    ProductTemplateVersionORM,
    StorageKind,
    StorageRead,
    UserORM,
)
from app.services import notifications, power
from app.services.errors import ConflictException, InvalidInputException
from app.services.jobs import JobService
from app.services.reconcile_constants import (
    DEPLOYMENT_STATUS_ERROR,
    DEPLOYMENT_STATUS_READY,
    JOB_REASON_STORAGE,
)

logger = logging.getLogger(__name__)

WARN, FULL, CALM = 80, 100, 70

NAMES = {
    StorageKind.DISK: "disk",
    StorageKind.DATABASE: "database",
    StorageKind.OBJECTS: "object storage",
}


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def percent_full(used: int, limit: int, usable: int | None = None) -> int:
    """How full storage is. A disk holds a little less than its limit."""
    # A disk that is still growing holds much less, which doesn't count.
    room = limit if usable is None else max(usable, limit * 9 // 10)
    return round(100 * used / room)


def _level(percent: int) -> int | None:
    return FULL if percent >= FULL else WARN if percent >= WARN else None


def notice(percent: int, notified: int | None) -> tuple[int | None, int | None]:
    """What to email about now, and what the owner was then last emailed about."""
    if percent < CALM:
        notified = None
    level = _level(percent)
    due = level if level and level > (notified or 0) else None
    return due, due or notified


def allowed(user: UserORM, kind: StorageKind, settings: CaelusSettings) -> tuple[int, int]:
    """What a new app gets, and the most its owner can choose."""
    free = settings.free_limit(kind)
    if free is not None and not user.mollie_customer_id:
        return free, free
    return settings.default_limit(kind), settings.max_limit(kind)


def template_kinds(template: ProductTemplateVersionORM) -> list[StorageKind]:
    """The kinds of storage that a new app gets."""
    from app.services import object_storage, relational_storage

    has = {
        StorageKind.DISK: template.product.disk_claim is not None,
        StorageKind.DATABASE: relational_storage.template_enables(template),
        StorageKind.OBJECTS: object_storage.template_enables(template),
    }
    return [kind for kind in StorageKind if has[kind]]


def kinds(deployment: DeploymentORM) -> list[StorageKind]:
    """The kinds of storage that an app has."""
    template = deployment.desired_template
    found = template_kinds(template) if template is not None else []
    return [k for k in found if k is not StorageKind.DISK or deployment.disk_limit_bytes is not None]


def disk_claim(deployment: DeploymentORM) -> str:
    return deployment.desired_template.product.disk_claim.replace("{release}", deployment.name)


def limit_of(deployment: DeploymentORM, kind: StorageKind, settings: CaelusSettings) -> int:
    return getattr(deployment, kind.limit_field) or settings.default_limit(kind)


def reads(session: Session, deployments: Iterable[DeploymentORM]) -> dict[UUID, list[StorageRead]]:
    """Each deployment's `storage`, in one statement whatever their number."""
    deployments = list(deployments)
    settings = get_settings()
    rows = {
        (row.deployment_id, row.kind): row
        for row in session.exec(
            select(DeploymentStorageORM).where(
                DeploymentStorageORM.deployment_id.in_([d.id for d in deployments])
            )
        )
    }
    return {
        d.id: [_read(d, kind, rows.get((d.id, kind)), settings) for kind in kinds(d)]
        for d in deployments
    }


def _read(
    deployment: DeploymentORM,
    kind: StorageKind,
    row: DeploymentStorageORM | None,
    settings: CaelusSettings,
) -> StorageRead:
    limit = limit_of(deployment, kind, settings)
    return StorageRead(
        kind=kind,
        used_bytes=row.used_bytes if row else None,
        limit_bytes=limit,
        percent=percent_full(row.used_bytes, limit, row.usable_bytes) if row else None,
        max_bytes=max(limit, allowed(deployment.user, kind, settings)[1]),
        measured_at=row.measured_at if row else None,
    )


# ── Measuring ─────────────────────────────────────────────────────────────


def is_recorded(
    deployment: DeploymentORM,
    kind: StorageKind,
    used: int,
    usable: int | None,
    row: DeploymentStorageORM | None,
    settings: CaelusSettings,
) -> bool:
    """Whether *row* already says this, and there is nothing to email about."""
    if row is None or (row.used_bytes, row.usable_bytes) != (used, usable):
        return False
    percent = percent_full(used, limit_of(deployment, kind, settings), usable)
    return notice(percent, row.notified_percent) == (None, row.notified_percent)


def record(
    session: Session,
    deployment: DeploymentORM,
    kind: StorageKind,
    used: int,
    usable: int | None = None,
    *,
    notify: bool = True,
    settings: CaelusSettings | None = None,
) -> int:
    """Keep a measured size and email the owner if it calls for it. Returns the
    percentage. Never commits."""
    settings = settings or get_settings()
    percent = percent_full(used, limit_of(deployment, kind, settings), usable)
    key = {"deployment_id": deployment.id, "kind": kind.value}
    measured = {"used_bytes": used, "usable_bytes": usable, "measured_at": _utcnow()}
    table = DeploymentStorageORM.__table__
    notified = session.execute(
        insert(table)
        .values(**key, **measured)
        .on_conflict_do_update(constraint="pk_deployment_storage", set_=measured)
        .returning(table.c.notified_percent)
    ).scalar_one()
    if not notify:
        return percent
    due, now_notified = notice(percent, notified)
    if due:
        _email(session, deployment, kind, used=used, percent=percent, settings=settings)
    if now_notified != notified:
        session.execute(
            table.update()
            .where(table.c.deployment_id == deployment.id, table.c.kind == kind.value)
            .values(notified_percent=now_notified)
        )
    return percent


def touch(session: Session, kind: StorageKind, deployment_ids: Iterable[UUID]) -> None:
    """Note that these were measured just now, whether or not their size changed.
    Never commits."""
    session.execute(
        update(DeploymentStorageORM)
        .where(
            DeploymentStorageORM.kind == kind.value,
            DeploymentStorageORM.deployment_id.in_(list(deployment_ids)),
        )
        .values(measured_at=_utcnow())
    )


def format_size(size: int) -> str:
    """A size as the dashboard writes it: 8.1 GB, 10 GB, 300 MB."""
    for unit, divisor in (("TB", 1024**4), ("GB", 1024**3)):
        if size >= divisor:
            return f"{size / divisor:.1f}".removesuffix(".0") + f" {unit}"
    return f"{size / 1024**2:.0f} MB"


def _email(
    session: Session,
    deployment: DeploymentORM,
    kind: StorageKind,
    *,
    used: int,
    percent: int,
    settings: CaelusSettings,
) -> None:
    md = notifications.md
    name, app, storage = deployment.display_name, md(deployment.display_name), NAMES[kind]
    limit = limit_of(deployment, kind, settings)
    can_raise = allowed(deployment.user, kind, settings)[1] > limit
    full = percent >= FULL

    at = f" at <https://{deployment.hostname}>" if deployment.hostname else ""
    joined = " of object storage" if kind is StorageKind.OBJECTS else f" {storage}"
    its_limit = f"its **{format_size(limit)}**{joined}"
    delete = f"delete {'data' if kind is StorageKind.DATABASE else 'files'} you no longer need"
    if full and kind is StorageKind.DATABASE:
        # It refuses deletes as well, and that page explains how to do it.
        docs = f"{settings.base_url.rstrip('/')}/docs/developers/storage/postgresql#storage-limit"
        delete = f"[{delete}]({docs})"

    if full:
        state = f"{app}{at} has filled {its_limit}. It's still running, but it can't save anything new."
    else:
        state = (
            f"{app}{at} is using **{format_size(used)}** of {its_limit}. "
            f"When it's full, {app} keeps running but can't save anything new."
        )
    if can_raise:
        way_out = (
            f"Raising the limit gives {app} more room to grow and doesn't cost anything. "
            "We only charge for what you use."
        )
        if full:
            way_out += f" You can also {delete}."
    else:
        way_out = f"To make room, {delete}, or contact support for a higher limit."

    fullness = "full" if full else f"{percent}% full"
    notifications.queue(
        session,
        kind="storage.limit_reached" if full else "storage.limit_warning",
        user_id=deployment.user_id,
        subject=f"{name}: {storage} is {fullness}",
        heading=f"{name}'s {storage} is {fullness}",
        body=f"{state}\n\n{way_out}",
        action=notifications.link(
            "Raise the limit" if can_raise else "Open your dashboard",
            f"/?search={quote(deployment.hostname or name, safe='')}",
        ),
        reason=f"You received this email because you own {name} on Freepod.",
    )


# ── Changing limits ───────────────────────────────────────────────────────


def set_storage_limits(
    session: Session,
    *,
    user_id: int,
    deployment_id: UUID,
    actor: UserORM | None,
    limits: dict[StorageKind, int],
    as_admin: bool = False,
) -> DeploymentRead:
    """Change what an app may store, and apply it. Without an actor the platform
    does it, which may go beyond the maximum, as an administrator may."""
    from app.services import deployments

    actor_user_id = actor.id if actor is not None else None
    try:
        deployment = power.locked_deployment(session, user_id=user_id, deployment_id=deployment_id)
        power.refuse_under_maintenance(deployment, "changed")
        failed = deployment.status == DEPLOYMENT_STATUS_ERROR
        if deployment.deleted_at is not None or not (
            failed or deployment.status == DEPLOYMENT_STATUS_READY
        ):
            raise ConflictException(
                "Limits can only be changed while the app is ready or has failed",
                code=power.CODE_DEPLOYMENT_NOT_READY,
            )
        changed = {k: v for k, v in limits.items() if v != getattr(deployment, k.limit_field)}
        if changed:
            _check_limits(
                session, deployment, changed, bounded=actor is not None and not as_admin
            )
            session.add(
                AuditLogORM(
                    user_id=deployment.user_id,
                    actor_user_id=actor_user_id,
                    action=AuditAction.STORAGE_LIMITS_CHANGED,
                    detail={"deployment_id": str(deployment_id)}
                    | {
                        kind.value: {"from": getattr(deployment, kind.limit_field), "to": limit}
                        for kind, limit in changed.items()
                    },
                )
            )
            for kind, limit in changed.items():
                setattr(deployment, kind.limit_field, limit)
            session.add(deployment)
            if failed:
                # A failed release is never applied again, so this makes a new one.
                deployments.update_deployment(
                    session, DeploymentUpdate(id=deployment_id, user_id=user_id)
                )
            else:
                JobService(session).enqueue_job(
                    deployment_id=deployment_id, reason=JOB_REASON_STORAGE
                )
                session.commit()
        else:
            session.rollback()
    except Exception:
        session.rollback()
        raise
    if changed:
        logger.info(
            "Changed storage limits deployment_id=%s actor_user_id=%s limits=%s",
            deployment_id,
            actor_user_id,
            {kind.value: limit for kind, limit in changed.items()},
        )
    session.expire_all()
    return deployments.get_deployment(session, deployment_id=deployment_id)


def _check_limits(
    session: Session, deployment: DeploymentORM, limits: dict[StorageKind, int], *, bounded: bool
) -> None:
    """Refuse limits that aren't possible, and let an email that a new limit made
    outdated be sent again."""
    settings = get_settings()
    found = kinds(deployment)
    rows = {
        row.kind: row
        for row in session.exec(
            select(DeploymentStorageORM)
            .where(DeploymentStorageORM.deployment_id == deployment.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    }
    for kind, limit in limits.items():
        if kind not in found:
            raise InvalidInputException(f"This app has no {NAMES[kind]}", code="no_such_storage")
        current, row = limit_of(deployment, kind, settings), rows.get(kind)
        if limit < current:
            raise InvalidInputException(
                f"The limit for the {NAMES[kind]} is {format_size(current)} and can't be lowered",
                code="limit_too_low",
            )
        maximum = allowed(deployment.user, kind, settings)[1]
        if bounded and limit > maximum and limit > current:
            raise InvalidInputException(
                f"The highest limit for the {NAMES[kind]} is {format_size(max(maximum, current))}",
                code="limit_too_high",
            )
        if row is not None:
            level = _level(percent_full(row.used_bytes, limit, row.usable_bytes))
            if (row.notified_percent or 0) > (level or 0):
                row.notified_percent = level
                session.add(row)
