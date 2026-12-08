"""The credential the platform gives a deployment whose template grants scopes
(`deployment-credentials`).

Derived, never stored: `fpd_<id hex>_<release number>_<mac>`, an HMAC over the
deployment, its owner and a release number under the environment's keyring.
Verifying recomputes it, every release rotates it, and deleting the deployment
revokes it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.config import get_settings
from app.models import DeploymentORM
from app.services.app_auth_oidc import parse_keyring
from app.services.reconcile_constants import DEPLOYMENT_STATUS_DELETED, DEPLOYMENT_STATUS_DELETING

PREFIX = "fpd_"
DERIVATION = "freepod-deployment-credential|v1|"
CEILING = frozenset({"deployments:read", "deployments:write", "git:read", "git:write"})
SECRET_KEY = "credential.json"
SECRET_COMPONENT = "deployment-credential"

_SHAPE = re.compile(r"^fpd_([0-9a-f]{32})_(0|[1-9][0-9]{0,9})_([A-Za-z0-9_-]{43})$")


def secret_name(deployment: DeploymentORM) -> str:
    return f"{deployment.name}-freepod-credential"


def _requested(system_values: dict[str, Any] | None) -> Any:
    api = (system_values or {}).get("api")
    return api.get("scopes") if isinstance(api, dict) else None


def check_grant(system_values: dict[str, Any] | None) -> None:
    """Refuse a template whose `api.scopes` is not a list of names within the
    ceiling, so a mistake surfaces when the template is stored. Raises ValueError."""
    scopes = _requested(system_values)
    if scopes is None:
        return
    if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
        raise ValueError("system values api.scopes must be a list of scope names")
    above = sorted(set(scopes) - CEILING)
    if above:
        raise ValueError(
            f"system values api.scopes may not grant {', '.join(above)}: a deployment credential "
            f"is limited to {', '.join(sorted(CEILING))}"
        )


def grant(system_values: dict[str, Any] | None) -> list[str]:
    """A template's effective grant: its `api.scopes` within the ceiling, sorted.
    System values only; a malformed value grants nothing."""
    scopes = _requested(system_values)
    if not isinstance(scopes, list) or not all(isinstance(s, str) for s in scopes):
        return []
    return sorted(set(scopes) & CEILING)


def keys() -> list[bytes]:
    """The environment's keyring, current first; empty when unconfigured."""
    spec = get_settings().deployment_credential_keys
    return parse_keyring(spec) if spec.strip() else []


def _mac(key: bytes, deployment_id: UUID, owner_id: object, number: int) -> str:
    message = f"{DERIVATION}{deployment_id}|{owner_id}|{number}".encode()
    digest = hmac.new(key, message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def derive(key: bytes, deployment_id: UUID, owner_id: object, number: int) -> str:
    return f"{PREFIX}{deployment_id.hex}_{number}_{_mac(key, deployment_id, owner_id, number)}"


@dataclass(frozen=True)
class Presented:
    deployment_id: UUID
    number: int
    mac: str


def parse(credential: str) -> Presented | None:
    match = _SHAPE.match(credential)
    if match is None:
        return None
    return Presented(UUID(hex=match.group(1)), int(match.group(2)), match.group(3))


def mac_matches(presented: Presented, owner_id: object, keyring: list[bytes]) -> bool:
    """Whether the MAC matches under any key, every key compared in constant time."""
    matched = False
    for key in keyring:
        expected = _mac(key, presented.deployment_id, owner_id, presented.number)
        matched |= hmac.compare_digest(expected, presented.mac)
    return matched


def window(deployment: DeploymentORM) -> tuple[int, int]:
    """The release numbers a credential may carry: `a - 1 <= n <= d` (D3)."""
    desired = deployment.desired_release
    applied = deployment.applied_release
    assert desired is not None
    return (applied.number if applied is not None else 1) - 1, desired.number


def is_live(deployment: DeploymentORM) -> bool:
    """Not deleted and not being deleted. `deleted_at` stays set when a deletion
    fails and the status becomes `error`, so the status alone is not enough."""
    return deployment.deleted_at is None and deployment.status not in (
        DEPLOYMENT_STATUS_DELETING,
        DEPLOYMENT_STATUS_DELETED,
    )


def valid_for(deployment: DeploymentORM, number: int) -> bool:
    """Whether a credential of this release number may still be redeemed,
    before its MAC is checked: the deployment and its owner are live, its
    desired template grants something, and the number is in the window."""
    if not is_live(deployment) or deployment.user is None or deployment.user.deleted_at is not None:
        return False
    template = deployment.desired_template
    if template is None or not grant(template.system_values_json):
        return False
    low, high = window(deployment)
    return low <= number <= high


def record(deployment: DeploymentORM, key: bytes, number: int) -> str:
    """The token request record for a release of the deployment."""
    settings = get_settings()
    return json.dumps(
        {
            "environment": settings.environment,
            "token_endpoint": settings.platform_token_endpoint,
            "request": {
                "grant_type": "client_credentials",
                "client_id": str(deployment.id),
                "client_secret": derive(key, deployment.id, deployment.user_id, number),
            },
        }
    )
