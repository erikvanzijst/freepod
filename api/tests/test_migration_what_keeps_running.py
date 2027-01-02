"""Migration coverage for the emails about what keeps running: it can be undone."""

from __future__ import annotations

from sqlalchemy import text

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS, THIS = "e2b9c4f7a6d3", "a7d3f1c9e5b2"


def _kinds(conn) -> dict[str, bool]:
    rows = conn.execute(text("SELECT kind, unsubscribable FROM notification_kind"))
    return {row.kind: row.unsubscribable for row in rows}


def test_up_and_down(schema):
    _run("upgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        before = _kinds(conn)
    _run("upgrade", THIS, schema=schema)
    with _engine(schema).begin() as conn:
        added = {k: v for k, v in _kinds(conn).items() if k not in before}
        assert added == dict.fromkeys(
            (
                "allowance.warning", "allowance.used_up", "credit.warning", "credit.used_up",
                "spending.apps_restarted", "data.deletion_warning", "data.deleted",
                "admin.apps_stopped",
            ),
            False,
        )
        conn.execute(
            text(
                "INSERT INTO notification_outbox (kind, recipient_email, subject, body, reason) "
                "VALUES ('credit.used_up', 'a@b.c', 's', 'b', 'r')"
            )
        )
    _run("downgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        assert _kinds(conn) == before
