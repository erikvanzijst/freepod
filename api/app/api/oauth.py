"""`POST /api/oauth/token`: a deployment credential redeemed for an access token
(`deployment-token-endpoint`).

Routed outside forward-auth: the client authenticates in the request, so no
route here resolves a caller (deployment-credentials D4). Refusals are RFC 6749
§5.2 bodies, not FastAPI's `{"detail": ...}`.
"""

from __future__ import annotations

import base64
import binascii
import logging
from collections import Counter
from urllib.parse import parse_qsl, unquote_plus

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlmodel import Session

from app.db import get_session
from app.models import DeploymentORM
from app.services import deployment_credentials, platform_tokens

logger = logging.getLogger(__name__)

router = APIRouter(tags=["oauth"])

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
_CHALLENGE = {"WWW-Authenticate": 'Basic realm="freepod"'}
_NOT_AUTHENTICATED = "The client credential is not valid"
# As app-auth's token endpoint allows; a real request is a few hundred bytes.
_MAX_BODY_BYTES = 8192


class _Refusal(Exception):
    def __init__(self, status: int, error: str, description: str) -> None:
        self.status, self.error, self.description = status, error, description

    def response(self) -> JSONResponse:
        headers = {**_NO_STORE, **(_CHALLENGE if self.status == 401 else {})}
        return JSONResponse(
            {"error": self.error, "error_description": self.description}, self.status, headers=headers
        )


def _invalid_client(description: str = _NOT_AUTHENTICATED) -> _Refusal:
    return _Refusal(401, "invalid_client", description)


async def _body(request: Request) -> bytes:
    """The request body, refused as soon as it passes the limit: the client is
    not authenticated yet."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY_BYTES:
            raise _Refusal(400, "invalid_request", "The request body is too large")
    return bytes(body)


def _form(body: bytes) -> dict[str, str]:
    try:
        pairs = parse_qsl(body.decode("ascii"), keep_blank_values=True, strict_parsing=bool(body))
    except (UnicodeDecodeError, ValueError):
        raise _Refusal(400, "invalid_request", "The request body is not a form") from None
    repeated = sorted(n for n, count in Counter(name for name, _ in pairs).items() if count > 1)
    if repeated:
        raise _Refusal(400, "invalid_request", f"Repeated parameter: {', '.join(repeated)}")
    return dict(pairs)


def _basic(header: str) -> tuple[str, str]:
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        raise _invalid_client("Only HTTP Basic client authentication is supported")
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode()
    except (binascii.Error, UnicodeDecodeError):
        raise _invalid_client() from None
    client_id, sep, secret = decoded.partition(":")
    if not sep:
        raise _invalid_client()
    return unquote_plus(client_id), unquote_plus(secret)


def _client(request: Request, form: dict[str, str]) -> tuple[str, str]:
    header = request.headers.get("authorization")
    in_body = "client_id" in form or "client_secret" in form
    if header is not None and in_body:
        raise _Refusal(400, "invalid_request", "Authenticate the client one way, not two")
    if header is not None:
        return _basic(header)
    return form.get("client_id", ""), form.get("client_secret", "")


def _redeem(session: Session, client_id: str, secret: str) -> JSONResponse:
    keyring = deployment_credentials.keys()
    presented = deployment_credentials.parse(secret)
    if presented is None or client_id != str(presented.deployment_id):
        raise _invalid_client()
    deployment = session.get(DeploymentORM, presented.deployment_id)
    if (
        deployment is None
        or not deployment_credentials.valid_for(deployment, presented.number)
        or not deployment_credentials.mac_matches(presented, deployment.user_id, keyring)
    ):
        raise _invalid_client()
    owner = deployment.user
    if not owner.keycloak_subject:
        raise _invalid_client(
            "The deployment's owner must sign in to Freepod once before its credential can be used"
        )
    key = platform_tokens.signing_key()
    assert key is not None
    scope = " ".join(deployment_credentials.grant(deployment.desired_template.system_values_json))
    token = platform_tokens.issue(key, deployment, owner, scope)
    logger.info("Issued an access token for deployment_id=%s scope=%r", deployment.id, scope)
    return JSONResponse(
        {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": platform_tokens.TOKEN_TTL_SEC,
            "scope": scope,
        },
        headers=_NO_STORE,
    )


@router.post("/oauth/token", summary="Redeem a deployment credential for an access token")
async def token(request: Request, session: Session = Depends(get_session)) -> JSONResponse:
    try:
        if not (deployment_credentials.keys() and platform_tokens.signing_key()):
            raise _Refusal(
                503, "temporarily_unavailable", "This environment does not issue deployment tokens"
            )
        content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type != "application/x-www-form-urlencoded":
            raise _Refusal(400, "invalid_request", "The request body must be a form")
        form = _form(await _body(request))
        grant_type = form.get("grant_type")
        if not grant_type:
            raise _Refusal(400, "invalid_request", "grant_type is required")
        if grant_type != "client_credentials":
            raise _Refusal(400, "unsupported_grant_type", "Only client_credentials is supported")
        client_id, secret = _client(request, form)
        return await run_in_threadpool(_redeem, session, client_id, secret)
    except _Refusal as refusal:
        return refusal.response()
