"""`POST /api/oauth/token` redeems a deployment credential for a short-lived
access token (`deployment-token-endpoint`)."""

from __future__ import annotations

import asyncio
import base64
import time
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.requests import Request

from app.api import oauth
from app.config import CaelusSettings
from app.models import DeploymentORM, ProductORM, ProductTemplateVersionORM, UserORM
from app.models.core import _utcnow
from app.services import deployment_credentials as dc
from app.services.app_access import key_id
from app.services.reconcile_constants import DEPLOYMENT_STATUS_ERROR
from tests.conftest import make_accepted_user, make_deployment_with_release

KEY = bytes(range(32))
KEYRING = "d1:" + base64.b64encode(KEY).decode()
GRANT = {"api": {"scopes": ["git:write", "deployments:write"]}}


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key: rsa.RSAPrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


def _configure(monkeypatch, **overrides) -> None:
    settings = CaelusSettings(_env_file=None, **overrides)
    for module in ("deployment_credentials", "platform_tokens"):
        monkeypatch.setattr(f"app.services.{module}.get_settings", lambda: settings)


@pytest.fixture(autouse=True)
def _settings(monkeypatch, signing_key):
    _configure(
        monkeypatch,
        domain="freepod.eu",
        environment="prod",
        api_audience="freepod-prod",
        deployment_credential_keys=KEYRING,
        platform_token_signing_keys=_pem(signing_key),
    )


def _deployment(db_session, *, system_values: dict | None = GRANT, subject: str | None = "",
                display_name: str | None = "Alice") -> DeploymentORM:
    user = make_accepted_user(db_session, f"alice-{uuid4().hex[:6]}@example.com")
    owner = db_session.get(UserORM, user.id)
    owner.keycloak_subject = subject if subject != "" else f"subject-{uuid4().hex}"
    owner.display_name = display_name
    product = ProductORM(name=f"p-{uuid4().hex[:8]}", created_at=_utcnow())
    db_session.add(product)
    db_session.flush()
    template = ProductTemplateVersionORM(
        product_id=product.id, chart_ref="oci://example/chart", chart_version="1.0.0",
        system_values_json=system_values,
    )
    db_session.add(template)
    db_session.flush()
    deployment = make_deployment_with_release(
        db_session,
        user_id=user.id,
        desired_template_id=template.id,
        name=f"studio-{uuid4().hex[:6]}",
        namespace=f"ns-{uuid4().hex[:8]}",
        status="ready",
    )
    db_session.commit()
    db_session.refresh(deployment)
    return deployment


def _credential(deployment: DeploymentORM, number: int = 1) -> str:
    return dc.derive(KEY, deployment.id, deployment.user_id, number)


def _post(client, form: dict[str, str], **kwargs):
    return client.post("/api/oauth/token", data=form, **kwargs)


def _by_body(client, deployment: DeploymentORM, credential: str | None = None, **form):
    return _post(
        client,
        {
            "grant_type": "client_credentials",
            "client_id": str(deployment.id),
            "client_secret": credential or _credential(deployment),
            **form,
        },
    )


def _basic(client_id: str, secret: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{client_id}:{secret}".encode()).decode()}


def _assert_refused(response, status: int, error: str, credential: str | None = None) -> dict:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error", "error_description"}
    assert body["error"] == error
    if status == 401:
        assert response.headers["www-authenticate"] == 'Basic realm="freepod"'
    if credential is not None:
        _, hex_id, _, mac = credential.split("_", 3)
        assert hex_id not in response.text and mac not in response.text
    return body


# ── success ──────────────────────────────────────────────────────────────


def test_credentials_in_the_body(client, db_session, signing_key):
    deployment = _deployment(db_session, subject="3f2a-subject")
    before = int(time.time())
    response = _by_body(client, deployment)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"access_token", "token_type", "expires_in", "scope"}
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 300
    assert body["scope"] == "deployments:write git:write"

    token = body["access_token"]
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "RS256"
    assert header["kid"] == key_id(signing_key)
    claims = jwt.decode(token, signing_key.public_key(), algorithms=["RS256"], audience="freepod-prod")
    owner = db_session.get(UserORM, deployment.user_id)
    assert claims == {
        "iss": "https://freepod.eu/api/oauth",
        "aud": "freepod-prod",
        "sub": "3f2a-subject",
        "email": owner.email,
        "email_verified": True,
        "name": "Alice",
        "typ": "Bearer",
        "azp": f"deployment:{deployment.id}",
        "scope": "deployments:write git:write",
        "iat": claims["iat"],
        "exp": claims["iat"] + 300,
    }
    assert before <= claims["iat"] <= int(time.time())


