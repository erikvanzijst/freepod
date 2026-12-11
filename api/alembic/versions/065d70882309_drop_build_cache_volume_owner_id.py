"""drop build_cache_volume.owner_id

A pool volume is only reused by the deployment it last built, so
``deployment_id`` alone records whose state it holds. ``owner_id`` was set and
cleared together with it. The downgrade derives it back from the deployment.

Revision ID: 065d70882309
Revises: 7b2e4c9d1a60
Create Date: 2026-12-11

"""
from alembic import op
import sqlalchemy as sa


revision = "065d70882309"
down_revision = "7b2e4c9d1a60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("build_cache_volume", "owner_id")


def downgrade() -> None:
    op.add_column("build_cache_volume", sa.Column("owner_id", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE build_cache_volume v SET owner_id = d.user_id"
        " FROM deployment d WHERE d.id = v.deployment_id"
    )
