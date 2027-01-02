"""product own identity

Adds whether the owner of an app may give it a name, description and icon of its own,
and clears the descriptions and icons of apps whose owners may not. Names are kept.

Revision ID: d4b8e2f6a1c7
Revises: a7d3f1c9e5b2
Create Date: 2027-01-02

"""
from alembic import op
import sqlalchemy as sa


revision = "d4b8e2f6a1c7"
down_revision = "a7d3f1c9e5b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "product",
        sa.Column("own_identity", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.execute("UPDATE product SET own_identity = true WHERE slug = 'custom'")
    op.execute(
        """
        UPDATE deployment d
        SET description = NULL, rel_icon_path = NULL, icon_source_sha256 = NULL
        FROM product_template_version t
        JOIN product p ON p.id = t.product_id
        WHERE t.id = d.desired_template_id
          AND NOT p.own_identity
          AND (d.description IS NOT NULL OR d.rel_icon_path IS NOT NULL)
        """
    )


def downgrade() -> None:
    """Descriptions and icons that were cleared stay cleared."""
    op.drop_column("product", "own_identity")
