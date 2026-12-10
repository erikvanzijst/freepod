"""build cache volume pool

Adds ``build_cache_volume``, one row per pool slot, and the build's
``cache_slot``, ``cache_generation`` and ``no_cache``. Existing builds ran on
no pool volume and asked for nothing, so they get ``NULL`` and ``false``.

Revision ID: 7b2e4c9d1a60
Revises: 513bb3867638
Create Date: 2026-12-10

"""
from alembic import op
import sqlalchemy as sa


revision = "7b2e4c9d1a60"
down_revision = "513bb3867638"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "build_cache_volume",
        sa.Column("slot", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("next_generation", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("spare_generation", sa.Integer(), nullable=False),
        sa.Column("owner_id", sa.Integer(), nullable=True),
        sa.Column("deployment_id", sa.Uuid(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("clean", sa.Boolean(), nullable=False),
        sa.Column("retired", sa.Boolean(), nullable=False),
        sa.Column("spare_state", sa.String(), nullable=False),
        sa.Column("spare_builder", sa.String(), nullable=True),
        sa.Column("spare_attempted_at", sa.DateTime(), nullable=True),
    )
    op.add_column("build", sa.Column("cache_slot", sa.Integer(), nullable=True))
    op.add_column("build", sa.Column("cache_generation", sa.Integer(), nullable=True))
    op.add_column(
        "build",
        sa.Column("no_cache", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "uq_build_running_cache_slot",
        "build",
        ["cache_slot"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index("ix_build_cache_volume", "build", ["cache_slot", "cache_generation"])


def downgrade() -> None:
    op.drop_index("ix_build_cache_volume", table_name="build")
    op.drop_index("uq_build_running_cache_slot", table_name="build")
    op.drop_column("build", "no_cache")
    op.drop_column("build", "cache_generation")
    op.drop_column("build", "cache_slot")
    op.drop_table("build_cache_volume")
