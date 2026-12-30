"""Migration coverage for ``usage_daily``: what was already recorded is summed into it."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal

from sqlalchemy import text

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS = "e5b1c9d3a7f2"
USAGE_DAILY = "a8d4f1c6b927"

DEPLOYMENT = "00000000-0000-0000-0000-000000000001"

SAMPLE = text(
    "INSERT INTO usage_sample "
    "(subject_id, metric_id, window_start, interval_seconds, observed_at, value) "
    "SELECT sub.id, m.id, :window, 3600, now(), :value "
    "FROM usage_subject sub, usage_metric m WHERE sub.ref = :ref AND m.name = :metric"
)


def _seed(conn) -> None:
    # Only the deployment's id matters here, so the rest of its graph is left out.
    conn.execute(text("SET session_replication_role = replica"))
    columns = {
        name: {"uuid": f"'{DEPLOYMENT}'", "integer": "1", "json": "'[]'"}.get(
            kind, "now()" if kind.startswith("timestamp") else "'x'"
        )
        for name, kind in conn.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'deployment' "
                "AND is_nullable = 'NO'"
            )
        )
    }
    conn.execute(
        text(
            f"INSERT INTO deployment ({', '.join(columns)}) "
            f"VALUES ({', '.join(columns.values())})"
        )
    )
    conn.execute(text("SET session_replication_role = origin"))
    conn.execute(
        text(
            "INSERT INTO usage_subject (kind, ref, deployment_id, first_seen_at, last_seen_at) "
            "VALUES ('container', 'a', :id, now(), now()), ('container', 'b', :id, now(), now()), "
            "('container', 'platform', NULL, now(), now())"
        ),
        {"id": DEPLOYMENT},
    )


def _record(conn, ref: str, metric: str, window: datetime, value: str) -> None:
    conn.execute(
        SAMPLE, {"ref": ref, "metric": metric, "window": window, "value": Decimal(value)}
    )


def _daily(conn) -> list[tuple]:
    return [
        tuple(row)
        for row in conn.execute(
            text(
                "SELECT m.name, d.window_start, d.value FROM usage_daily d "
                "JOIN usage_metric m ON m.id = d.metric_id ORDER BY 1, 2"
            )
        )
    ]


def test_recorded_samples_are_summed_and_later_ones_added(schema):
    _run("upgrade", PREVIOUS, schema=schema)
    first, second = datetime(2026, 12, 1), datetime(2026, 12, 2)
    with _engine(schema).begin() as conn:
        _seed(conn)
        _record(conn, "a", "cpu_core_hours", first.replace(hour=0), "0.5")
        _record(conn, "a", "cpu_core_hours", first.replace(hour=23), "0.25")
        _record(conn, "b", "cpu_core_hours", first.replace(hour=23), "1")
        _record(conn, "b", "cpu_core_hours", second, "2")
        _record(conn, "a", "cpu_usage_cores_avg", first, "9")
        _record(conn, "platform", "cpu_core_hours", first, "9")

    _run("upgrade", USAGE_DAILY, schema=schema)
    with _engine(schema).begin() as conn:
        assert _daily(conn) == [
            ("cpu_core_hours", first, Decimal("1.75")),
            ("cpu_core_hours", second, Decimal("2")),
        ]
        _record(conn, "a", "cpu_core_hours", second.replace(hour=1), "3")
        assert _daily(conn)[1] == ("cpu_core_hours", second, Decimal("5"))

    _run("downgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        _record(conn, "a", "cpu_core_hours", second.replace(hour=2), "1")
        assert conn.execute(text("SELECT to_regclass('usage_daily')")).scalar() is None


def test_the_upgrade_waits_for_a_writer_between_its_subject_and_its_samples(schema):
    """Locking the two tables in any other order than the writers do would deadlock."""
    _run("upgrade", PREVIOUS, schema=schema)
    engine = _engine(schema)
    window = datetime(2026, 12, 1)
    with engine.begin() as conn:
        _seed(conn)

    waiting = text(
        "SELECT count(*) FROM pg_locks WHERE NOT granted AND relation IN "
        "(to_regclass('usage_subject'), to_regclass('usage_sample'))"
    )
    with ThreadPoolExecutor(1) as pool:
        with engine.begin() as writer:
            writer.execute(text("UPDATE usage_subject SET last_seen_at = now()"))
            upgrade = pool.submit(_run, "upgrade", USAGE_DAILY, schema=schema)
            deadline = time.monotonic() + 30
            while not writer.execute(waiting).scalar_one():
                assert not upgrade.done() and time.monotonic() < deadline
                time.sleep(0.05)
            _record(writer, "a", "cpu_core_hours", window, "1")
        upgrade.result()

    with engine.begin() as conn:
        assert _daily(conn) == [("cpu_core_hours", window, Decimal("1"))]
