"""A delegate reaches only the deployments in its selection (`deployment-selection`)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlmodel import select

from app.models import DeploymentDelegationORM, DeploymentORM, ProductORM
from app.services import deployments as deployment_service
from tests.conftest import (
    auth_header,
    create_user,
    make_bare_deployment,
)
from tests.test_deployment_identity import _ready
from tests.test_route_scopes import _routes

pytestmark = pytest.mark.usefixtures("many_apps")

OWNER = "owner@example.com"
OTHER = "someone@example.com"
STUDIO_SCOPES = "deployments:write git:write"


def person(email: str = OWNER) -> dict[str, str]:
    return auth_header(email)


def through(delegate, *, scope: str = STUDIO_SCOPES, email: str = OWNER) -> dict[str, str]:
    """What the edge sends for a deployment credential's token."""
    return {
        **auth_header(email),
        "X-Freepod-Credential": "bearer",
        "X-Freepod-Scope": scope,
        "X-Freepod-Delegate": f"deployment:{delegate}",
    }


def grant(session, delegate, deployment) -> None:
    session.add(DeploymentDelegationORM(delegate_id=delegate, deployment_id=deployment))
    session.commit()


def selection(session, delegate) -> set[UUID]:
    return set(
        session.exec(
            select(DeploymentDelegationORM.deployment_id).where(
                DeploymentDelegationORM.delegate_id == delegate
            )
        ).all()
    )


@pytest.fixture
def account(client, db_session):
    """The owner, with a studio, an app in its selection and an app outside it."""
    owner = create_user(client, OWNER)["id"]
    studio, blog, nextcloud = (make_bare_deployment(db_session, owner).id for _ in range(3))
    grant(db_session, studio, blog)
    return owner, studio, blog, nextcloud


@pytest.fixture
def template(client, db_session):
    """A canonical template to create deployments from."""
    product_id = client.post("/api/products", json={"name": "app", "description": "app"}).json()["id"]
    db_session.get(ProductORM, product_id).own_identity = True
    db_session.commit()
    template_id = client.post(
        f"/api/products/{product_id}/templates",
        json={
            "chart_ref": "oci://example/chart",
            "chart_version": "1.0.0",
            "values_schema_json": {"type": "object", "additionalProperties": False, "properties": {}},
        },
    ).json()["id"]
    client.put(f"/api/products/{product_id}", json={"template_id": template_id})
    return template_id


def _create(client, owner, template, headers, name="blog"):
    template_id = template
    return client.post(
        f"/api/users/{owner}/deployments",
        json={"desired_template_id": template_id, "name": name},
        headers=headers,
    )


# -- The caller's delegate -------------------------------------------------


def test_a_request_without_a_delegate_is_a_persons(client, account):
    owner, studio, blog, nextcloud = account
    resp = client.get(f"/api/users/{owner}/deployments", headers=person())
    assert resp.status_code == 200
    assert {d["id"] for d in resp.json()} == {str(studio), str(blog), str(nextcloud)}


def test_a_live_delegate_is_admitted(client, account):
    owner, studio, blog, _ = account
    resp = client.get(f"/api/users/{owner}/deployments", headers=through(studio))
    assert resp.status_code == 200


@pytest.mark.parametrize(
    "value",
    [
        "",
        "deployment:",
        "deployment:*",
        "deployment:not-a-uuid",
        "token:42",
        "deployment",
    ],
)
def test_a_malformed_delegate_is_refused(client, account, value):
    owner = account[0]
    headers = {**through(uuid4()), "X-Freepod-Delegate": value}
    assert client.get(f"/api/users/{owner}/deployments", headers=headers).status_code == 403


def test_a_non_canonical_uuid_is_refused(client, account):
    owner, studio = account[0], account[1]
    headers = {**through(studio), "X-Freepod-Delegate": f"deployment:{str(studio).upper()}"}
    assert client.get(f"/api/users/{owner}/deployments", headers=headers).status_code == 403


def test_an_unknown_deployment_is_refused(client, account):
    owner = account[0]
    assert client.get(f"/api/users/{owner}/deployments", headers=through(uuid4())).status_code == 403


def test_another_accounts_deployment_is_refused(client, db_session, account):
    owner = account[0]
    theirs = make_bare_deployment(db_session, create_user(client, OTHER)["id"]).id
    assert client.get(f"/api/users/{owner}/deployments", headers=through(theirs)).status_code == 403


@pytest.mark.parametrize("status", ["deleting", "deleted"])
def test_a_studio_being_deleted_or_deleted_is_refused(client, db_session, account, status):
    owner, studio = account[0], account[1]
    db_session.get(DeploymentORM, studio).status = status
    db_session.commit()
    assert client.get(f"/api/users/{owner}/deployments", headers=through(studio)).status_code == 403
    assert client.get("/api/me", headers=through(studio)).status_code == 403
    assert client.get("/api/products", headers=through(studio)).status_code == 403


