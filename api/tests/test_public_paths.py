"""The platform edge's public paths agree with the API's route table
(platform-authentication: The edge and the API agree on public paths).

The edge reads the same file (tf/app/caelus/platform-public-paths.json). Patterns
apply to every method, so only GET routes are held to "requires a caller, so no
pattern matches": a POST to a public path reaches the API anonymously and is
refused by the endpoint's own dependency.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.routing import APIRoute
from starlette.routing import Mount, Route

from app import deps
from app.main import app

PATTERNS_FILE = Path(__file__).resolve().parents[2] / "tf/app/caelus/platform-public-paths.json"
OUTSIDE_AUTHENTICATION = ("/api/webhooks/", "/api/registry/token", "/api/oauth/token")
REQUIRED_CALLER = {deps.get_current_user, deps.require_admin, deps.require_self}


def load_patterns() -> list[re.Pattern[str]]:
    return [re.compile(p) for p in json.loads(PATTERNS_FILE.read_text())]


def requires_caller(dependant) -> bool:
    return any(d.call in REQUIRED_CALLER or requires_caller(d) for d in dependant.dependencies)


def walk(routes, prefix=""):
    for r in routes:
        if type(r).__name__ == "_IncludedRouter":
            yield from walk(r.original_router.routes, prefix + r.include_context.prefix)
        else:
            yield prefix, r


def sample(path: str, route: APIRoute | None) -> str:
    ints = {p.name for p in route.dependant.path_params if p.field_info.annotation is int} if route else set()
    return re.sub(r"\{([^}:]+)(:[^}]*)?\}", lambda m: "12" if m.group(1) in ints else "sample-slug", path)


def api_routes():
    """(sample path, needs a caller, methods) for every route under /api."""
    out = []
    for prefix, r in walk(app.routes):
        if isinstance(r, Mount):
            path = prefix + r.path
            if path.startswith("/api/"):
                out.append((path + "/icons/sample.svg", False, {"GET"}))
        elif isinstance(r, APIRoute):
            path = prefix + r.path
            if path.startswith("/api/"):
                out.append((sample(path, r), requires_caller(r.dependant), set(r.methods)))
        elif isinstance(r, Route):
            path = prefix + r.path
            if path.startswith("/api/"):
                out.append((path, False, set(r.methods or {"GET"})))
    return out


def public(path: str, patterns) -> bool:
    return any(p.search(path) for p in patterns)


def check(patterns) -> list[str]:
    problems = []
    used = set()
    for path, needs_caller, methods in api_routes():
        if path.startswith(OUTSIDE_AUTHENTICATION):
            continue
        matching = {p.pattern for p in patterns if p.search(path)}
        if not needs_caller and not matching:
            problems.append(f"{sorted(methods)} {path} needs no caller but no public pattern matches it")
        if needs_caller and matching and "GET" in methods:
            problems.append(f"GET {path} requires a caller but matches {sorted(matching)}")
        if not needs_caller:
            used |= matching
    problems += [f"pattern {p.pattern} matches no public endpoint" for p in patterns if p.pattern not in used]
    return problems


def test_edge_and_api_agree_on_public_paths():
    assert check(load_patterns()) == []


def test_removing_a_pattern_is_caught():
    patterns = load_patterns()
    for i in range(len(patterns)):
        assert check(patterns[:i] + patterns[i + 1 :]), f"dropping {patterns[i].pattern} went unnoticed"


def test_a_protected_read_made_public_is_caught():
    assert check([*load_patterns(), re.compile(r"^/api/me$")])


def test_outside_authentication_routes_are_not_public_patterns():
    patterns = load_patterns()
    for path in ("/api/registry/token", "/api/oauth/token", "/api/webhooks/mollie", "/oauth2/start"):
        assert not public(path, patterns)
