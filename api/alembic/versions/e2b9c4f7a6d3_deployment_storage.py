"""deployment storage

Adds the last measured size of each kind of storage that an app has, which claim is
a product's disk, and the emails about storage that fills up. Database limits below
1 GiB become 1 GiB.

Revision ID: e2b9c4f7a6d3
Revises: c3e8a5d1f7b4
Create Date: 2027-01-01

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "e2b9c4f7a6d3"
down_revision = "c3e8a5d1f7b4"
branch_labels = None
depends_on = None

KINDS = ("storage.limit_warning", "storage.limit_reached")
GIB = 1024**3


def upgrade() -> None:
    op.create_table(
        "deployment_storage",
        sa.Column("deployment_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("used_bytes", sa.BigInteger(), nullable=False),
        sa.Column("usable_bytes", sa.BigInteger(), nullable=True),
        sa.Column("measured_at", sa.DateTime(), nullable=False),
        sa.Column("notified_percent", sa.SmallInteger(), nullable=True),
        sa.ForeignKeyConstraint(["deployment_id"], ["deployment.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("deployment_id", "kind", name="pk_deployment_storage"),
        sa.CheckConstraint(
            "kind IN ('disk', 'database', 'objects')", name="ck_deployment_storage_kind"
        ),
        sa.CheckConstraint("notified_percent IN (80, 100)", name="ck_deployment_storage_notified"),
    )
    op.add_column("product", sa.Column("disk_claim", sa.Text(), nullable=True))

    op.execute(
        """
        INSERT INTO deployment_storage
            (deployment_id, kind, used_bytes, measured_at, notified_percent)
        SELECT deployment_id, 'database', size_bytes, measured_at,
               CASE WHEN warned_threshold = 90 THEN 80 ELSE warned_threshold END
        FROM deployment_database
        WHERE size_bytes IS NOT NULL AND measured_at IS NOT NULL
        """
    )
    op.execute(
        f"UPDATE deployment SET database_limit_bytes = {GIB} WHERE database_limit_bytes < {GIB}"
    )
    op.bulk_insert(
        sa.table(
            "notification_kind",
            sa.column("kind", sa.Text()),
            sa.column("unsubscribable", sa.Boolean()),
        ),
        [{"kind": kind, "unsubscribable": False} for kind in KINDS],
    )


def downgrade() -> None:
    """Limits that were raised stay as they are."""
    for table in ("notification_outbox", "notification_kind"):
        op.execute(
            sa.text(f"DELETE FROM {table} WHERE kind = ANY(:kinds)").bindparams(
                sa.bindparam("kinds", list(KINDS), type_=postgresql.ARRAY(sa.Text()))
            )
        )
    op.drop_column("product", "disk_claim")
    op.drop_table("deployment_storage")