def test_a_studio_whose_deletion_failed_is_refused(client, db_session, account):
    owner, studio = account[0], account[1]
    deployment = db_session.get(DeploymentORM, studio)
    deployment.status = "error"
    deployment.deleted_at = datetime.now(UTC)
    db_session.commit()
    assert client.get(f"/api/users/{owner}/deployments", headers=through(studio)).status_code == 403
    assert client.get("/api/me", headers=through(studio)).status_code == 403


def test_a_studio_token_after_deletion_is_refused(client, account):
    owner, studio = account[0], account[1]
    assert client.delete(f"/api/users/{owner}/deployments/{studio}", headers=person()).status_code == 204
    assert client.get(f"/api/users/{owner}/deployments", headers=through(studio)).status_code == 403


# -- Routes that name a deployment -------------------------------------------

PARAMS = {
    "user_id": None,
    "deployment_id": None,
    "build_id": str(uuid4()),
    "number": "1",
    "phase": "runtime",
    "key": "KEY",
    "entry_id": "1",
    "target_id": str(uuid4()),
}


def _deployment_routes():
    return [
        (method, route.path)
        for route in _routes()
        if "{deployment_id}" in route.path
        for method in sorted(route.methods)
    ]


def _url(path: str, owner, deployment) -> str:
    values = {**PARAMS, "user_id": owner, "deployment_id": deployment}
    return "/api" + path.format(**values)


@pytest.mark.parametrize(("method", "path"), _deployment_routes())
def test_every_route_hides_an_unselected_deployment(client, account, method, path):
    owner, studio, _, nextcloud = account
    resp = client.request(method, _url(path, owner, nextcloud), headers=through(studio), json={})
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Deployment not found"


@pytest.mark.parametrize(("method", "path"), _deployment_routes())
def test_every_route_hides_the_delegates_own_deployment(client, account, method, path):
    owner, studio = account[0], account[1]
    resp = client.request(method, _url(path, owner, studio), headers=through(studio), json={})
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Deployment not found"


def test_the_route_walk_covers_every_area():
    paths = {path for _, path in _deployment_routes()}
    for area in ("builds", "vars", "log", "access", "source", "stop", "releases", "delegation"):
        assert any(f"/{area}" in p for p in paths), area


@pytest.mark.parametrize(
    "suffix",
    ["", "/releases", "/releases/1", "/builds", "/vars/runtime", "/access"],
)
def test_a_delegate_reads_a_selected_deployment(client, account, suffix):
    owner, studio, blog, _ = account
    resp = client.get(f"/api/users/{owner}/deployments/{blog}{suffix}", headers=through(studio))
    assert resp.status_code == 200, resp.text


def test_a_selected_deployments_source_is_answered(client, account):
    owner, studio, blog, _ = account
    resp = client.get(f"/api/users/{owner}/deployments/{blog}/source", headers=through(studio))
    assert resp.status_code == 404
    assert resp.json().get("code") == "source_not_linked"


