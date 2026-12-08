"""`caelus delegation` parity with the owner's delegation endpoints
(`deployment-selection`)."""

from __future__ import annotations

from uuid import uuid4

import pytest
import yaml
from sqlmodel import Session, select

from app.db import get_engine
from app.models import DeploymentDelegationORM, DeploymentORM, UserORM
from tests.conftest import auth_header, create_user, make_bare_deployment
from tests.test_deployment_api_scopes import STUDIO, with_grant


def _make_user(email: str, is_admin: bool = False) -> int:
    with Session(get_engine()) as session:
        user = UserORM(email=email, is_admin=is_admin)
        session.add(user)
        session.commit()
        session.refresh(user)
        return user.id


def _deployment(user_id: int, status: str = "ready"):
    with Session(get_engine()) as session:
        return make_bare_deployment(session, user_id, status=status).id


def _selection(delegate) -> set:
    with Session(get_engine()) as session:
        return set(
            session.exec(
                select(DeploymentDelegationORM.deployment_id).where(
                    DeploymentDelegationORM.delegate_id == delegate
                )
            ).all()
        )


@pytest.fixture
def account(cli_runner):
    owner = _make_user("owner@example.com")
    return owner, _deployment(owner), _deployment(owner)


def run(cli_runner, *args, email="owner@example.com"):
    runner, app = cli_runner
    return runner.invoke(app, ["--as-user", email, "delegation", *map(str, args)])


def test_add_then_list(cli_runner, account):
    _, studio, app_id = account
    result = run(cli_runner, "add", studio, app_id)
    assert result.exit_code == 0, result.output
    listed = yaml.safe_load(run(cli_runner, "list", studio).output)
    assert listed == {"deployments": [str(app_id)]}


def test_adding_twice_holds_it_once(cli_runner, account):
    _, studio, app_id = account
    for _ in range(2):
        assert run(cli_runner, "add", studio, app_id).exit_code == 0
    assert _selection(studio) == {app_id}


def test_rm_takes_it_back_and_is_idempotent(cli_runner, account):
    _, studio, app_id = account
    run(cli_runner, "add", studio, app_id)
    for _ in range(2):
        result = run(cli_runner, "rm", studio, app_id)
        assert result.exit_code == 0, result.output
    assert _selection(studio) == set()


def test_self_delegation_is_refused(cli_runner, account):
    _, studio, _ = account
    result = run(cli_runner, "add", studio, studio)
    assert result.exit_code == 1
    assert "own deployment" in result.output
    assert _selection(studio) == set()


def test_a_target_being_deleted_is_refused(cli_runner, account):
    owner, studio, _ = account
    deleting = _deployment(owner, status="deleting")
    result = run(cli_runner, "add", studio, deleting)
    assert result.exit_code == 1
    assert "not found" in result.output


def test_another_accounts_deployment_is_not_found(cli_runner, account):
    _, studio, _ = account
    theirs = _deployment(_make_user("someone@example.com"))
    assert run(cli_runner, "add", studio, theirs).exit_code == 1
    assert run(cli_runner, "list", theirs).exit_code == 1
    assert _selection(studio) == set()


def test_an_operator_acts_on_any_account(cli_runner, account):
    _, studio, app_id = account
    _make_user("root@example.com", is_admin=True)
    result = run(cli_runner, "add", studio, app_id, email="root@example.com")
    assert result.exit_code == 0, result.output
    assert _selection(studio) == {app_id}


def test_list_skips_a_deleted_deployment(cli_runner, account):
    _, studio, app_id = account
    run(cli_runner, "add", studio, app_id)
    with Session(get_engine()) as session:
        session.get(DeploymentORM, app_id).status = "deleted"
        session.commit()
    assert yaml.safe_load(run(cli_runner, "list", studio).output) == {"deployments": []}


def test_an_unknown_delegate_is_not_found(cli_runner, account):
    assert run(cli_runner, "list", uuid4()).exit_code == 1


def test_list_without_a_delegate_matches_the_route(client, cli_runner, db_session):
    owner = create_user(client, "delegates@example.com")["id"]
    studio = with_grant(db_session, make_bare_deployment(db_session, owner), STUDIO).id
    blog = _deployment(owner)
    assert run(cli_runner, "add", studio, blog, email="delegates@example.com").exit_code == 0
    route = client.get(f"/api/users/{owner}/delegations", headers=auth_header("delegates@example.com")).json()
    result = run(cli_runner, "list", email="delegates@example.com")
    assert result.exit_code == 0, result.output
    assert yaml.safe_load(result.output) == route
    assert route == {"delegates": [{"deployment_id": str(studio), "deployments": [str(blog)]}]}
    assert yaml.safe_load(run(cli_runner, "list", studio, email="delegates@example.com").output) == {
        "deployments": [str(blog)]
    }
