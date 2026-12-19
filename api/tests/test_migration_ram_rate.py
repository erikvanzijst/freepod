"""Migration coverage for the RAM rate at the dedicated-server floor."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import text

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS = "065d70882309"
RAM_RATE = "bd722005b7e2"

RAM_RATES = (
    "SELECT r.effective_from, r.unit_price, r.per_quantity "
    "FROM usage_rate r JOIN usage_metric m ON m.id = r.metric_id "
    "WHERE m.name = 'ram_byte_hours' ORDER BY r.effective_from"
)


def test_the_new_rate_starts_in_december_and_keeps_the_old_one(schema):
    _run("upgrade", RAM_RATE, schema=schema)
    with _engine(schema).begin() as conn:
        rows = [tuple(row) for row in conn.execute(text(RAM_RATES))]

    assert rows == [
        (datetime(2026, 6, 1), Decimal("0.002069"), Decimal(2**30)),
        (datetime(2026, 12, 1), Decimal("0.006164"), Decimal(2**30)),
    ]


def test_downgrade_removes_only_the_new_rate(schema):
    _run("upgrade", RAM_RATE, schema=schema)
    _run("downgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        rows = [tuple(row) for row in conn.execute(text(RAM_RATES))]

    assert rows == [(datetime(2026, 6, 1), Decimal("0.002069"), Decimal(2**30))]
