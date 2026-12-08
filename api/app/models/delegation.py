"""Which deployments a delegate reaches (`deployment-selection`).

A delegate is software the account owner set up to act for them; today only a
deployment's credential, named `deployment:<id>` on the wire. Its selection is
the deployments it may reach; a person reaches every deployment of the account.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Uuid
from sqlmodel import Field, SQLModel

from app.models.core import _utcnow

DELEGATE_KIND = "deployment"


def delegate_name(delegate_id: UUID) -> str:
    return f"{DELEGATE_KIND}:{delegate_id}"


class DeploymentDelegationORM(SQLModel, table=True):
    """One deployment in one delegate's selection. Both belong to one account,
    which the service checks on every insert."""

    __tablename__ = "deployment_delegation"
    __table_args__ = (
        CheckConstraint("delegate_id <> deployment_id", name="ck_deployment_delegation_not_self"),
        Index("ix_deployment_delegation_deployment_id", "deployment_id"),
    )

    delegate_id: UUID = Field(
        sa_column=Column(Uuid, ForeignKey("deployment.id", ondelete="CASCADE"), primary_key=True)
    )
    deployment_id: UUID = Field(
        sa_column=Column(Uuid, ForeignKey("deployment.id", ondelete="CASCADE"), primary_key=True)
    )
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)


class DelegationRead(SQLModel):
    """A delegate's selection: the deployments it reaches, by id."""

    deployments: list[UUID]


class DelegateRead(SQLModel):
    """One delegate of an account and its selection."""

    deployment_id: UUID
    deployments: list[UUID]


class DelegationsRead(SQLModel):
    """Every delegate of an account, oldest first."""

    delegates: list[DelegateRead]
