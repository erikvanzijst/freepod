"""Which deployments a delegate reaches (`deployment-selection`).

A request acts either as a person, who reaches every deployment of the
account, or through a delegate, which reaches only the deployments in its
selection. Outside the selection a deployment does not exist to the delegate.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from app.models import DelegateRead, DeploymentDelegationORM, DeploymentORM, SshKeyORM
from app.models.delegation import DELEGATE_KIND
from app.services.deployment_credentials import grant
from app.services.errors import InvalidInputException, NotFoundException
from app.services.reconcile_constants import DEPLOYMENT_STATUS_DELETED, DEPLOYMENT_STATUS_DELETING

GONE = (DEPLOYMENT_STATUS_DELETING, DEPLOYMENT_STATUS_DELETED)


def parse(value: str) -> UUID | None:
    """The deployment a delegate header names, or None when it is malformed:
    `deployment:<uuid>`, the UUID in lowercase canonical form."""
    kind, sep, ident = value.partition(":")
    if kind != DELEGATE_KIND or not sep:
        return None
    try:
        parsed = UUID(ident)
    except ValueError:
        return None
    return parsed if str(parsed) == ident else None


def _gone(deployment: DeploymentORM) -> bool:
    """Deleted or being deleted. `deleted_at` stays set when a deletion fails
    and the status becomes `error`, so the status alone is not enough."""
    return deployment.deleted_at is not None or deployment.status in GONE


def _live(session: Session, *, user_id: int, deployment_id: UUID) -> DeploymentORM | None:
    deployment = session.get(DeploymentORM, deployment_id)
    if deployment is None or deployment.user_id != user_id or _gone(deployment):
        return None
    return deployment


def _owned(session: Session, *, user_id: int, deployment_id: UUID) -> DeploymentORM:
    """One of the account's deployments, unless deleted; as every route reads one."""
    deployment = session.get(DeploymentORM, deployment_id)
    if deployment is None or deployment.user_id != user_id or deployment.status == DEPLOYMENT_STATUS_DELETED:
        raise NotFoundException("Deployment not found")
    return deployment


def live_delegate(session: Session, *, user_id: int, value: str) -> UUID | None:
    """The delegate a header names, when it is a live deployment of the account."""
    delegate_id = parse(value)
    if delegate_id is None:
        return None
    deployment = _live(session, user_id=user_id, deployment_id=delegate_id)
    return deployment.id if deployment is not None else None


def in_selection(session: Session, *, delegate_id: UUID, deployment_id: UUID) -> bool:
    return session.get(DeploymentDelegationORM, (delegate_id, deployment_id)) is not None


def selected(delegate_id: UUID):
    """A subquery of the deployment ids in a delegate's selection."""
    return select(DeploymentDelegationORM.deployment_id).where(
        DeploymentDelegationORM.delegate_id == delegate_id
    )


def select_into(session: Session, *, delegate_id: UUID, deployment_id: UUID) -> None:
    """Add a deployment to a selection, without committing. Adding one already
    there changes nothing."""
    session.execute(
        insert(DeploymentDelegationORM)
        .values(delegate_id=delegate_id, deployment_id=deployment_id)
        .on_conflict_do_nothing()
    )


def forget(session: Session, *, deployment_id: UUID) -> None:
    """Empty a deployment's own selection and remove the keys added through it,
    without committing. For a deployment being deleted, which stays in the
    selections holding it so their delegates follow its teardown."""
    session.execute(
        delete(DeploymentDelegationORM).where(DeploymentDelegationORM.delegate_id == deployment_id)
    )
    session.execute(delete(SshKeyORM).where(SshKeyORM.delegate_id == deployment_id))


def list_selection(session: Session, *, user_id: int, delegate_id: UUID) -> list[UUID]:
    """The deployments in a delegate's selection, oldest grant first, without
    deleted ones. A delegate being deleted has none."""
    if _gone(_owned(session, user_id=user_id, deployment_id=delegate_id)):
        return []
    return list(
        session.exec(
            select(DeploymentDelegationORM.deployment_id)
            .join(DeploymentORM, DeploymentORM.id == DeploymentDelegationORM.deployment_id)
            .where(
                DeploymentDelegationORM.delegate_id == delegate_id,
                DeploymentORM.status != DEPLOYMENT_STATUS_DELETED,
            )
            .order_by(DeploymentDelegationORM.created_at, DeploymentDelegationORM.deployment_id)
        ).all()
    )


def list_delegates(session: Session, *, user_id: int) -> list[DelegateRead]:
    """The account's live deployments whose desired template grants scopes,
    oldest first, each with its selection as `list_selection` gives it."""
    deployments = session.exec(
        select(DeploymentORM)
        .where(
            DeploymentORM.user_id == user_id,
            DeploymentORM.deleted_at.is_(None),  # type: ignore[union-attr]
            DeploymentORM.status.not_in(GONE),  # type: ignore[attr-defined]
        )
        .order_by(DeploymentORM.created_at, DeploymentORM.id)
    ).unique().all()
    delegates = [
        d.id
        for d in deployments
        if d.desired_template is not None and grant(d.desired_template.system_values_json)
    ]
    if not delegates:
        return []
    selections: dict[UUID, list[UUID]] = {d: [] for d in delegates}
    rows = session.exec(
        select(DeploymentDelegationORM.delegate_id, DeploymentDelegationORM.deployment_id)
        .join(DeploymentORM, DeploymentORM.id == DeploymentDelegationORM.deployment_id)
        .where(
            DeploymentDelegationORM.delegate_id.in_(delegates),  # type: ignore[attr-defined]
            DeploymentORM.status != DEPLOYMENT_STATUS_DELETED,
        )
        .order_by(DeploymentDelegationORM.created_at, DeploymentDelegationORM.deployment_id)
    ).all()
    for delegate_id, deployment_id in rows:
        selections[delegate_id].append(deployment_id)
    return [DelegateRead(deployment_id=d, deployments=selections[d]) for d in delegates]


def add(session: Session, *, user_id: int, delegate_id: UUID, deployment_id: UUID) -> None:
    """Add one of the account's live deployments to a live delegate's selection."""
    if delegate_id == deployment_id:
        raise InvalidInputException(
            "A delegate's own deployment cannot be in its selection", code="self_delegation"
        )
    for subject in (delegate_id, deployment_id):
        if _live(session, user_id=user_id, deployment_id=subject) is None:
            raise NotFoundException("Deployment not found")
    select_into(session, delegate_id=delegate_id, deployment_id=deployment_id)
    session.commit()


def remove(session: Session, *, user_id: int, delegate_id: UUID, deployment_id: UUID) -> None:
    """Take a deployment out of a selection. Removing one not in it, whatever
    its state, changes nothing."""
    _owned(session, user_id=user_id, deployment_id=delegate_id)
    session.execute(
        delete(DeploymentDelegationORM).where(
            DeploymentDelegationORM.delegate_id == delegate_id,
            DeploymentDelegationORM.deployment_id == deployment_id,
        )
    )
    session.commit()
