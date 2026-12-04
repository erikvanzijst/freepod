"""user display_name

Adds the nullable ``display_name`` to ``user``: the caller's Keycloak
``name`` claim as the edge last presented it.

Revision ID: 47859c4894af
Revises: f233fce3bb85
Create Date: 2026-12-04

"""
from alembic import op
import sqlalchemy as sa


revision = "47859c4894af"
down_revision = "f233fce3bb85"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user", sa.Column("display_name", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("user", "display_name")
