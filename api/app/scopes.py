"""What an authenticated caller may do beyond being who it is (`api-scopes`).

The edge states the caller's scopes in ``X-Freepod-Scope``: ``*`` for an
unrestricted caller, otherwise a space-separated list. Each route declares, in
its OpenAPI operation, the scopes that open it as a conjunction of alternatives.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from fastapi import HTTPException, Request, status

ADMIN = "admin"
AREAS = ("account", "git", "deployments")
KNOWN = frozenset({ADMIN, *(f"{area}:{action}" for area in AREAS for action in ("read", "write"))})
DECLARATION = "x-freepod-scopes"

ACCOUNT_READ = ("account:read",)
ACCOUNT_WRITE = ("account:write",)
GIT_READ = ("git:read",)
GIT_WRITE = ("git:write",)
DEPLOYMENTS_READ = ("deployments:read",)
DEPLOYMENTS_WRITE = ("deployments:write",)
ADMINISTRATION = (ADMIN,)

Declaration = list[list[str]]


def requires(*clauses: Sequence[str]) -> dict:
    """A route's ``openapi_extra``: every clause must be met by one of its
    alternatives. No clause declares that the route needs no scope."""
    return {DECLARATION: [list(c) for c in clauses]}


def declaration_of(route: object) -> Declaration | None:
    extra = getattr(route, "openapi_extra", None) or {}
    return extra.get(DECLARATION)


@dataclass(frozen=True)
class Scopes:
    unrestricted: bool
    names: frozenset[str]
    stated: str = ""

    @classmethod
    def parse(cls, header: str | None) -> Scopes:
        value = (header or "").strip()
        if value == "*":
            return cls(True, KNOWN, "*")
        return cls.of(value.split())

    @classmethod
    def of(cls, names: Iterable[str]) -> Scopes:
        given = list(names)
        held = {n for n in given if n in KNOWN}
        held |= {n.removesuffix(":write") + ":read" for n in held if n.endswith(":write")}
        return cls(False, frozenset(held), " ".join(given))

    def holds(self, name: str) -> bool:
        return name in self.names

    def missing(self, declaration: Declaration) -> list[list[str]]:
        return [clause for clause in declaration if not any(self.holds(n) for n in clause)]


NONE = Scopes(False, frozenset())


def caller_scopes(request: Request) -> Scopes:
    """The scopes ``get_current_user`` read for this request; none before it ran."""
    return getattr(request.state, "scopes", NONE)


def refusal(missing: list[list[str]]) -> HTTPException:
    named = " and the ".join(" or ".join(f"'{n}'" for n in clause) + " scope" for clause in missing)
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"This credential lacks the {named}",
    )


def authorize_route(request: Request, scopes: Scopes) -> None:
    """Refuse a request whose scopes do not open the matched route. A route
    that declares nothing admits only unrestricted callers."""
    if scopes.unrestricted:
        return
    declaration = declaration_of(request.scope.get("route"))
    if declaration is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This route admits only unrestricted credentials",
        )
    missing = scopes.missing(declaration)
    if missing:
        raise refusal(missing)

