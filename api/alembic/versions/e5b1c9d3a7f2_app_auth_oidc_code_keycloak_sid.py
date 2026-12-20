"""app auth oidc code keycloak_sid

Adds the nullable ``keycloak_sid`` to ``app_auth_oidc_code``: the Keycloak
session the code was issued in, which the refresh token it yields is bound to
through that session's sign-in record.

Revision ID: e5b1c9d3a7f2
Revises: f7d3eab57fd6
Create Date: 2026-12-20

"""
from alembic import op
import sqlalchemy as sa


revision = "e5b1c9d3a7f2"
down_revision = "f7d3eab57fd6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_auth_oidc_code", sa.Column("keycloak_sid", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("app_auth_oidc_code", "keycloak_sid")