def test_credentials_by_http_basic(client, db_session):
    deployment = _deployment(db_session)
    response = _post(
        client,
        {"grant_type": "client_credentials"},
        headers=_basic(str(deployment.id), _credential(deployment)),
    )
    assert response.status_code == 200, response.text


def test_no_name_claim_without_a_display_name(client, db_session, signing_key):
    deployment = _deployment(db_session, display_name=None)
    token = _by_body(client, deployment).json()["access_token"]
    assert "name" not in jwt.decode(token, signing_key.public_key(), algorithms=["RS256"], audience="freepod-prod")


def test_a_grant_above_the_ceiling_is_cut_down(client, db_session, signing_key):
    deployment = _deployment(db_session, system_values={"api": {"scopes": ["deployments:write", "account:write"]}})
    body = _by_body(client, deployment).json()
    assert body["scope"] == "deployments:write"
    claims = jwt.decode(body["access_token"], signing_key.public_key(), algorithms=["RS256"], audience="freepod-prod")
    assert claims["scope"] == "deployments:write"


def test_the_previous_releases_credential_is_redeemed(client, db_session):
    """D3, through the endpoint: the window is applied as in the service."""
    deployment = _deployment(db_session)
    deployment.applied_release_id = deployment.desired_release_id
    db_session.commit()
    assert _by_body(client, deployment, _credential(deployment, 0)).status_code == 200
    _assert_refused(_by_body(client, deployment, _credential(deployment, 2)), 401, "invalid_client")


# ── refusals ─────────────────────────────────────────────────────────────


def test_both_forms_at_once(client, db_session):
    deployment = _deployment(db_session)
    credential = _credential(deployment)
    response = _post(
        client,
        {"grant_type": "client_credentials", "client_id": str(deployment.id), "client_secret": credential},
        headers=_basic(str(deployment.id), credential),
    )
    _assert_refused(response, 400, "invalid_request", credential)


def test_another_grant(client, db_session):
    deployment = _deployment(db_session)
    _assert_refused(
        _by_body(client, deployment, grant_type="refresh_token"), 400, "unsupported_grant_type"
    )


def test_no_grant_type(client):
    _assert_refused(_post(client, {"client_id": "x"}), 400, "invalid_request")


def test_no_credential_at_all(client):
    _assert_refused(_post(client, {"grant_type": "client_credentials"}), 401, "invalid_client")


def test_a_json_body_is_refused(client):
    _assert_refused(client.post("/api/oauth/token", json={"grant_type": "client_credentials"}), 400, "invalid_request")


def test_a_repeated_parameter_is_refused(client):
    response = _post(client, {"grant_type": ["client_credentials", "password"], "client_id": "x"})
    body = _assert_refused(response, 400, "invalid_request")
    assert body["error_description"] == "Repeated parameter: grant_type"


def test_the_body_may_be_as_large_as_the_limit(client, db_session):
    deployment = _deployment(db_session)
    form = {"client_id": str(deployment.id), "client_secret": _credential(deployment)}
    used = len(str(httpx.QueryParams({"grant_type": "client_credentials", **form, "pad": ""})))
    pad = oauth._MAX_BODY_BYTES - used

    assert _by_body(client, deployment, pad="x" * pad).status_code == 200
    _assert_refused(_by_body(client, deployment, pad="x" * (pad + 1)), 400, "invalid_request")


