"""An account's SSH public keys — owned by a user. A key a person added is
scoped to no deployment; one added through a delegate follows that delegate's
selection (`deployment-selection`).

Nothing consumes these rows yet; see the `account-ssh-keys` design doc.
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import ConfigDict
from sqlmodel import Field, SQLModel
from sqlalchemy import Column, ForeignKey, Index, Integer, SmallInteger, String, Text, Uuid

from app.models.core import _utcnow
from app.models.delegation import delegate_name


class SshKeyORM(SQLModel, table=True):
    __tablename__ = "user_ssh_key"
    __table_args__ = (
        # Uniqueness rides on the fingerprint rather than on `public_key`
        # itself: it is the same guarantee (a digest of that blob) at a fixed
        # 50 characters, and a btree over the blob would exceed its 2704-byte
        # row ceiling at RSA-16384.
        Index("uq_user_ssh_key_fingerprint", "user_id", "fingerprint", unique=True),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    key_type: str = Field(sa_column=Column(String(64), nullable=False))
    # `<type> <base64 blob>`, comment stripped.
    public_key: str = Field(sa_column=Column(Text(), nullable=False))
    fingerprint: str = Field(sa_column=Column(String(64), nullable=False))
    bits: int = Field(sa_column=Column(SmallInteger, nullable=False))
    label: Optional[str] = Field(default=None, sa_column=Column(String(128), nullable=True))
    # The scopes of the credential that added the key, as it stated them.
    scopes: str = Field(sa_column=Column(Text(), nullable=False))
    # The delegate that added the key; None when a person did.
    delegate_id: Optional[UUID] = Field(
        default=None,
        sa_column=Column(
            Uuid,
            ForeignKey("deployment.id", name="fk_user_ssh_key_delegate_id_deployment", ondelete="CASCADE"),
            nullable=True,
            index=True,
        ),
    )
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)


class SshKeyCreate(SQLModel):
    """The entire client-supplied input to registering a key."""

    model_config = ConfigDict(extra="forbid")

    public_key: str
    label: Optional[str] = None


class SshKeyRead(SQLModel):
    """One registered key, in the single representation every read returns."""

    fingerprint: str
    key_type: str
    bits: int
    label: Optional[str] = None
    public_key: str
    scopes: str
    # `deployment:<id>` for a key a delegate added, None for a person's.
    delegate: Optional[str] = None
    created_at: datetime
