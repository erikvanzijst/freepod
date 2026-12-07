"""Migration coverage for ``user_ssh_key.scopes``: a throwaway schema with a
key registered before the column, upgraded, exercised, then downgraded."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from tests.conftest import TEST_DATABASE_URL
from tests.test_migration_build_deployment import _user
from tests.test_migration_namespace_unique import _upgrade

BEFORE = "47859c4894af"
SCOPES = "3c5e7a9b1d2f"


def _key(conn, user_id: int, **scopes) -> None:
    columns = ", scopes" if scopes else ""
    values = ", :scopes" if scopes else ""
    conn.execute(
        text(
            "INSERT INTO user_ssh_key (user_id, key_type, public_key, fingerprint, bits, created_at"
            f"{columns}) VALUES (:u, 'ssh-ed25519', 'ssh-ed25519 AAAA', :f, 256, now(){values})"
        ),
        {"u": user_id, "f": f"SHA256:{uuid4().hex}", **scopes},
    )


@pytest.fixture
def schema():
    name = f"mig_keyscopes_{uuid4().hex[:8]}"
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


def test_existing_keys_read_star(schema):
    name, engine = schema
    with engine.begin() as conn:
        _key(conn, _user(conn))
    _upgrade("upgrade", SCOPES, schema=name)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT scopes FROM user_ssh_key")).scalars().all() == ["*"]


def test_a_key_without_scopes_is_refused(schema):
    name, engine = schema
    _upgrade("upgrade", SCOPES, schema=name)
    with engine.begin() as conn:
        user = _user(conn)
        _key(conn, user, scopes="deployments:write git:write")
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            _key(conn, user)


def test_round_trips(schema):
    name, engine = schema
    _upgrade("upgrade", SCOPES, schema=name)
    with engine.begin() as conn:
        _key(conn, _user(conn), scopes="deployments:write git:write")
    _upgrade("downgrade", BEFORE, schema=name)
    with engine.begin() as conn:
        _key(conn, _user(conn))
    _upgrade("upgrade", SCOPES, schema=name)
    with engine.begin() as conn:
        assert conn.execute(text("SELECT scopes FROM user_ssh_key")).scalars().all() == ["*", "*"]
