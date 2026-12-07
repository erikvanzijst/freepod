"""deployment delegation

Adds ``deployment_delegation``, the deployments each delegate's selection
holds, and ``user_ssh_key.delegate_id``, the delegate that added a key. Every
key so far was added by a person, so existing keys get ``NULL``.

Revision ID: 513bb3867638
Revises: 3c5e7a9b1d2f
Create Date: 2026-12-07

"""
from alembic import op
import sqlalchemy as sa


revision = "513bb3867638"
down_revision = "3c5e7a9b1d2f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deployment_delegation",
        sa.Column(
            "delegate_id",
            sa.Uuid(),
            sa.ForeignKey("deployment.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "deployment_id",
            sa.Uuid(),
            sa.ForeignKey("deployment.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "delegate_id <> deployment_id", name="ck_deployment_delegation_not_self"
        ),
    )
    op.create_index(
        "ix_deployment_delegation_deployment_id", "deployment_delegation", ["deployment_id"]
    )
    op.add_column(
        "user_ssh_key",
        sa.Column(
            "delegate_id",
            sa.Uuid(),
            sa.ForeignKey(
                "deployment.id",
                name="fk_user_ssh_key_delegate_id_deployment",
                ondelete="CASCADE",
            ),
            nullable=True,
        ),
    )
    op.create_index("ix_user_ssh_key_delegate_id", "user_ssh_key", ["delegate_id"])


def downgrade() -> None:
    op.drop_index("ix_user_ssh_key_delegate_id", table_name="user_ssh_key")
    op.drop_constraint(
        "fk_user_ssh_key_delegate_id_deployment", "user_ssh_key", type_="foreignkey"
    )
    op.drop_column("user_ssh_key", "delegate_id")
    op.drop_table("deployment_delegation")
