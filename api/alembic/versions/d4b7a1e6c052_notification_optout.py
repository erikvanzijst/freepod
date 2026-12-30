"""notification_optout: who unsubscribed from which kind of notification

A kind that can be unsubscribed from also says when it is sent, for the
unsubscribe page: "We email you <description>."

Revision ID: d4b7a1e6c052
Revises: a8d4f1c6b927
Create Date: 2026-12-30

"""
from alembic import op
import sqlalchemy as sa


revision = "d4b7a1e6c052"
down_revision = "a8d4f1c6b927"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("notification_kind", sa.Column("description", sa.Text(), nullable=True))
    op.execute(
        """
        UPDATE notification_kind SET description = CASE kind
            WHEN 'access.invitation_accepted' THEN 'when someone accepts your invitation to an app'
            WHEN 'admin.account_created' THEN 'when someone creates an account'
            WHEN 'admin.deployment_created' THEN 'when someone creates a deployment'
        END
        """
    )
    op.create_check_constraint(
        "ck_notification_kind_described", "notification_kind", "NOT unsubscribable OR description IS NOT NULL"
    )
    op.create_table(
        "notification_optout",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["kind"], ["notification_kind.kind"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "kind"),
    )


def downgrade() -> None:
    op.drop_table("notification_optout")
    op.drop_constraint("ck_notification_kind_described", "notification_kind")
    op.drop_column("notification_kind", "description")
