"""Migration coverage for product.own_identity: only Custom's apps keep a description
and icon of their own, and every app keeps its name."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy import text

from tests.test_migration_usage_ledger import _engine, _run, schema  # noqa: F401

PREVIOUS = "a7d3f1c9e5b2"
OWN_IDENTITY = "d4b8e2f6a1c7"


def _deployment(conn, name: str, template_id: int) -> None:
    ids = {"id": uuid4(), "release": uuid4(), "name": name, "template": template_id}
    conn.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    conn.execute(
        text(
            "INSERT INTO deployment (id, user_id, desired_template_id, desired_release_id, name, "
            "display_name, description, rel_icon_path, icon_source_sha256, namespace, status, "
            "generation, created_at) VALUES (:id, 1, :template, :release, :name, :name, 'Mine', "
            "'icons/mine.png', 'abc', :name, 'ready', 1, now())"
        ),
        ids,
    )
    conn.execute(
        text(
            "INSERT INTO deployment_release (id, number, deployment_id, template_id, created_at) "
            "VALUES (:release, 1, :id, :template, now())"
        ),
        ids,
    )


def test_only_custom_apps_keep_their_description_and_icon(schema):
    _run("upgrade", PREVIOUS, schema=schema)
    with _engine(schema).begin() as conn:
        conn.execute(
            text("INSERT INTO \"user\" (email, is_admin, created_at) VALUES ('a@b.c', false, now())")
        )
        for product_id, slug in enumerate(("custom", "nextcloud", None), start=1):
            conn.execute(
                text("INSERT INTO product (name, slug, created_at) VALUES (:name, :slug, now())"),
                {"name": slug or "Uncurated", "slug": slug},
            )
            conn.execute(
                text(
                    "INSERT INTO product_template_version (product_id, chart_ref, chart_version, "
                    "created_at) VALUES (:id, 'oci://x/y', '1', now())"
                ),
                {"id": product_id},
            )
        for template_id, name in enumerate(("arkanoid", "photos", "other"), start=1):
            _deployment(conn, name, template_id)

    _run("upgrade", OWN_IDENTITY, schema=schema)
    with _engine(schema).begin() as conn:
        rows = conn.execute(
            text("SELECT display_name, description, rel_icon_path, icon_source_sha256 FROM deployment")
        )
        assert {tuple(row) for row in rows} == {
            ("arkanoid", "Mine", "icons/mine.png", "abc"),
            ("photos", None, None, None),
            ("other", None, None, None),
        }
    _run("downgrade", PREVIOUS, schema=schema)
