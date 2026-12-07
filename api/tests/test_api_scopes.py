"""The caller's scopes, route declarations and the effective administrator
(`api-scopes`, `authorization-guards`)."""

import ast
import inspect
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from starlette.testclient import TestClient

from app.db import get_session
from app.deps import acts_as_admin, get_current_user, require_admin, require_self
from app.main import app
from app.models import ProductORM, ProductTemplateVersionORM, UserORM
from app.scopes import DECLARATION, KNOWN, Scopes, refusal, requires
from tests.conftest import (
    CURRENT_TOS_VERSION,
    auth_header,
    create_free_plan_template,
    handle_for,
    make_deployment_with_release,
    subject_for,
)

OWNER = "owner@example.com"
ADMIN = "boss@example.com"
OTHER = "someone@example.com"


def scoped(email: str, scope: str | None) -> dict[str, str]:
    headers = auth_header(email)
    if scope is None:
        del headers["X-Freepod-Scope"]
    else:
        headers["X-Freepod-Scope"] = scope
    return headers


# ── Parsing ───────────────────────────────────────────────────────────


def test_star_is_unrestricted():
    scopes = Scopes.parse("*")
    assert scopes.unrestricted
    assert all(scopes.holds(n) for n in KNOWN)


@pytest.mark.parametrize("header", [None, "", "   "])
def test_missing_or_empty_is_no_scopes(header):
    scopes = Scopes.parse(header)
    assert not scopes.unrestricted
    assert scopes.names == frozenset()


def test_unknown_names_are_ignored():
    assert Scopes.parse("deployments:write billing:read deployments:custom:write").names == {
        "deployments:write",
        "deployments:read",
    }


def test_write_implies_read_within_its_area():
    assert Scopes.parse("git:write account:read admin").names == {
        "git:write",
        "git:read",
        "account:read",
        "admin",
    }


def test_star_inside_a_list_is_not_unrestricted():
    scopes = Scopes.parse("git:read *")
    assert not scopes.unrestricted
    assert scopes.names == {"git:read"}


def test_a_declaration_is_a_conjunction_of_alternatives():
    declaration = requires(("account:write", "admin"), ("git:write",))[DECLARATION]
    assert Scopes.parse("admin git:write").missing(declaration) == []
    assert Scopes.parse("account:write").missing(declaration) == [["git:write"]]
    assert Scopes.parse("git:write").missing(declaration) == [["account:write", "admin"]]
    assert Scopes.parse("").missing(requires()[DECLARATION]) == []


def test_a_refusal_names_every_alternative():
    assert refusal([["account:write", "admin"], ["git:write"]]).detail == (
        "This credential lacks the 'account:write' or 'admin' scope and the 'git:write' scope"
    )


# ── Enforcement in get_current_user ───────────────────────────────────


@pytest.fixture
def api(db_session):
    app.dependency_overrides[get_session] = lambda: (yield db_session)
    owner = UserORM(
        email=OWNER,
        keycloak_subject=subject_for(OWNER),
        handle=handle_for(OWNER),
        tos_accepted_version=CURRENT_TOS_VERSION,
    )
    admin = UserORM(
        email=ADMIN,
        keycloak_subject=subject_for(ADMIN),
        is_admin=True,
        handle=handle_for(ADMIN),
        tos_accepted_version=CURRENT_TOS_VERSION,
    )
    db_session.add_all([owner, admin])
    db_session.commit()
    with TestClient(app) as client:
        yield client, owner, admin
    app.dependency_overrides.clear()


def test_a_declared_route_admits_a_caller_holding_its_scope(api):
    client, owner, _ = api
    resp = client.get(f"/api/users/{owner.id}", headers=scoped(OWNER, "account:read"))
    assert resp.status_code == 200


def test_a_declared_route_refuses_without_its_scope(api):
    client, owner, _ = api
    resp = client.get(f"/api/users/{owner.id}", headers=scoped(OWNER, "git:read"))
    assert resp.status_code == 403
    assert resp.json() == {"detail": "This credential lacks the 'account:read' scope"}
    assert "www-authenticate" not in resp.headers


def test_listing_deployments_without_a_deployment_scope(api):
    client, owner, _ = api
    resp = client.get(f"/api/users/{owner.id}/deployments", headers=scoped(OWNER, "git:write"))
    assert resp.status_code == 403
    assert resp.json()["detail"] == "This credential lacks the 'deployments:read' scope"


def test_deleting_the_account_without_account_write(api):
    client, owner, _ = api
    resp = client.delete(f"/api/users/{owner.id}", headers=scoped(OWNER, "account:read"))
    assert resp.status_code == 403
    assert "account:write" in resp.json()["detail"]
    assert "www-authenticate" not in resp.headers


def test_a_missing_header_opens_only_routes_needing_no_scope(api):
    client, owner, _ = api
    assert client.get("/api/me", headers=scoped(OWNER, None)).status_code == 200
    assert client.get(f"/api/users/{owner.id}", headers=scoped(OWNER, None)).status_code == 403


