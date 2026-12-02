"""app auth code preferred_username

Adds the nullable ``preferred_username`` to ``app_auth_code`` and
``app_auth_oidc_code``: the handle of the signing-in account, which the
session's headers and the ID token and userinfo then carry.

Revision ID: f233fce3bb85
Revises: c4f1e8a2b9d7
Create Date: 2026-12-02

"""
from alembic import op
import sqlalchemy as sa


revision = "f233fce3bb85"
down_revision = "c4f1e8a2b9d7"
branch_labels = None
depends_on = None


TABLES = ("app_auth_code", "app_auth_oidc_code")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("preferred_username", sa.Text(), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "preferred_username")
