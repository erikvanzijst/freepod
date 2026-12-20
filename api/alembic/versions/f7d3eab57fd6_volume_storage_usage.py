"""volume storage usage

Catalogs a persistent volume's allocated bytes in byte-hours and prices them at EUR 0.10
per GiB-month (730 h) from 2026-12-01. Consumption only: the claim's size is constant,
and the container measurement already records it as pv_byte_hours. Purely additive.

The rate pays for 3x replicated NVMe on rented dedicated servers at about half full; see
the meter-volume-storage design.

Revision ID: f7d3eab57fd6
Revises: bd722005b7e2
Create Date: 2026-12-20

"""
from alembic import op
import sqlalchemy as sa


revision = "f7d3eab57fd6"
down_revision = "bd722005b7e2"
branch_labels = None
depends_on = None


# (name, axis, unit, kind, role)
METRICS = [
    ("volume_byte_hours", "storage", "byte_hours", "delta", "usage"),
]

# (metric, effective_from, unit_price in EUR, per_quantity)
RATES = [
    ("volume_byte_hours", "2026-12-01", "0.000137", str(2**30)),
]


def upgrade() -> None:
    for name, axis, unit, kind, role in METRICS:
        op.execute(
            sa.text(
                "INSERT INTO usage_metric (name, axis, unit, kind, role) "
                "VALUES (:name, :axis, :unit, :kind, :role)"
            ).bindparams(name=name, axis=axis, unit=unit, kind=kind, role=role)
        )
    for metric, effective_from, unit_price, per_quantity in RATES:
        op.execute(
            sa.text(
                "INSERT INTO usage_rate (metric_id, effective_from, unit_price, per_quantity) "
                "SELECT id, CAST(:effective_from AS timestamp), CAST(:unit_price AS numeric), "
                "CAST(:per_quantity AS numeric) FROM usage_metric WHERE name = :metric"
            ).bindparams(
                metric=metric,
                effective_from=effective_from,
                unit_price=unit_price,
                per_quantity=per_quantity,
            )
        )


def downgrade() -> None:
    names = sa.bindparam("names", [name for name, *_ in METRICS], expanding=True)
    for table in ("usage_sample", "usage_rate"):
        op.execute(
            sa.text(
                f"DELETE FROM {table} WHERE metric_id IN "
                "(SELECT id FROM usage_metric WHERE name IN :names)"
            ).bindparams(names)
        )
    op.execute(sa.text("DELETE FROM usage_metric WHERE name IN :names").bindparams(names))