def test_reading_stops_once_the_body_is_too_large():
    received = 0

    async def endless():
        nonlocal received
        received += 1024
        return {"type": "http.request", "body": b"a" * 1024, "more_body": True}

    with pytest.raises(oauth._Refusal):
        asyncio.run(oauth._body(Request({"type": "http", "headers": []}, endless)))
    assert received == oauth._MAX_BODY_BYTES + 1024


@pytest.mark.parametrize(
    "client_id",
    [lambda d: str(d.id).upper(), lambda d: d.id.hex, lambda d: "{" + str(d.id) + "}"],
    ids=["uppercase", "undashed", "braced"],
)
def test_a_non_canonical_client_id(client, db_session, client_id):
    deployment = _deployment(db_session)
    credential = _credential(deployment)
    response = _post(
        client,
        {"grant_type": "client_credentials", "client_id": client_id(deployment), "client_secret": credential},
    )
    _assert_refused(response, 401, "invalid_client", credential)


def test_a_credential_for_another_deployment(client, db_session):
    mine, theirs = _deployment(db_session), _deployment(db_session)
    credential = _credential(theirs)
    response = _post(
        client,
        {"grant_type": "client_credentials", "client_id": str(mine.id), "client_secret": credential},
    )
    _assert_refused(response, 401, "invalid_client", credential)


def test_a_forged_mac(client, db_session):
    deployment = _deployment(db_session)
    forged = dc.derive(bytes(32), deployment.id, deployment.user_id, 1)
    _assert_refused(_by_body(client, deployment, forged), 401, "invalid_client", forged)


def test_a_deleted_and_a_nonexistent_deployment_answer_alike(client, db_session):
    deleted = _deployment(db_session)
    credential = _credential(deleted)
    deleted.status = "deleted"
    deleted.deleted_at = datetime.now(UTC)
    db_session.commit()
    gone = _by_body(client, deleted, credential)

    ghost = DeploymentORM(id=uuid4(), user_id=deleted.user_id)
    nonexistent = _by_body(client, ghost, dc.derive(KEY, ghost.id, ghost.user_id, 1))

    assert gone.status_code == nonexistent.status_code == 401
    assert gone.json() == nonexistent.json()
    assert gone.headers["www-authenticate"] == nonexistent.headers["www-authenticate"]


def test_a_studio_whose_deletion_failed(client, db_session):
    deployment = _deployment(db_session)
    credential = _credential(deployment)
    deployment.status = DEPLOYMENT_STATUS_ERROR
    deployment.deleted_at = datetime.now(UTC)
    db_session.commit()
    _assert_refused(_by_body(client, deployment, credential), 401, "invalid_client", credential)


def test_an_owner_without_a_subject(client, db_session):
    deployment = _deployment(db_session, subject=None)
    credential = _credential(deployment)
    body = _assert_refused(_by_body(client, deployment, credential), 401, "invalid_client", credential)
    assert "sign in to Freepod once" in body["error_description"]


def test_a_template_without_a_grant(client, db_session):
    deployment = _deployment(db_session, system_values={"replicas": 1})
    _assert_refused(_by_body(client, deployment), 401, "invalid_client")


# ── an environment without keys ──────────────────────────────────────────


@pytest.mark.parametrize("missing", ["deployment_credential_keys", "platform_token_signing_keys"])
def test_missing_keys_answer_503_before_any_check(client, db_session, monkeypatch, signing_key, missing):
    deployment = _deployment(db_session)
    credential = _credential(deployment)
    configured = {
        "domain": "freepod.eu",
        "api_audience": "freepod-prod",
        "deployment_credential_keys": KEYRING,
        "platform_token_signing_keys": _pem(signing_key),
    }
    configured[missing] = ""
    _configure(monkeypatch, **configured)
    for response in (_by_body(client, deployment, credential), _by_body(client, deployment, "fpd_garbage")):
        _assert_refused(response, 503, "temporarily_unavailable", credential)
