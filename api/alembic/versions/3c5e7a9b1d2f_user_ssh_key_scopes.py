"""user_ssh_key scopes

Adds ``scopes`` to ``user_ssh_key``: the scopes of the credential that added
the key, in the ``X-Freepod-Scope`` format. Every key so far was added by an
unrestricted caller, so existing keys get ``*``. There is no default, so an
insert that forgets the scopes fails instead of adding an unrestricted key.

Revision ID: 3c5e7a9b1d2f
Revises: 47859c4894af
Create Date: 2026-12-07

"""
from alembic import op
import sqlalchemy as sa


revision = "3c5e7a9b1d2f"
down_revision = "47859c4894af"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("user_ssh_key", sa.Column("scopes", sa.Text(), nullable=True))
    op.execute("UPDATE user_ssh_key SET scopes = '*'")
    op.alter_column("user_ssh_key", "scopes", nullable=False)


def downgrade() -> None:
    op.drop_column("user_ssh_key", "scopes")
