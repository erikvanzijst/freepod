"""Access tokens the API issues at `/api/oauth/token` (`deployment-token-endpoint`).

RS256 under a key of the API's own, named by its RFC 7638 thumbprint, which
app-auth is configured with and binds to the API's issuer (deployment-credentials
D5, D7).
"""

from __future__ import annotations

import re
import time

import jwt
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from app.config import get_settings
from app.models import DeploymentORM, UserORM
from app.services.app_access import key_id

TOKEN_TTL_SEC = 300

_PEM = re.compile(
    r"-----BEGIN (?:RSA )?PRIVATE KEY-----.+?-----END (?:RSA )?PRIVATE KEY-----", re.DOTALL
)


def parse_signing_keys(spec: str) -> list[RSAPrivateKey]:
    """Every PEM private key in `spec`, current first. Raises ValueError when
    there is none, or one is not an RSA private key."""
    pems = _PEM.findall(spec)
    if not pems or _PEM.sub("", spec).strip():
        raise ValueError("platform token signing keys are not a list of PEM private keys")
    keys = []
    for pem in pems:
        try:
            key = load_pem_private_key(pem.encode(), password=None)
        except ValueError as exc:
            raise ValueError("a platform token signing key does not parse") from exc
        if not isinstance(key, RSAPrivateKey):
            raise ValueError("a platform token signing key is not an RSA key")
        keys.append(key)
    return keys


def signing_key() -> RSAPrivateKey | None:
    spec = get_settings().platform_token_signing_keys
    return parse_signing_keys(spec)[0] if spec.strip() else None


def issue(
    key: RSAPrivateKey, deployment: DeploymentORM, owner: UserORM, scope: str, *, now: float | None = None
) -> str:
    settings = get_settings()
    iat = int(time.time() if now is None else now)
    claims = {
        "iss": settings.platform_token_issuer,
        "aud": settings.api_audience,
        "sub": owner.keycloak_subject,
        "email": owner.email,
        "email_verified": True,
        "typ": "Bearer",
        "azp": f"deployment:{deployment.id}",
        "scope": scope,
        "iat": iat,
        "exp": iat + TOKEN_TTL_SEC,
    }
    name = (owner.display_name or "").strip()
    if name:
        claims["name"] = name
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": key_id(key)})