@pytest.mark.parametrize("path", ["/api/me", "/api/me/handle", "/api/me/tos-acceptance"])
def test_identity_reads_need_no_scope(api, path):
    client, _, _ = api
    assert client.get(path, headers=scoped(OWNER, "git:read")).status_code == 200


def test_accepting_terms_needs_account_write(api):
    client, _, _ = api
    resp = client.post(
        "/api/me/tos-acceptance",
        json={"version": CURRENT_TOS_VERSION},
        headers=scoped(OWNER, "deployments:write"),
    )
    assert resp.status_code == 403
    assert "'account:write'" in resp.json()["detail"]


def test_usage_with_account_read(api):
    client, owner, _ = api
    resp = client.get(f"/api/users/{owner.id}/usage", headers=scoped(OWNER, "account:read"))
    assert resp.status_code == 200


def test_write_includes_read(api):
    client, owner, _ = api
    resp = client.get(f"/api/users/{owner.id}/git", headers=scoped(OWNER, "git:write"))
    assert resp.status_code == 200


def test_read_does_not_include_write(api):
    client, owner, _ = api
    resp = client.post(
        f"/api/users/{owner.id}/git/github/repositories",
        json={"name": "x"},
        headers=scoped(OWNER, "git:read"),
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "This credential lacks the 'git:write' scope"


def test_disconnecting_github_needs_account_write(api):
    client, owner, _ = api
    resp = client.delete(f"/api/users/{owner.id}/git/github", headers=scoped(OWNER, "git:write"))
    assert resp.status_code == 403
    assert "'account:write'" in resp.json()["detail"]


def test_browsing_the_catalog_with_a_narrow_token(api, db_session):
    client, _, _ = api
    assert client.get("/api/products", headers=scoped(OWNER, "git:read")).status_code == 200


@pytest.fixture
def bare_app(db_session):
    """An app with one route that resolves a caller and declares nothing, and
    one that declares a scope: what a forgotten declaration does."""
    bare = FastAPI()

    @bare.get("/undeclared")
    def undeclared(user: UserORM = Depends(get_current_user)):
        return {"id": user.id}

    @bare.get("/declared", openapi_extra=requires(("git:read",)))
    def declared(user: UserORM = Depends(get_current_user)):
        return {"id": user.id}

    bare.dependency_overrides[get_session] = lambda: (yield db_session)
    with TestClient(bare) as client:
        yield client


def test_an_undeclared_route_admits_only_unrestricted_callers(bare_app):
    every_name = " ".join(sorted(KNOWN))
    resp = bare_app.get("/undeclared", headers=scoped(OWNER, every_name))
    assert resp.status_code == 403
    assert "www-authenticate" not in resp.headers
    assert bare_app.get("/undeclared", headers=scoped(OWNER, "*")).status_code == 200
    assert bare_app.get("/declared", headers=scoped(OWNER, "git:read")).status_code == 200


def test_declarations_are_published_in_openapi():
    operations = app.openapi()["paths"]
    assert operations["/api/users/{user_id}/deployments/{deployment_id}/stop"]["post"][
        DECLARATION
    ] == [["deployments:write"]]
    assert operations["/api/me"]["get"][DECLARATION] == []
    assert operations["/api/users/{user_id}/deployments/{deployment_id}/source"]["put"][
        DECLARATION
    ] == [["deployments:write"], ["git:write"]]


# ── The effective administrator ───────────────────────────────────────


@pytest.fixture
def owners_deployment(api, db_session):
    _, owner, _ = api
    product = ProductORM(name="Nextcloud", slug="nextcloud")
    db_session.add(product)
    db_session.flush()
    template = ProductTemplateVersionORM(
        product_id=product.id, chart_ref="oci://example/nc", chart_version="1.0.0"
    )
    db_session.add(template)
    db_session.flush()
    deployment = make_deployment_with_release(
        db_session,
        user_id=owner.id,
        desired_template_id=template.id,
        name="nc",
        namespace="ns-nc",
        status="ready",
    )
    db_session.commit()
    return deployment


@pytest.mark.parametrize(
    "scope,status",
    [
        ("*", 200),
        ("admin deployments:read", 200),
        ("deployments:write", 403),
        ("admin", 403),
    ],
)
def test_an_administrator_reads_another_accounts_deployment(api, owners_deployment, scope, status):
    client, owner, _ = api
    resp = client.get(
        f"/api/users/{owner.id}/deployments/{owners_deployment.id}",
        headers=scoped(ADMIN, scope),
    )
    assert resp.status_code == status


def test_admin_alone_names_the_deployment_read_scopes(api, owners_deployment):
    client, owner, _ = api
    resp = client.get(
        f"/api/users/{owner.id}/deployments/{owners_deployment.id}",
        headers=scoped(ADMIN, "admin"),
    )
    assert "'deployments:read'" in resp.json()["detail"]


@pytest.mark.parametrize(
    "scope,status", [("*", 200), ("admin", 200), ("deployments:write", 403), ("", 403)]
)
def test_admin_routes_need_the_admin_scope(api, scope, status):
    client, _, _ = api
    assert client.get("/api/users", headers=scoped(ADMIN, scope)).status_code == status


@pytest.mark.parametrize(
    "scope,is_admin",
    [("*", True), ("admin", True), ("admin deployments:read", True), ("deployments:write", False)],
)
def test_me_reports_the_effective_administrator(api, db_session, scope, is_admin):
    client, _, admin = api
    assert client.get("/api/me", headers=scoped(ADMIN, scope)).json()["is_admin"] is is_admin
    db_session.refresh(admin)
    assert admin.is_admin is True


def test_hidden_products_need_the_admin_scope(api, db_session):
    client, _, _ = api
    db_session.add(ProductORM(name="Secret", hidden=True))
    db_session.commit()

    def names(scope):
        return {p["name"] for p in client.get("/api/products", headers=scoped(ADMIN, scope)).json()}

    assert "Secret" in names("*")
    assert "Secret" not in names("deployments:write")


def test_the_helper_never_writes_the_account(api, db_session):
    _, _, admin = api

    class Request:
        class state:
            scopes = Scopes.parse("deployments:write")

    assert acts_as_admin(Request, admin) is False
    assert admin.is_admin is True
    assert admin not in db_session.dirty


def test_require_guards_go_through_the_helper():
    for guard in (require_admin, require_self):
        source = inspect.getsource(guard)
        assert "acts_as_admin" in source and ".is_admin" not in source


def test_routers_read_is_admin_only_through_the_helper():
    routers = Path(__file__).resolve().parents[1] / "app" / "api"
    offenders = []
    for path in sorted(routers.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "is_admin"
                and isinstance(node.ctx, ast.Load)
            ):
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == [], f"read is_admin through deps.acts_as_admin: {offenders}"


# ── Deployment scopes ───────────────────────────────────────────────


def _on(client, owner, deployment, method, suffix, scope, json=None):
    path = f"/api/users/{owner.id}/deployments/{deployment.id}{suffix}"
    return client.request(method, path, json=json, headers=scoped(OWNER, scope))


def test_a_read_only_caller_reads_a_deployment_releases_and_builds(api, owners_deployment):
    client, owner, _ = api
    for suffix in ("", "/releases", "/builds"):
        resp = _on(client, owner, owners_deployment, "GET", suffix, "deployments:read")
        assert resp.status_code == 200, suffix


def test_a_read_only_caller_cannot_stop_an_app(api, owners_deployment, db_session):
    client, owner, _ = api
    resp = _on(client, owner, owners_deployment, "POST", "/stop", "deployments:read")
    assert resp.status_code == 403
    assert resp.json() == {"detail": "This credential lacks the 'deployments:write' scope"}
    db_session.refresh(owners_deployment)
    assert owners_deployment.status == "ready"


@pytest.mark.parametrize("suffix", ["/log", "/database", "/vars/runtime", "/access"])
def test_secret_bearing_reads_need_write(api, owners_deployment, suffix):
    client, owner, _ = api
    resp = _on(client, owner, owners_deployment, "GET", suffix, "deployments:read")
    assert resp.status_code == 403
    assert resp.json()["detail"] == "This credential lacks the 'deployments:write' scope"


def test_linking_a_repository_needs_git_write(api, owners_deployment):
    client, owner, _ = api
    resp = _on(client, owner, owners_deployment, "PUT", "/source", "deployments:write", json={})
    assert resp.status_code == 403
    assert resp.json() == {"detail": "This credential lacks the 'git:write' scope"}
    resp = _on(
        client, owner, owners_deployment, "PUT", "/source", "deployments:write git:write", json={}
    )
    assert resp.status_code == 422


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_reading_and_unlinking_a_source_need_only_the_deployment_scope(
    api, owners_deployment, method
):
    client, owner, _ = api
    resp = _on(client, owner, owners_deployment, method, "/source", "deployments:write")
    assert resp.status_code == 404
    assert resp.json()["code"] == "source_not_linked"


def test_deploying_with_the_write_scope(api, owners_deployment, db_session):
    client, owner, _ = api
    template = db_session.get(ProductTemplateVersionORM, owners_deployment.desired_template_id)
    template.values_schema_json = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "user": {
                "type": "object",
                "properties": {"host": {"type": "string", "title": "Hostname"}},
            }
        },
    }
    template.product.template_id = template.id
    db_session.commit()
    resp = client.post(
        f"/api/users/{owner.id}/deployments",
        json={
            "desired_template_id": template.id,
            "plan_template_id": create_free_plan_template(db_session, template.product_id),
            "user_values_json": {"user": {"host": "scoped.example.com"}},
        },
        headers=scoped(OWNER, "deployments:write"),
    )
    assert resp.status_code == 201, resp.text
    created = resp.json()["deployment"]["id"]
    build = client.post(
        f"/api/users/{owner.id}/deployments/{created}/builds",
        json={},
        headers=scoped(OWNER, "deployments:write"),
    )
    assert build.status_code == 422
    artifact = client.post("/api/artifacts", json={}, headers=scoped(OWNER, "deployments:write"))
    assert artifact.status_code not in (401, 403)
