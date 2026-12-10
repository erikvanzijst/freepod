"""Migration coverage for the build cache volume pool."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.conftest import TEST_DATABASE_URL
from tests.test_migration_build_deployment import _user
from tests.test_migration_deployment_delegation import _deployment
from tests.test_migration_build_usage import _build, _columns
from tests.test_migration_namespace_unique import _upgrade

BEFORE = "513bb3867638"
CACHE = "7b2e4c9d1a60"
CACHE_COLUMNS = {"cache_slot", "cache_generation", "no_cache"}


@pytest.fixture
def migrated_schema():
    schema = f"mig_buildcache_{uuid4().hex[:8]}"
    admin = create_engine(TEST_DATABASE_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    try:
        _upgrade("upgrade", BEFORE, schema=schema)
        yield schema, create_engine(
            TEST_DATABASE_URL, connect_args={"options": f"-csearch_path={schema}"}
        )
    finally:
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def test_existing_builds_ran_on_no_volume_and_declined_nothing(migrated_schema):
    schema, engine = migrated_schema
    with engine.begin() as conn:
        build = _build(conn, _deployment(conn, _user(conn)), "succeeded")

    _upgrade("upgrade", CACHE, schema=schema)

    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT cache_slot, cache_generation, no_cache FROM build WHERE id = :id"),
            {"id": build},
        ).one()
        assert tuple(row) == (None, None, False)
        assert conn.execute(text("SELECT count(*) FROM build_cache_volume")).scalar_one() == 0


def test_two_running_builds_on_one_slot_violate_the_index(migrated_schema):
    schema, engine = migrated_schema
    _upgrade("upgrade", CACHE, schema=schema)
    with engine.begin() as conn:
        deployment = _deployment(conn, _user(conn))
        first, second = _build(conn, deployment, "running"), _build(conn, deployment, "running")
        conn.execute(text("UPDATE build SET cache_slot = 0 WHERE id = :id"), {"id": first})

    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("UPDATE build SET cache_slot = 0 WHERE id = :id"), {"id": second})

    with engine.begin() as conn:
        conn.execute(text("UPDATE build SET status = 'failed' WHERE id = :id"), {"id": first})
        conn.execute(text("UPDATE build SET cache_slot = 0 WHERE id = :id"), {"id": second})


def test_the_downgrade_round_trips(migrated_schema):
    schema, engine = migrated_schema
    with engine.begin() as conn:
        build = _build(conn, _deployment(conn, _user(conn)), "succeeded")

    _upgrade("upgrade", CACHE, schema=schema)
    with engine.begin() as conn:
        assert CACHE_COLUMNS <= _columns(conn, schema)

    _upgrade("downgrade", BEFORE, schema=schema)
    with engine.begin() as conn:
        assert not CACHE_COLUMNS & _columns(conn, schema)
        assert conn.execute(text("SELECT to_regclass('build_cache_volume')")).scalar_one() is None
        assert conn.execute(text("SELECT id FROM build")).scalar_one() == build

    _upgrade("upgrade", CACHE, schema=schema)