def test_a_delegate_updates_a_selected_deployment(client, db_session, account):
    owner, studio, blog, _ = account
    db_session.get(DeploymentORM, blog).desired_template.product.own_identity = True
    db_session.commit()
    resp = client.put(
        f"/api/users/{owner}/deployments/{blog}", json={"name": "renamed"}, headers=through(studio)
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "renamed"


def test_a_delegate_stops_a_selected_deployment(client, account):
    owner, studio, blog, _ = account
    resp = client.post(f"/api/users/{owner}/deployments/{blog}/stop", headers=through(studio))
    assert resp.status_code != 404, resp.text


def test_scopes_still_apply_within_the_selection(client, account):
    owner, studio, blog, _ = account
    resp = client.post(
        f"/api/users/{owner}/deployments/{blog}/stop",
        headers=through(studio, scope="deployments:read"),
    )
    assert resp.status_code == 403
    assert "deployments:write" in resp.json()["detail"]


def test_a_person_reaches_every_deployment(client, account):
    owner, studio, blog, nextcloud = account
    for deployment in (studio, blog, nextcloud):
        resp = client.get(f"/api/users/{owner}/deployments/{deployment}", headers=person())
        assert resp.status_code == 200


# -- Listing and creation ----------------------------------------------------


def test_a_delegates_listing_holds_only_its_selection(client, account):
    owner, studio, blog, _ = account
    resp = client.get(f"/api/users/{owner}/deployments", headers=through(studio))
    assert [d["id"] for d in resp.json()] == [str(blog)]


def test_the_admin_listing_applies_the_selection(db_session, account):
    owner, studio, blog, _ = account
    assert [d.id for d in deployment_service.list_deployments(db_session, delegate_id=studio)] == [blog]


def test_what_a_delegate_creates_joins_its_selection(client, db_session, account, template):
    owner, studio = account[0], account[1]
    resp = _create(client, owner, template, through(studio), name="made-by-studio")
    assert resp.status_code == 201, resp.text
    created = UUID(resp.json()["deployment"]["id"])
    assert created in selection(db_session, studio)

    _ready(db_session, created)
    url = f"/api/users/{owner}/deployments/{created}"
    assert client.get(url, headers=through(studio)).status_code == 200
    listed = client.get(f"/api/users/{owner}/deployments", headers=through(studio)).json()
    assert str(created) in {d["id"] for d in listed}
    assert client.delete(url, headers=through(studio)).status_code == 204
    assert db_session.get(DeploymentORM, created).status == "deleting"


def test_what_a_person_creates_joins_no_selection(client, db_session, account, template):
    owner, studio, blog, _ = account
    resp = _create(client, owner, template, person(), name="made-by-owner")
    assert resp.status_code == 201, resp.text
    assert selection(db_session, studio) == {blog}
    assert len(db_session.exec(select(DeploymentDelegationORM)).all()) == 1


def test_a_new_studio_has_an_empty_selection(client, db_session, account, template):
    owner = account[0]
    created = UUID(_create(client, owner, template, person(), name="studio-2").json()["deployment"]["id"])
    assert selection(db_session, created) == set()


# -- The hostname check --------------------------------------------------------


def test_the_hostname_check_hides_an_unselected_deployment(client, account):
    owner, studio, _, nextcloud = account
    resp = client.get(f"/api/hostnames/photos?deployment={nextcloud}", headers=through(studio))
    assert resp.status_code == 404


def test_the_hostname_check_hides_the_delegates_own_deployment(client, account):
    owner, studio = account[0], account[1]
    resp = client.get(f"/api/hostnames/photos?deployment={studio}", headers=through(studio))
    assert resp.status_code == 404


def test_the_hostname_check_answers_for_a_selected_deployment(client, account):
    owner, studio, blog, _ = account
    resp = client.get(f"/api/hostnames/photos?deployment={blog}", headers=through(studio))
    assert resp.status_code == 200, resp.text


# -- Deletion ------------------------------------------------------------------


def _mark_deleted(session, deployment) -> None:
    session.get(DeploymentORM, deployment).status = "deleted"
    session.commit()


def test_a_delegate_follows_the_deletion_of_a_selected_app(client, db_session, account):
    owner, studio, blog, _ = account
    url = f"/api/users/{owner}/deployments/{blog}"
    assert client.delete(url, headers=through(studio)).status_code == 204

    assert selection(db_session, studio) == {blog}
    resp = client.get(url, headers=through(studio))
    assert resp.status_code == 200
    assert resp.json()["status"] == "deleting"
    listed = client.get(f"/api/users/{owner}/deployments", headers=through(studio)).json()
    assert [d["id"] for d in listed] == [str(blog)]

    _mark_deleted(db_session, blog)
    assert client.get(url, headers=through(studio)).status_code == 404
    assert client.get(f"/api/users/{owner}/deployments", headers=through(studio)).json() == []


def test_a_deleted_app_is_not_listed_in_the_selection(client, db_session, account):
    owner, studio, blog, _ = account
    assert client.delete(f"/api/users/{owner}/deployments/{blog}", headers=person()).status_code == 204
    assert client.get(_delegation(owner, studio), headers=person()).json() == {"deployments": [str(blog)]}
    _mark_deleted(db_session, blog)
    assert client.get(_delegation(owner, studio), headers=person()).json() == {"deployments": []}


def test_deleting_a_studio_empties_its_selection_and_removes_its_keys(client, db_session, account):
    from app.models import SshKeyORM
    from app.services import ssh_keys

    owner, studio, blog, nextcloud = account
    grant(db_session, nextcloud, studio)
    ssh_keys.add_key(db_session, user_id=owner, public_key=_pub(), scopes="*")
    ssh_keys.add_key(db_session, user_id=owner, public_key=_pub(), scopes=STUDIO_SCOPES, delegate_id=studio)

    assert client.delete(f"/api/users/{owner}/deployments/{studio}", headers=person()).status_code == 204

    assert selection(db_session, studio) == set()
    assert selection(db_session, nextcloud) == {studio}
    assert [k.delegate_id for k in db_session.exec(select(SshKeyORM)).all()] == [None]


def _pub() -> str:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return (
        Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
        .decode()
    )


# -- The owner's endpoints -----------------------------------------------------


def _delegation(owner, delegate, target=None) -> str:
    base = f"/api/users/{owner}/deployments/{delegate}/delegation"
    return base if target is None else f"{base}/{target}"


def test_the_owner_reads_a_selection(client, account):
    owner, studio, blog, _ = account
    resp = client.get(_delegation(owner, studio), headers=person())
    assert resp.status_code == 200
    assert resp.json() == {"deployments": [str(blog)]}


def test_the_owner_hands_an_app_to_the_studio_effective_on_the_next_request(client, account):
    owner, studio, _, nextcloud = account
    url = f"/api/users/{owner}/deployments/{nextcloud}"
    assert client.get(url, headers=through(studio)).status_code == 404
    assert client.put(_delegation(owner, studio, nextcloud), headers=person()).status_code == 204
    assert client.get(url, headers=through(studio)).status_code == 200


def test_the_owner_takes_it_back(client, account):
    owner, studio, blog, _ = account
    assert client.delete(_delegation(owner, studio, blog), headers=person()).status_code == 204
    assert client.get(f"/api/users/{owner}/deployments/{blog}", headers=through(studio)).status_code == 404


def test_adding_twice_holds_it_once(client, db_session, account):
    owner, studio, _, nextcloud = account
    for _ in range(2):
        assert client.put(_delegation(owner, studio, nextcloud), headers=person()).status_code == 204
    rows = db_session.exec(
        select(DeploymentDelegationORM).where(DeploymentDelegationORM.deployment_id == nextcloud)
    ).all()
    assert len(rows) == 1


@pytest.mark.parametrize("status", [None, "deleting", "deleted"])
def test_removing_is_204_whatever_the_target(client, db_session, account, status):
    owner, studio, _, nextcloud = account
    if status is not None:
        db_session.get(DeploymentORM, nextcloud).status = status
        db_session.commit()
    assert client.delete(_delegation(owner, studio, nextcloud), headers=person()).status_code == 204
    assert client.delete(_delegation(owner, studio, uuid4()), headers=person()).status_code == 204


def test_the_studio_itself_is_refused_with_422(client, account):
    owner, studio = account[0], account[1]
    resp = client.put(_delegation(owner, studio, studio), headers=person())
    assert resp.status_code == 422
    assert resp.json()["code"] == "self_delegation"


def test_a_missing_target_is_404(client, account):
    owner, studio = account[0], account[1]
    assert client.put(_delegation(owner, studio, uuid4()), headers=person()).status_code == 404


def test_another_accounts_target_is_404(client, db_session, account):
    owner, studio = account[0], account[1]
    theirs = make_bare_deployment(db_session, create_user(client, OTHER)["id"]).id
    assert client.put(_delegation(owner, studio, theirs), headers=person()).status_code == 404
    assert selection(db_session, studio) == {account[2]}


@pytest.mark.parametrize("status", ["deleting", "deleted"])
def test_a_target_being_deleted_is_404(client, db_session, account, status):
    owner, studio, _, nextcloud = account
    db_session.get(DeploymentORM, nextcloud).status = status
    db_session.commit()
    assert client.put(_delegation(owner, studio, nextcloud), headers=person()).status_code == 404


def test_a_studio_being_deleted_gains_nothing(client, db_session, account):
    owner, studio, _, nextcloud = account
    assert client.delete(f"/api/users/{owner}/deployments/{studio}", headers=person()).status_code == 204
    assert client.put(_delegation(owner, studio, nextcloud), headers=person()).status_code == 404
    assert selection(db_session, studio) == set()
    resp = client.get(_delegation(owner, studio), headers=person())
    assert resp.status_code == 200
    assert resp.json() == {"deployments": []}


def test_an_unknown_delegate_is_404(client, account):
    owner = account[0]
    assert client.get(_delegation(owner, uuid4()), headers=person()).status_code == 404
    assert client.delete(_delegation(owner, uuid4(), uuid4()), headers=person()).status_code == 404


def test_another_accounts_selection_is_refused(client, db_session, account):
    owner, studio = account[0], account[1]
    create_user(client, OTHER)
    assert client.get(_delegation(owner, studio), headers=person(OTHER)).status_code == 403


def test_a_studio_cannot_widen_its_own_selection(client, db_session, account):
    owner, studio, blog, nextcloud = account
    assert client.put(_delegation(owner, studio, nextcloud), headers=through(studio)).status_code == 404
    assert client.get(_delegation(owner, studio), headers=through(studio)).status_code == 404
    assert selection(db_session, studio) == {blog}


def test_a_studio_cannot_widen_a_studio_it_created(client, db_session, account, template):
    owner, studio, blog, nextcloud = account
    resp = _create(client, owner, template, through(studio), name="studio-b")
    studio_b = UUID(resp.json()["deployment"]["id"])

    for request in (
        lambda: client.put(_delegation(owner, studio_b, nextcloud), headers=through(studio)),
        lambda: client.delete(_delegation(owner, studio_b, nextcloud), headers=through(studio)),
        lambda: client.get(_delegation(owner, studio_b), headers=through(studio)),
    ):
        resp = request()
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == "delegate_refused"
    assert selection(db_session, studio_b) == set()
