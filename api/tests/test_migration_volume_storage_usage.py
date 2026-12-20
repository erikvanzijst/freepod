"""Migration coverage for the volume storage metric and its rate.

Follows ``test_migration_object_storage_usage``: each run migrates a throwaway schema,
and alembic runs as a subprocess.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import text

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS = "bd722005b7e2"
VOLUMES = "f7d3eab57fd6"


def _metrics(conn) -> dict[str, tuple[str, str, str, str]]:
    return {
        name: (axis, unit, kind, role)
        for name, axis, unit, kind, role in conn.execute(
            text(
                "SELECT name, axis, unit, kind, role FROM usage_metric "
                "WHERE name = 'volume_byte_hours'"
            )
        )
    }


def test_the_migration_catalogs_and_prices_volume_storage(schema):
    _run("upgrade", VOLUMES, schema=schema)
    with _engine(schema).begin() as conn:
        metrics = _metrics(conn)
        rates = conn.execute(
            text(
                "SELECT r.effective_from, r.unit_price, r.per_quantity "
                "FROM usage_rate r JOIN usage_metric m ON m.id = r.metric_id "
                "WHERE m.name = 'volume_byte_hours'"
            )
        ).all()

    assert metrics == {"volume_byte_hours": ("storage", "byte_hours", "delta", "usage")}
    assert [(str(start), price, per) for start, price, per in rates] == [
        ("2026-12-01 00:00:00", Decimal("0.000137"), Decimal(2**30))
    ]
    # EUR 0.10 per GiB-month, rounded to the rate's precision.
    assert rates[0][1] * 730 == Decimal("0.100010")


def test_downgrade_removes_the_metric_its_rate_and_samples(schema):
    _run("upgrade", VOLUMES, schema=schema)
    with _engine(schema).begin() as conn:
        rates_before = conn.execute(text("SELECT count(*) FROM usage_rate")).scalar_one()
        subject_id = conn.execute(
            text(
                "INSERT INTO usage_subject (kind, ref, first_seen_at, last_seen_at) "
                "VALUES ('pv', 'pvc-x', now(), now()) RETURNING id"
            )
        ).scalar_one()
        conn.execute(
            text(
                "INSERT INTO usage_sample "
                "(subject_id, metric_id, window_start, interval_seconds, observed_at, value) "
                "SELECT :s, id, '2026-12-20 13:00', 3600, now(), 1 FROM usage_metric "
                "WHERE name = 'volume_byte_hours'"
            ),
            {"s": subject_id},
        )

    _run("downgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        assert _metrics(conn) == {}
        assert conn.execute(text("SELECT count(*) FROM usage_sample")).scalar_one() == 0
        rates_after = conn.execute(text("SELECT count(*) FROM usage_rate")).scalar_one()
        assert rates_after == rates_before - 1

    _run("upgrade", VOLUMES, schema=schema)
    with _engine(schema).begin() as conn:
        assert set(_metrics(conn)) == {"volume_byte_hours"}


def test_the_fixture_catalog_matches_the_migration(schema):
    """`usage_fixtures` seeds a second copy; a metric added to one alone fails here."""
    from tests.usage_fixtures import VOLUME_STORAGE_CATALOG

    _run("upgrade", VOLUMES, schema=schema)
    with _engine(schema).begin() as conn:
        assert _metrics(conn) == {name: tuple(rest) for name, *rest in VOLUME_STORAGE_CATALOG}
