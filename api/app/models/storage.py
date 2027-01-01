"""What each app stores, and how full that is (storage-fullness)."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import ConfigDict
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    ForeignKey,
    PrimaryKeyConstraint,
    SmallInteger,
    Text,
    Uuid,
)
from sqlmodel import Field, SQLModel

from app.storage_kind import StorageKind


class DeploymentStorageORM(SQLModel, table=True):
    """The last measured size of one kind of storage that an app has."""

    __tablename__ = "deployment_storage"
    __table_args__ = (
        PrimaryKeyConstraint("deployment_id", "kind", name="pk_deployment_storage"),
        CheckConstraint("kind IN ('disk', 'database', 'objects')", name="ck_deployment_storage_kind"),
        CheckConstraint("notified_percent IN (80, 100)", name="ck_deployment_storage_notified"),
    )

    deployment_id: UUID = Field(
        sa_column=Column(Uuid, ForeignKey("deployment.id", ondelete="CASCADE"), nullable=False)
    )
    kind: StorageKind = Field(sa_column=Column(Text(), nullable=False))
    used_bytes: int = Field(sa_column=Column(BigInteger, nullable=False))
    # What a disk's file system can hold, a few percent below the limit. Null for the others.
    usable_bytes: Optional[int] = Field(default=None, sa_column=Column(BigInteger, nullable=True))
    # A disk or bucket of the same size isn't written again, so there it is when it got this size.
    measured_at: datetime
    # What the owner was last emailed about: 80, 100 or nothing yet.
    notified_percent: Optional[int] = Field(
        default=None, sa_column=Column(SmallInteger, nullable=True)
    )


class StorageRead(SQLModel):
    """One kind of storage of an app. What was never measured is null."""

    kind: StorageKind
    used_bytes: Optional[int] = None
    limit_bytes: int
    percent: Optional[int] = None
    # The highest limit that the app's owner can choose.
    max_bytes: int
    measured_at: Optional[datetime] = None


class StorageLimitsUpdate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    disk_limit_bytes: Optional[int] = Field(default=None, gt=0, lt=2**63)
    database_limit_bytes: Optional[int] = Field(default=None, gt=0, lt=2**63)
    object_limit_bytes: Optional[int] = Field(default=None, gt=0, lt=2**63)
