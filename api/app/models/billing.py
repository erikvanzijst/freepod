"""Monthly bills, the credit that pays for them, and the audit log.

A bill and its lines never change once made, and neither does a credit row: a balance is
the sum of an account's rows. The audit log is for people to read: nothing decides
anything from it.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal, Optional
from uuid import UUID

from pydantic import BeforeValidator, StringConstraints
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    """Naive UTC, matching the schema's timestamp columns."""
    return datetime.now(UTC).replace(tzinfo=None)


_NOW = text("(now() AT TIME ZONE 'utc')")


class BillORM(SQLModel, table=True):
    """What one account used in one period, and what paid for it."""

    __tablename__ = "bill"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "period_end", name="pk_bill"),
        UniqueConstraint("mollie_invoice_id", name="uq_bill_mollie_invoice_id"),
        UniqueConstraint("mollie_payment_id", name="uq_bill_mollie_payment_id"),
        CheckConstraint("net_cents >= 0", name="ck_bill_net_cents"),
        CheckConstraint("vat_percent >= 0 AND vat_cents >= 0", name="ck_bill_vat"),
        CheckConstraint("failed_at IS NULL OR paid_at IS NULL", name="ck_bill_failed_or_paid"),
        CheckConstraint("net_cents = 0 OR recipient IS NOT NULL", name="ck_bill_recipient"),
        CheckConstraint("net_cents > 0 OR paid_at IS NOT NULL", name="ck_bill_nothing_due_is_paid"),
    )

    user_id: int = Field(sa_column=Column(Integer, ForeignKey("user.id"), nullable=False))
    # Exclusive: February 1 for January's bill.
    period_end: datetime = Field(sa_column=Column(DateTime(), nullable=False))
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(), nullable=False, server_default=_NOW),
    )
    # `BillLine`s, as JSON.
    lines: list[dict[str, Any]] = Field(sa_column=Column(JSONB(), nullable=False))
    net_cents: int = Field(sa_column=Column(Integer(), nullable=False))
    vat_percent: Decimal = Field(sa_column=Column(Numeric(4, 2), nullable=False))
    vat_cents: int = Field(sa_column=Column(Integer(), nullable=False))
    recipient: Optional[dict[str, Any]] = Field(
        default=None, sa_column=Column(JSONB(none_as_null=True), nullable=True)
    )
    mollie_invoice_id: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    mollie_payment_id: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    failed_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(), nullable=True))
    paid_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime(), nullable=True))


class CreditORM(SQLModel, table=True):
    """One change to an account's credit, excluding VAT; below zero when used."""

    __tablename__ = "credit"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "created_at", name="pk_credit"),
        CheckConstraint("amount_cents <> 0", name="ck_credit_amount_cents"),
    )

    user_id: int = Field(sa_column=Column(Integer, ForeignKey("user.id"), nullable=False))
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(), nullable=False, server_default=_NOW),
    )
    amount_cents: int = Field(sa_column=Column(Integer(), nullable=False))
    # The customer sees this.
    reason: str = Field(sa_column=Column(Text(), nullable=False))


class AuditAction(StrEnum):
    CREDIT_GRANTED = "credit.granted"
    STORAGE_LIMITS_CHANGED = "storage.limits_changed"
    APP_DELETED = "app.deleted"


class AuditLogORM(SQLModel, table=True):
    """Something that happened to an account. No foreign keys, so that a row outlives
    what it mentions, and no personal data."""

    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_user", "user_id", "id"),)

    id: Optional[int] = Field(
        default=None,
        sa_column=Column(BigInteger(), Identity(always=True), primary_key=True),
    )
    created_at: datetime = Field(
        default_factory=_utcnow,
        sa_column=Column(DateTime(), nullable=False, server_default=_NOW),
    )
    # Null when it concerns the whole platform.
    user_id: Optional[int] = Field(default=None, sa_column=Column(Integer(), nullable=True))
    # Null when the platform did it.
    actor_user_id: Optional[int] = Field(default=None, sa_column=Column(Integer(), nullable=True))
    action: AuditAction = Field(sa_column=Column(Text(), nullable=False))
    detail: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB(), nullable=False, server_default=text("'{}'")),
    )


class BillLine(SQLModel):
    """One line of a bill: an app and its cost, or something that pays for it."""

    description: str
    # Both null on a line that isn't an app's.
    hostname: Optional[str] = None
    deployment_id: Optional[UUID] = None
    net_cents: int


class BillRead(SQLModel):
    # Exclusive: February 1 for January's bill.
    period_end: datetime
    lines: list[BillLine]
    net_cents: int


# Which of an account's apps may run: all, those the free allowance covers, or none.
Runs = Literal["all", "covered", "none"]
NearlyUsed = Literal["allowance", "credit"]


class BillingRead(SQLModel):
    """An account's current month so far. Amounts are euro cents excluding VAT."""

    month_start: datetime
    month_end: datetime
    lines: list[BillLine]
    net_cents: int
    allowance_cents: int
    allowance_left_cents: int
    # Whether the allowance covers every product, or only Custom apps.
    allowance_covers_all: bool
    credit_left_cents: int
    recorded_through: Optional[datetime] = None
    runs: Runs
    # What keeps the running apps running and is at least 80% used.
    nearly_used: Optional[NearlyUsed] = None
    apps: int
    # Null without a maximum.
    max_apps: Optional[int] = None


CREDIT_REASON_MAX = 200
# What the column holds.
MAX_CENTS = 2**31 - 1


def one_line(value: object) -> object:
    """Whitespace collapsed, so that a reason stays within its quote in the email."""
    return " ".join(value.split()) if isinstance(value, str) else value


CreditReason = Annotated[
    str,
    BeforeValidator(one_line),
    StringConstraints(min_length=1, max_length=CREDIT_REASON_MAX),
]


class CreditGrant(SQLModel):
    amount_cents: int = Field(gt=0, le=MAX_CENTS)
    reason: CreditReason


class CreditRead(SQLModel):
    credit_left_cents: int


class SourceBehind(SQLModel):
    """Usage that isn't all recorded, such as "database usage", and up to when it is."""

    usage: str
    # Null for builds, which are recorded one by one.
    recorded_through: Optional[datetime] = None


class MonthTotals(SQLModel):
    """What a closed month's bills add up to, and what holds up the missing ones."""

    period_end: datetime
    bills: int
    missing: int
    behind: list[SourceBehind]
    used_cents: int
    allowance_cents: int
    credit_cents: int
    not_charged_cents: int
    not_charged_accounts: int


class AccountBilling(SQLModel):
    user_id: int
    email: str
    running: int
    stopped: int
    used_cents: int
    credit_left_cents: int


class PastDateApp(SQLModel):
    """An app that nothing pays for and that was kept until a day that has passed."""

    deployment_id: UUID
    user_id: int
    email: str
    name: str
    hostname: Optional[str] = None
    stopped_at: datetime
    kept_until: date
    stored_bytes: int
    # When its owner was last reminded of this date.
    reminded_at: Optional[datetime] = None


class BillingOverview(SQLModel):
    """Every account's billing. ``last_month`` is null until one has closed since billing
    started."""

    month_start: datetime
    last_month: Optional[MonthTotals] = None
    accounts: list[AccountBilling]
    # Oldest first.
    past_date: list[PastDateApp]
