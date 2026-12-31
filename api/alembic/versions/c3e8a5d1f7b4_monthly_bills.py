"""monthly bills

Adds ``bill``, ``credit`` and ``audit_log``, what taking payments will need on
``user`` and ``bill``, which products the free allowance covers, their typical cost,
and the kinds of email that billing sends.

Revision ID: c3e8a5d1f7b4
Revises: b6f2d8e4a1c9
Create Date: 2026-12-31

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "c3e8a5d1f7b4"
down_revision = "b6f2d8e4a1c9"
branch_labels = None
depends_on = None

NOW = sa.text("(now() AT TIME ZONE 'utc')")
KINDS = {
    "bill.nothing_due": "at the end of each month, when there's nothing to pay",
    "credit.granted": None,
    "admin.billing_summary": None,
    "admin.billing_delayed": None,
}


def upgrade() -> None:
    op.create_table(
        "bill",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("period_end", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=NOW, nullable=False),
        sa.Column("lines", postgresql.JSONB(), nullable=False),
        sa.Column("net_cents", sa.Integer(), nullable=False),
        sa.Column("vat_percent", sa.Numeric(4, 2), nullable=False),
        sa.Column("vat_cents", sa.Integer(), nullable=False),
        sa.Column("recipient", postgresql.JSONB(), nullable=True),
        sa.Column("mollie_invoice_id", sa.Text(), nullable=True),
        sa.Column("mollie_payment_id", sa.Text(), nullable=True),
        sa.Column("failed_at", sa.DateTime(), nullable=True),
        sa.Column("paid_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("user_id", "period_end", name="pk_bill"),
        sa.UniqueConstraint("mollie_invoice_id", name="uq_bill_mollie_invoice_id"),
        sa.UniqueConstraint("mollie_payment_id", name="uq_bill_mollie_payment_id"),
        sa.CheckConstraint("net_cents >= 0", name="ck_bill_net_cents"),
        sa.CheckConstraint("vat_percent >= 0 AND vat_cents >= 0", name="ck_bill_vat"),
        sa.CheckConstraint("failed_at IS NULL OR paid_at IS NULL", name="ck_bill_failed_or_paid"),
        sa.CheckConstraint("net_cents = 0 OR recipient IS NOT NULL", name="ck_bill_recipient"),
        sa.CheckConstraint(
            "net_cents > 0 OR paid_at IS NOT NULL", name="ck_bill_nothing_due_is_paid"
        ),
    )
    op.create_table(
        "credit",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=NOW, nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("user_id", "created_at", name="pk_credit"),
        sa.CheckConstraint("amount_cents <> 0", name="ck_credit_amount_cents"),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(), server_default=NOW, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("detail", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
    )
    op.create_index("ix_audit_log_user", "audit_log", ["user_id", "id"])

    op.add_column("user", sa.Column("mollie_customer_id", sa.Text(), nullable=True))
    op.add_column("user", sa.Column("invoice_recipient", postgresql.JSONB(), nullable=True))
    op.add_column("user", sa.Column("spending_limit_cents", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_user_spending_limit_cents", "user", "spending_limit_cents > 0"
    )
    op.create_check_constraint(
        "ck_user_mollie_customer_has_recipient",
        "user",
        "mollie_customer_id IS NULL OR invoice_recipient IS NOT NULL",
    )

    op.add_column(
        "product",
        sa.Column("free_allowance", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column("product", sa.Column("typical_cost_cents", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_product_typical_cost_cents", "product", "typical_cost_cents > 0"
    )

    op.bulk_insert(
        sa.table(
            "notification_kind",
            sa.column("kind", sa.Text()),
            sa.column("unsubscribable", sa.Boolean()),
            sa.column("description", sa.Text()),
        ),
        [
            {"kind": kind, "unsubscribable": description is not None, "description": description}
            for kind, description in KINDS.items()
        ],
    )


def downgrade() -> None:
    for table in ("notification_outbox", "notification_kind"):
        op.execute(
            sa.text(f"DELETE FROM {table} WHERE kind = ANY(:kinds)").bindparams(
                sa.bindparam("kinds", list(KINDS), type_=postgresql.ARRAY(sa.Text()))
            )
        )
    for column in ("free_allowance", "typical_cost_cents"):
        op.drop_column("product", column)
    op.drop_constraint("ck_user_mollie_customer_has_recipient", "user")
    for column in ("mollie_customer_id", "invoice_recipient", "spending_limit_cents"):
        op.drop_column("user", column)
    for table in ("audit_log", "credit", "bill"):
        op.drop_table(table)
