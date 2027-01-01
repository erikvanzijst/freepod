"""Migration coverage for deployment storage: sizes and emails carry over, and
only database limits below 1 GiB change."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import text

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS = "c3e8a5d1f7b4"
DEPLOYMENT_STORAGE = "e2b9c4f7a6d3"
GIB = 1024**3


def _deployment(conn, name: str, limit: int | None, size: int | None, warned: int | None) -> None:
    ids = {"id": uuid4(), "release": uuid4(), "name": name}
    conn.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    conn.execute(
        text(
            "INSERT INTO deployment (id, user_id, desired_template_id, desired_release_id, name, "
            "display_name, namespace, status, generation, created_at, database_limit_bytes, "
            "disk_limit_bytes) "
            "VALUES (:id, 1, 1, :release, :name, :name, :name, 'ready', 1, now(), :limit, 5)"
        ),
        ids | {"limit": limit},
    )
    conn.execute(
        text(
            "INSERT INTO deployment_release (id, number, deployment_id, template_id, created_at) "
            "VALUES (:release, 1, :id, 1, now())"
        ),
        ids,
    )
    conn.execute(
        text(
            "INSERT INTO deployment_database (deployment_id, db_name, role_name, "
            "password_encrypted, key_id, created_at, size_bytes, measured_at, warned_threshold) "
            "VALUES (:id, :name, :name, 'x', 'k', now(), :size, "
            "CASE WHEN CAST(:size AS bigint) IS NULL THEN NULL ELSE timestamp '2027-01-01' END, :warned)"
        ),
        ids | {"size": size, "warned": warned},
    )


def test_sizes_emails_and_limits(schema):
    _run("upgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        conn.execute(
            text("INSERT INTO \"user\" (email, is_admin, created_at) VALUES ('a@b.c', false, now())")
        )
        conn.execute(text("INSERT INTO product (name, created_at) VALUES ('App', now())"))
        conn.execute(
            text("INSERT INTO product_template_version (product_id, chart_ref, chart_version, created_at) "
                "VALUES (1, 'oci://x/y', '1', now())")
        )
        _deployment(conn, "small", 100 * 1024**2, 85, 80)
        _deployment(conn, "ninety", 1000 * 1024**2, 95, 90)
        _deployment(conn, "full", 2 * GIB, 100, 100)
        _deployment(conn, "quiet", GIB, 5, None)
        _deployment(conn, "unmeasured", None, None, None)

    _run("upgrade", DEPLOYMENT_STORAGE, schema=schema)
    with _engine(schema).begin() as conn:
        rows = conn.execute(
            text(
                "SELECT d.name, s.kind, s.used_bytes, s.usable_bytes, s.notified_percent "
                "FROM deployment_storage s JOIN deployment d ON d.id = s.deployment_id"
            )
        )
        assert {tuple(row) for row in rows} == {
            ("small", "database", 85, None, 80),
            ("ninety", "database", 95, None, 80),
            ("full", "database", 100, None, 100),
            ("quiet", "database", 5, None, None),
        }
        limits = conn.execute(text("SELECT name, database_limit_bytes, disk_limit_bytes FROM deployment"))
        assert {row[0]: tuple(row[1:]) for row in limits} == {
            "small": (GIB, 5),
            "ninety": (GIB, 5),
            "full": (2 * GIB, 5),
            "quiet": (GIB, 5),
            "unmeasured": (None, 5),
        }
        kinds = conn.execute(
            text("SELECT kind, unsubscribable FROM notification_kind WHERE kind ~ '^(storage|database)'")
        )
        assert {tuple(row) for row in kinds} == {
            ("storage.limit_warning", False),
            ("storage.limit_reached", False),
            ("database.quota", False),
        }
        conn.execute(
            text(
                "INSERT INTO notification_outbox (kind, recipient_email, subject, body, reason) "
                "VALUES ('storage.limit_reached', 'a@b.c', 's', 'b', 'r')"
            )
        )

    _run("downgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        assert conn.execute(text("SELECT to_regclass('deployment_storage')")).scalar() is None
        assert conn.execute(text("SELECT count(*) FROM deployment_database")).scalar() == 5
