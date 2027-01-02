"""what keeps running

Adds the kinds of email about what an account has left, and about apps that stop, start
again or are deleted because of it.

Revision ID: a7d3f1c9e5b2
Revises: e2b9c4f7a6d3
Create Date: 2027-01-02

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "a7d3f1c9e5b2"
down_revision = "e2b9c4f7a6d3"
branch_labels = None
depends_on = None

KINDS = (
    "allowance.warning",
    "allowance.used_up",
    "credit.warning",
    "credit.used_up",
    "spending.apps_restarted",
    "data.deletion_warning",
    "data.deleted",
    "admin.apps_stopped",
)


def upgrade() -> None:
    op.bulk_insert(
        sa.table(
            "notification_kind",
            sa.column("kind", sa.Text()),
            sa.column("unsubscribable", sa.Boolean()),
        ),
        [{"kind": kind, "unsubscribable": False} for kind in KINDS],
    )


def downgrade() -> None:
    for table in ("notification_outbox", "notification_kind"):
        op.execute(
            sa.text(f"DELETE FROM {table} WHERE kind = ANY(:kinds)").bindparams(
                sa.bindparam("kinds", list(KINDS), type_=postgresql.ARRAY(sa.Text()))
            )
        )
