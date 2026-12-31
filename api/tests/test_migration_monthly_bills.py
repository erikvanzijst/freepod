"""Migration coverage for monthly bills: what exists is kept, and it can be undone."""

from __future__ import annotations

from sqlalchemy import text

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS = "b6f2d8e4a1c9"
MONTHLY_BILLS = "c3e8a5d1f7b4"


def _kinds(conn) -> dict[str, tuple]:
    rows = conn.execute(
        text(
            "SELECT kind, unsubscribable, description FROM notification_kind "
            "WHERE kind ~ '^(bill|credit|admin.billing)'"
        )
    )
    return {row.kind: (row.unsubscribable, row.description) for row in rows}


def test_users_and_products_are_kept(schema):
    _run("upgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        conn.execute(
            text("INSERT INTO \"user\" (email, is_admin, created_at) VALUES ('a@b.c', false, now())")
        )
        conn.execute(text("INSERT INTO product (name, created_at) VALUES ('App', now())"))

    _run("upgrade", MONTHLY_BILLS, schema=schema)
    with _engine(schema).begin() as conn:
        user = conn.execute(
            text(
                "SELECT email, mollie_customer_id, invoice_recipient, spending_limit_cents "
                'FROM "user"'
            )
        ).one()
        assert tuple(user) == ("a@b.c", None, None, None)
        product = conn.execute(
            text("SELECT name, free_allowance, typical_cost_cents FROM product")
        ).one()
        assert tuple(product) == ("App", True, None)
        assert _kinds(conn) == {
            "bill.nothing_due": (True, "at the end of each month, when there's nothing to pay"),
            "credit.granted": (False, None),
            "admin.billing_summary": (False, None),
            "admin.billing_delayed": (False, None),
        }
        conn.execute(
            text(
                "INSERT INTO notification_outbox (kind, recipient_email, subject, body, reason) "
                "VALUES ('credit.granted', 'a@b.c', 's', 'b', 'r')"
            )
        )

    _run("downgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        assert _kinds(conn) == {}
        assert conn.execute(text('SELECT count(*) FROM "user"')).scalar() == 1
        assert conn.execute(text("SELECT count(*) FROM product")).scalar() == 1
        assert conn.execute(text("SELECT to_regclass('bill')")).scalar() is None
