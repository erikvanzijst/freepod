"""Migration coverage for ``deployment_delegation`` and ``user_ssh_key.delegate_id``:
a throwaway schema with a key registered before them, upgraded, exercised, then
downgraded."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.conftest import TEST_DATABASE_URL
from tests.test_migration_build_deployment import _deployment as _bare_deployment
from tests.test_migration_build_deployment import _user
from tests.test_migration_namespace_unique import _upgrade

BEFORE = "3c5e7a9b1d2f"
DELEGATION = "513bb3867638"


def _deployment(conn, user_id: int):
    return _bare_deployment(conn, user_id, display_name=f"app-{uuid4().hex[:6]}")


def _key(conn, user_id: int, **delegate) -> None:
    columns = ", delegate_id" if delegate else ""
    values = ", :delegate_id" if delegate else ""
    conn.execute(
        text(
            "INSERT INTO user_ssh_key (user_id, key_type, public_key, fingerprint, bits, scopes, "
            f"created_at{columns}) VALUES (:u, 'ssh-ed25519', 'ssh-ed25519 AAAA', :f, 256, '*', "
            f"now(){values})"
        ),
        {"u": user_id, "f": f"SHA256:{uuid4().hex}", **delegate},
    )


def _delegate(conn, delegate_id, deployment_id) -> None:
    conn.execute(
        text(
            "INSERT INTO deployment_delegation (delegate_id, deployment_id, created_at) "
            "VALUES (:g, :d, now())"
        ),
        {"g": delegate_id, "d": deployment_id},
    )


def _remove(conn, deployment_id) -> None:
    conn.execute(text("DELETE FROM deployment_release WHERE deployment_id = :d"), {"d": deployment_id})
    conn.execute(text("DELETE FROM deployment WHERE id = :d"), {"d": deployment_id})


@pytest.fixture
def schema():
    name = f"mig_delegation_{uuid4().hex[:8]}"
    admin = create_engine(TEST_DATABASE_URL)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{name}"'))
    try:
        _upgrade("upgrade", BEFORE, schema=name)
        yield name, create_engine(
            TEST_DATABASE_URL, connect_args={"options": f"-csearch_path={name}"}
        )
    finally:
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))


def test_existing_keys_have_no_delegate(schema):
    name, engine = schema
    with engine.begin() as conn:
        _key(conn, _user(conn))
    _upgrade("upgrade", DELEGATION, schema=name)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT delegate_id FROM user_ssh_key")).scalars().all() == [None]


def test_a_delegate_cannot_select_itself(schema):
    name, engine = schema
    _upgrade("upgrade", DELEGATION, schema=name)
    with engine.begin() as conn:
        studio = _deployment(conn, _user(conn))
    with pytest.raises(IntegrityError, match="ck_deployment_delegation_not_self"):
        with engine.begin() as conn:
            _delegate(conn, studio, studio)


def test_a_selection_holds_a_deployment_once(schema):
    name, engine = schema
    _upgrade("upgrade", DELEGATION, schema=name)
    with engine.begin() as conn:
        user = _user(conn)
        studio, app = _deployment(conn, user), _deployment(conn, user)
        _delegate(conn, studio, app)
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            _delegate(conn, studio, app)


def test_removing_a_deployment_row_takes_its_delegations_and_keys(schema):
    name, engine = schema
    _upgrade("upgrade", DELEGATION, schema=name)
    with engine.begin() as conn:
        user = _user(conn)
        studio, app, other = _deployment(conn, user), _deployment(conn, user), _deployment(conn, user)
        _delegate(conn, studio, app)
        _delegate(conn, other, studio)
        _key(conn, user, delegate_id=studio)
        _key(conn, user)
    with engine.begin() as conn:
        _remove(conn, studio)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM deployment_delegation")).scalar_one() == 0
        assert conn.execute(text("SELECT delegate_id FROM user_ssh_key")).scalars().all() == [None]


def test_round_trips(schema):
    name, engine = schema
    _upgrade("upgrade", DELEGATION, schema=name)
    with engine.begin() as conn:
        user = _user(conn)
        studio, app = _deployment(conn, user), _deployment(conn, user)
        _delegate(conn, studio, app)
        _key(conn, user, delegate_id=studio)
    _upgrade("downgrade", BEFORE, schema=name)
    with engine.begin() as conn:
        assert conn.execute(
            text("SELECT to_regclass('deployment_delegation') IS NULL")
        ).scalar_one()
        _key(conn, user)
    _upgrade("upgrade", DELEGATION, schema=name)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT delegate_id FROM user_ssh_key")).scalars().all() == [None, None]
