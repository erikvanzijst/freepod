"""RAM rate at the rented dedicated-server floor

Raises RAM to EUR 4.50 per GiB-month (730 h) from 2026-12-01. The rate must pay retail
rent for rented Hetzner or Scaleway dedicated servers at about 50% of RAM sold. CPU is
unchanged. A new row, so windows before the date keep the old rate.

Revision ID: bd722005b7e2
Revises: 065d70882309
Create Date: 2026-12-20

"""
from alembic import op
import sqlalchemy as sa


revision = "bd722005b7e2"
down_revision = "065d70882309"
branch_labels = None
depends_on = None


METRIC = "ram_byte_hours"
EFFECTIVE_FROM = "2026-12-01"


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO usage_rate (metric_id, effective_from, unit_price, per_quantity) "
            "SELECT id, CAST(:effective_from AS timestamp), CAST(:unit_price AS numeric), "
            "CAST(:per_quantity AS numeric) FROM usage_metric WHERE name = :metric"
        ).bindparams(
            metric=METRIC,
            effective_from=EFFECTIVE_FROM,
            unit_price="0.006164",
            per_quantity=str(2**30),
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM usage_rate WHERE effective_from = CAST(:effective_from AS timestamp) "
            "AND metric_id = (SELECT id FROM usage_metric WHERE name = :metric)"
        ).bindparams(metric=METRIC, effective_from=EFFECTIVE_FROM)
    )
