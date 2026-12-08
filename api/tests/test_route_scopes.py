"""Every route that resolves a caller declares the scopes that open it
(`api-scopes`)."""

from fastapi.routing import APIRoute

from app.deps import get_current_user, get_optional_user, require_in_selection
from app.main import app
from app.scopes import (
    ACCOUNT_READ,
    ACCOUNT_WRITE,
    ADMINISTRATION,
    DEPLOYMENTS_READ,
    DEPLOYMENTS_WRITE,
    GIT_READ,
    GIT_WRITE,
    declaration_of,
)

NONE: list = []
AR, AW = [list(ACCOUNT_READ)], [list(ACCOUNT_WRITE)]
GR, GW = [list(GIT_READ)], [list(GIT_WRITE)]
DR, DW = [list(DEPLOYMENTS_READ)], [list(DEPLOYMENTS_WRITE)]
ADMIN = [list(ADMINISTRATION)]

# Design D3. A change here is a change to what a scope opens: review it as one.
CLASSIFICATION = {
    ("GET", "/me"): NONE,
    ("GET", "/me/tos-acceptance"): NONE,
    ("POST", "/me/tos-acceptance"): AW,
    ("GET", "/me/handle"): NONE,
    ("POST", "/me/handle"): AW,
    ("GET", "/users"): ADMIN,
    ("DELETE", "/users/{user_id}"): AW,
    ("GET", "/users/{user_id}"): AR,
    ("POST", "/users/{user_id}/deployments"): DW,
    ("GET", "/users/{user_id}/deployments"): DR,
    ("GET", "/users/{user_id}/deployments/{deployment_id}"): DR,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/sftp"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/database"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/bucket"): DW,
    ("PUT", "/users/{user_id}/deployments/{deployment_id}"): DW,
    ("POST", "/users/{user_id}/deployments/{deployment_id}/stop"): DW,
    ("POST", "/users/{user_id}/deployments/{deployment_id}/start"): DW,
    ("DELETE", "/users/{user_id}/deployments/{deployment_id}"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/log"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/http-log"): DW,
    ("GET", "/deployments"): ADMIN,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/releases"): DR,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/releases/{number}"): DR,
    ("POST", "/products"): ADMIN,
    ("GET", "/products"): NONE,
    ("PUT", "/products/{product_id}"): ADMIN,
    ("DELETE", "/products/{product_id}"): ADMIN,
    ("POST", "/products/{product_id}/templates"): ADMIN,
    ("DELETE", "/products/{product_id}/templates/{template_id}"): ADMIN,
    ("PUT", "/products/{product_id}/icon"): ADMIN,
    ("GET", "/hostnames/{value}"): DR,
    ("POST", "/products/{product_id}/plans"): ADMIN,
    ("PUT", "/plans/{plan_id}"): ADMIN,
    ("DELETE", "/plans/{plan_id}"): ADMIN,
    ("POST", "/plans/{plan_id}/templates"): ADMIN,
    ("GET", "/users/{user_id}/subscriptions"): AR,
    ("GET", "/subscriptions/{subscription_id}"): AR,
    ("PUT", "/subscriptions/{subscription_id}"): AW,
    ("POST", "/artifacts"): DW,
    ("POST", "/users/{user_id}/deployments/{deployment_id}/builds"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/builds"): DR,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/builds/{build_id}"): DR,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/builds/{build_id}/log"): DR,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/vars/{phase}"): DW,
    ("PATCH", "/users/{user_id}/deployments/{deployment_id}/vars/{phase}"): DW,
    ("PUT", "/users/{user_id}/deployments/{deployment_id}/vars/{phase}"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/vars/{phase}/{key}"): DW,
    ("DELETE", "/users/{user_id}/deployments/{deployment_id}/vars/{phase}/{key}"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/access"): DW,
    ("POST", "/users/{user_id}/deployments/{deployment_id}/access"): DW,
    ("DELETE", "/users/{user_id}/deployments/{deployment_id}/access/{entry_id}"): DW,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/delegation"): DR,
    ("PUT", "/users/{user_id}/deployments/{deployment_id}/delegation/{target_id}"): DW,
    ("DELETE", "/users/{user_id}/deployments/{deployment_id}/delegation/{target_id}"): DW,
    ("GET", "/users/{user_id}/delegations"): DR,
    ("GET", "/users/{user_id}/ssh-keys"): DR,
    ("POST", "/users/{user_id}/ssh-keys"): DW,
    ("GET", "/users/{user_id}/ssh-keys/{fingerprint:path}"): DR,
    ("DELETE", "/users/{user_id}/ssh-keys/{fingerprint:path}"): DW,
    ("POST", "/feedback"): AW,
    ("GET", "/feedback"): ADMIN,
    ("GET", "/feedback/{feedback_id}"): ADMIN,
    ("GET", "/feedback/{feedback_id}/screenshot"): ADMIN,
    ("PATCH", "/feedback/{feedback_id}"): ADMIN,
    ("GET", "/users/{user_id}/git"): GR,
    ("POST", "/users/{user_id}/git/github/connect"): AW,
    ("GET", "/git/github/callback"): AW,
    ("DELETE", "/users/{user_id}/git/github"): AW,
    ("GET", "/users/{user_id}/git/github/installations"): GR,
    ("POST", "/users/{user_id}/git/github/repositories"): GW,
    ("POST", "/users/{user_id}/git/github/credentials"): GW,
    ("GET", "/users/{user_id}/git/github/repositories"): GR,
    ("GET", "/users/{user_id}/deployments/{deployment_id}/source"): DR,
    ("PUT", "/users/{user_id}/deployments/{deployment_id}/source"): DW + GW,
    ("DELETE", "/users/{user_id}/deployments/{deployment_id}/source"): DW,
    ("GET", "/users/{user_id}/usage"): AR,
    ("GET", "/usage"): ADMIN,
}


def _routes(routes=None) -> list[APIRoute]:
    found = []
    for route in app.routes if routes is None else routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            found += _routes(original.routes)
        elif isinstance(route, APIRoute):
            found.append(route)
    return found


def _calls(dependant) -> set:
    calls = set()
    for sub in dependant.dependencies:
        calls.add(sub.call)
        calls |= _calls(sub)
    return calls


def _resolves_a_caller(route: APIRoute) -> bool:
    return bool(_calls(route.dependant) & {get_current_user, get_optional_user})


def test_the_walk_reaches_the_included_routers():
    assert len(_routes()) > 80


def test_every_route_that_resolves_a_caller_declares_its_scopes():
    undeclared = [
        f"{sorted(r.methods)} {r.path}"
        for r in _routes()
        if _resolves_a_caller(r) and declaration_of(r) is None
    ]
    assert undeclared == [], f"declare openapi_extra=requires(...) on: {undeclared}"


def test_each_declaration_is_the_reviewed_one():
    declared = {
        (method, r.path): declaration_of(r)
        for r in _routes()
        if declaration_of(r) is not None
        for method in r.methods
    }
    assert declared == CLASSIFICATION


def test_every_route_that_names_a_deployment_applies_the_selection():
    """`deployment-selection` D4: a delegate reaches no deployment outside its
    selection, on any route that names one."""
    named = [r for r in _routes() if "{deployment_id}" in r.path]
    assert len(named) >= 30
    unchecked = [
        f"{sorted(r.methods)} {r.path}"
        for r in named
        if require_in_selection not in _calls(r.dependant)
    ]
    assert unchecked == [], f"add dependencies=[Depends(require_in_selection)] to: {unchecked}"
