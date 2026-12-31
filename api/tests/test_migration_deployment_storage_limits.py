"""Migration coverage for the storage limits: each deployment keeps what its plan gave it."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS = "d4b7a1e6c052"
LIMITS = "b6f2d8e4a1c9"

GIB = 2**30
MIB = 2**20

# name: (system values, the plan's storage and database bytes, the resulting limits)
CASES = {
    "volume": (None, 10 * GIB, None, (10 * GIB, None, None)),
    "volume-other-size": ('{"objectStorage": {"enabled": false}}', 5 * GIB, None, (5 * GIB, None, None)),
    "volume-and-zero-database": ("{}", 10 * GIB, 0, (10 * GIB, None, None)),
    "bucket-and-database": (
        '{"objectStorage": {"enabled": true}, "relationalStorage": {"enabled": true}}',
        100 * GIB,
        1000 * MIB,
        (None, 1000 * MIB, 100 * GIB),
    ),
    "nothing": (None, 0, None, (None, None, None)),
    "null": (None, None, None, (None, None, None)),
}


def _seed(conn) -> None:
    user = conn.execute(
        text(
            "INSERT INTO \"user\" (email, is_admin, created_at, mollie_customer_id) "
            "VALUES ('a@example.com', false, now(), 'cst_1') RETURNING id"
        )
    ).scalar_one()
    for name, (system, storage, database, _) in CASES.items():
        product = conn.execute(
            text("INSERT INTO product (name, created_at) VALUES (:n, now()) RETURNING id"), {"n": name}
        ).scalar_one()
        template = conn.execute(
            text(
                "INSERT INTO product_template_version "
                "(product_id, chart_ref, chart_version, system_values_json, created_at) "
                "VALUES (:p, 'oci://x', '1', CAST(:s AS json), now()) RETURNING id"
            ),
            {"p": product, "s": system},
        ).scalar_one()
        conn.execute(
            text("UPDATE product SET template_id = :t WHERE id = :p"), {"t": template, "p": product}
        )
        plan = conn.execute(
            text("INSERT INTO plan (name, product_id, created_at) VALUES ('Free', :p, now()) RETURNING id"),
            {"p": product},
        ).scalar_one()
        version = conn.execute(
            text(
                "INSERT INTO plan_template_version "
                "(plan_id, price_cents, billing_interval, storage_bytes, database_bytes, created_at) "
                "VALUES (:p, 0, 'monthly', :s, :d, now()) RETURNING id"
            ),
            {"p": plan, "s": storage, "d": database},
        ).scalar_one()
        subscription = conn.execute(
            text(
                "INSERT INTO subscription (plan_template_id, user_id, status, payment_status, created_at) "
                "VALUES (:v, :u, 'active', 'current', now()) RETURNING id"
            ),
            {"v": version, "u": user},
        ).scalar_one()
        deployment, release = conn.execute(text("SELECT gen_random_uuid(), gen_random_uuid()")).one()
        conn.execute(
            text(
                "INSERT INTO deployment (id, user_id, desired_template_id, desired_release_id, name, "
                "display_name, namespace, status, generation, subscription_id, created_at) "
                "VALUES (:id, :u, :t, :r, :n, :n, :n, 'ready', 1, :s, now())"
            ),
            {"id": deployment, "u": user, "t": template, "r": release, "n": name, "s": subscription},
        )
        conn.execute(
            text(
                "INSERT INTO deployment_release (id, number, deployment_id, template_id, created_at) "
                "VALUES (:r, 1, :id, :t, now())"
            ),
            {"r": release, "id": deployment, "t": template},
        )


def _limits(conn) -> dict[str, tuple]:
    rows = conn.execute(
        text("SELECT name, disk_limit_bytes, database_limit_bytes, object_limit_bytes FROM deployment")
    )
    return {row[0]: tuple(row[1:]) for row in rows}


def _relations(conn, *names: str) -> list[str]:
    return [n for n in names if conn.execute(text("SELECT to_regclass(:n)"), {"n": n}).scalar()]


def test_each_deployment_keeps_the_limits_its_plan_gave_it(schema):
    expected = {name: case[-1] for name, case in CASES.items()}
    billing = ("plan", "plan_template_version", "subscription", "mollie_payment")
    _run("upgrade", PREVIOUS, schema=schema)
    engine = _engine(schema)
    with engine.begin() as conn:
        _seed(conn)

    _run("upgrade", LIMITS, schema=schema)
    with engine.begin() as conn:
        assert _limits(conn) == expected
        assert _relations(conn, *billing) == []

    _run("downgrade", PREVIOUS, schema=schema)
    with engine.begin() as conn:
        assert _relations(conn, *billing) == list(billing)
        assert conn.execute(text("SELECT count(*) FROM deployment WHERE subscription_id IS NULL")).scalar() == 0

    _run("upgrade", LIMITS, schema=schema)
    with engine.begin() as conn:
        for name, (disk, database, objects) in _limits(conn).items():
            # The older schema cannot say "the default", so a round trip spells it out.
            assert disk == expected[name][0]
            assert database == (expected[name][1] or 1000 * MIB)
            assert objects == (expected[name][2])


@pytest.mark.parametrize("column", ["disk_limit_bytes", "database_limit_bytes", "object_limit_bytes"])
def test_a_limit_must_be_positive(schema, column):
    _run("upgrade", PREVIOUS, schema=schema)
    engine = _engine(schema)
    with engine.begin() as conn:
        _seed(conn)
    _run("upgrade", LIMITS, schema=schema)
    with pytest.raises(IntegrityError, match=f"ck_deployment_{column}"), engine.begin() as conn:
        conn.execute(text(f"UPDATE deployment SET {column} = 0"))
