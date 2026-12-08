"""The deployment credential: settings, derivation, the grant under its
ceiling, the releases it is valid for and the record it is published as
(`deployment-credentials`)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from pydantic import ValidationError

from app.config import CaelusSettings
from app.models import DeploymentORM, DeploymentReleaseORM, ProductORM, ProductTemplateVersionORM, UserORM
from app.models.core import _utcnow
from app.services import delegation, deployment_credentials as dc
from app.services.reconcile_constants import DEPLOYMENT_STATUS_ERROR
from tests.conftest import make_accepted_user, make_deployment_with_release

KEY_A = bytes(range(32))
KEY_B = bytes(range(32, 64))
KEYRING_A = "d1:" + base64.b64encode(KEY_A).decode()
KEYRING_BA = "d2:" + base64.b64encode(KEY_B).decode() + "," + KEYRING_A
DEPLOYMENT = UUID("7c1e2f4a-0b3d-4e5f-8a9b-0c1d2e3f4a5b")


def _pem(key) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


@pytest.fixture(scope="module")
def rsa_pem() -> str:
    return _pem(rsa.generate_private_key(public_exponent=65537, key_size=2048))


def _settings(**kwargs) -> CaelusSettings:
    return CaelusSettings(_env_file=None, **kwargs)


def _use(monkeypatch, settings: CaelusSettings) -> None:
    monkeypatch.setattr("app.services.deployment_credentials.get_settings", lambda: settings)


# ── settings ─────────────────────────────────────────────────────────────


def test_empty_settings_leave_the_feature_off(monkeypatch):
    settings = _settings()
    _use(monkeypatch, settings)
    assert settings.deployment_credential_keys == ""
    assert settings.platform_token_signing_keys == ""
    assert dc.keys() == []


def test_issuer_and_endpoint_are_derived_from_the_domain():
    settings = _settings(domain="freepod.eu")
    assert settings.platform_token_issuer == "https://freepod.eu/api/oauth"
    assert settings.platform_token_endpoint == "https://freepod.eu/api/oauth/token"


def test_configured_settings_parse(rsa_pem):
    settings = _settings(deployment_credential_keys=KEYRING_BA, platform_token_signing_keys=rsa_pem)
    assert settings.deployment_credential_keys == KEYRING_BA


@pytest.mark.parametrize(
    "keyring",
    ["not-a-keyring", "d1:not base64!", "d1:" + base64.b64encode(b"short").decode()],
    ids=["no id", "not base64", "too short"],
)
def test_a_malformed_keyring_refuses_to_start(keyring):
    with pytest.raises(ValidationError, match="deployment_credential_keys"):
        _settings(deployment_credential_keys=keyring)


def test_a_malformed_signing_key_refuses_to_start(rsa_pem):
    ec_pem = _pem(ec.generate_private_key(ec.SECP256R1()))
    broken = rsa_pem.replace(rsa_pem.splitlines()[3], "AAAA")
    for value in ("garbage", ec_pem, broken, rsa_pem + "trailing garbage"):
        with pytest.raises(ValidationError, match="platform_token_signing_keys"):
            _settings(platform_token_signing_keys=value)


# ── derivation ───────────────────────────────────────────────────────────


def test_the_credential_has_its_documented_shape():
    credential = dc.derive(KEY_A, DEPLOYMENT, 42, 7)
    prefix, hex_id, number, mac = credential.split("_", 3)
    assert (prefix, hex_id, number) == ("fpd", DEPLOYMENT.hex, "7")
    assert len(mac) == 43 and "=" not in mac


def test_the_same_inputs_give_the_same_credential():
    assert dc.derive(KEY_A, DEPLOYMENT, 42, 7) == dc.derive(KEY_A, DEPLOYMENT, 42, 7)


@pytest.mark.parametrize(
    "other",
    [(KEY_A, DEPLOYMENT, 43, 7), (KEY_A, DEPLOYMENT, 42, 8), (KEY_A, uuid4(), 42, 7), (KEY_B, DEPLOYMENT, 42, 7)],
    ids=["owner", "release", "deployment", "key"],
)
def test_a_different_input_changes_the_credential(other):
    assert dc.derive(*other) != dc.derive(KEY_A, DEPLOYMENT, 42, 7)


def test_the_owner_is_in_the_mac_as_text():
    assert dc.derive(KEY_A, DEPLOYMENT, 42, 7) == dc.derive(KEY_A, DEPLOYMENT, "42", 7)


def test_a_credential_parses_and_verifies():
    presented = dc.parse(dc.derive(KEY_A, DEPLOYMENT, 42, 7))
    assert presented is not None
    assert (presented.deployment_id, presented.number) == (DEPLOYMENT, 7)
    assert dc.mac_matches(presented, 42, [KEY_A])
    assert not dc.mac_matches(presented, 43, [KEY_A])
    assert not dc.mac_matches(presented, 42, [KEY_B])


def test_a_key_added_in_front_still_verifies_old_credentials():
    old = dc.parse(dc.derive(KEY_A, DEPLOYMENT, 42, 7))
    new = dc.parse(dc.derive(KEY_B, DEPLOYMENT, 42, 7))
    assert dc.mac_matches(old, 42, [KEY_B, KEY_A])
    assert dc.mac_matches(new, 42, [KEY_B, KEY_A])
    assert not dc.mac_matches(old, 42, [KEY_B])


@pytest.mark.parametrize(
    "credential",
    [
        "fpx_" + DEPLOYMENT.hex + "_7_" + "A" * 43,
        "fpd_" + "g" * 32 + "_7_" + "A" * 43,
        "fpd_" + DEPLOYMENT.hex.upper() + "_7_" + "A" * 43,
        "fpd_" + DEPLOYMENT.hex + "_x_" + "A" * 43,
        "fpd_" + DEPLOYMENT.hex + "_07_" + "A" * 43,
        "fpd_" + DEPLOYMENT.hex + "_7_" + "A" * 42 + "=",
        "fpd_" + DEPLOYMENT.hex + "_7_" + "A" * 42,
        "fpd_" + str(DEPLOYMENT) + "_7_" + "A" * 43,
        "",
    ],
    ids=["prefix", "bad hex", "uppercase hex", "non-numeric n", "leading zero", "padding", "short mac",
         "dashed id", "empty"],
)
def test_malformed_credentials_are_refused(credential):
    assert dc.parse(credential) is None


# ── the grant ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("system_values", "expected"),
    [
        ({"api": {"scopes": ["git:write", "deployments:write"]}}, ["deployments:write", "git:write"]),
        ({"api": {"scopes": ["deployments:write", "account:write", "admin"]}}, ["deployments:write"]),
        ({"api": {"scopes": ["admin"]}}, []),
        ({"api": {"scopes": []}}, []),
        ({"api": {"scopes": "deployments:write"}}, []),
        ({"api": {"scopes": ["deployments:write", 3]}}, []),
        ({"api": "deployments:write"}, []),
        ({}, []),
        (None, []),
    ],
    ids=["sorted", "cut down", "entirely above", "empty", "a string", "non-string entry", "api not a map",
         "absent", "no system values"],
)
def test_the_effective_grant(system_values, expected):
    assert dc.grant(system_values) == expected


@pytest.mark.parametrize(
    ("system_values", "message"),
    [
        ({"api": {"scopes": ["account:write"]}}, "account:write"),
        ({"api": {"scopes": ["deployments:write", "admin"]}}, "admin"),
        ({"api": {"scopes": "deployments:write"}}, "list of scope names"),
        ({"api": {"scopes": [1]}}, "list of scope names"),
    ],
)
def test_check_grant_refuses_a_bad_grant_naming_it(system_values, message):
    with pytest.raises(ValueError, match=message):
        dc.check_grant(system_values)


@pytest.mark.parametrize(
    "system_values",
    [{"api": {"scopes": ["deployments:write", "git:write"]}}, {"api": {"scopes": []}}, {}, None],
)
def test_check_grant_accepts_a_valid_or_absent_grant(system_values):
    dc.check_grant(system_values)


# ── the validity check ───────────────────────────────────────────────────

GRANT = {"api": {"scopes": ["deployments:write", "git:write"]}}


def _template(db_session, system_values: dict | None) -> ProductTemplateVersionORM:
    product = ProductORM(name=f"p-{uuid4().hex[:8]}", created_at=_utcnow())
    db_session.add(product)
    db_session.flush()
    template = ProductTemplateVersionORM(
        product_id=product.id, chart_ref="oci://example/chart", chart_version="1.0.0",
        system_values_json=system_values,
    )
    db_session.add(template)
    db_session.flush()
    return template


def _deployment(db_session, *, system_values: dict | None = GRANT) -> DeploymentORM:
    user = make_accepted_user(db_session, f"owner-{uuid4().hex[:6]}@example.com")
    template = _template(db_session, system_values)
    deployment = make_deployment_with_release(
        db_session,
        user_id=user.id,
        desired_template_id=template.id,
        name=f"app-{uuid4().hex[:6]}",
        namespace=f"ns-{uuid4().hex[:8]}",
        status="ready",
    )
    db_session.commit()
    db_session.refresh(deployment)
    return deployment


def _releases(db_session, deployment: DeploymentORM, *, applied: int | None, desired: int) -> None:
    """Give the deployment releases 1..desired, pointing applied and desired at them."""
    by_number = {1: deployment.desired_release_id}
    for n in range(2, desired + 1):
        release = DeploymentReleaseORM(
            id=uuid4(), number=n, deployment_id=deployment.id, template_id=deployment.desired_template_id
        )
        db_session.add(release)
        db_session.flush()
        by_number[n] = release.id
    deployment.desired_release_id = by_number[desired]
    deployment.applied_release_id = by_number[applied] if applied is not None else None
    db_session.add(deployment)
    db_session.commit()
    db_session.refresh(deployment)


@pytest.mark.parametrize(
    ("applied", "desired", "presented", "accepted"),
    [
        (7, 8, 8, True),
        (7, 8, 7, True),
        (8, 8, 7, True),
        (8, 8, 8, True),
        (8, 8, 6, False),
        (7, 8, 9, False),
        (None, 1, 1, True),
        (None, 2, 1, True),
        (None, 1, 2, False),
    ],
    ids=[
        "pod restarted during the upgrade",
        "the old pod during the upgrade",
        "applied, mount not refreshed yet",
        "applied",
        "two releases ago",
        "a release that does not exist yet",
        "first release before it applied",
        "first release failed, second in flight",
        "beyond the first release",
    ],
)
def test_the_release_window(db_session, applied, desired, presented, accepted):
    deployment = _deployment(db_session)
    _releases(db_session, deployment, applied=applied, desired=desired)
    assert dc.valid_for(deployment, presented) is accepted


def test_a_failed_release_keeps_the_new_credential_valid(db_session):
    """D3: the Secret was rewritten for the desired release before Helm failed."""
    deployment = _deployment(db_session)
    _releases(db_session, deployment, applied=7, desired=8)
    deployment.status = DEPLOYMENT_STATUS_ERROR
    db_session.commit()
    assert dc.valid_for(deployment, 8)


@pytest.mark.parametrize("status", ["deleting", "deleted"])
def test_a_deleted_deployment_is_refused(db_session, status):
    deployment = _deployment(db_session)
    deployment.status = status
    deployment.deleted_at = datetime.now(UTC)
    db_session.commit()
    assert not dc.valid_for(deployment, 1)


def test_a_deployment_whose_deletion_failed_is_refused(db_session):
    deployment = _deployment(db_session)
    deployment.status = DEPLOYMENT_STATUS_ERROR
    deployment.deleted_at = datetime.now(UTC)
    db_session.commit()
    assert not dc.valid_for(deployment, 1)


def test_a_deleted_owner_is_refused(db_session):
    deployment = _deployment(db_session)
    owner = db_session.get(UserORM, deployment.user_id)
    owner.deleted_at = datetime.now(UTC)
    db_session.commit()
    assert not dc.valid_for(deployment, 1)


def test_a_template_whose_grant_was_removed_is_refused(db_session):
    deployment = _deployment(db_session)
    assert dc.valid_for(deployment, 1)
    deployment.desired_template_id = _template(db_session, {"replicas": 1}).id
    db_session.commit()
    db_session.refresh(deployment)
    assert not dc.valid_for(deployment, 1)


# ── the record ───────────────────────────────────────────────────────────


def test_the_record_for_a_production_deployment(monkeypatch):
    _use(monkeypatch, _settings(environment="prod", domain="freepod.eu"))
    deployment = DeploymentORM(id=DEPLOYMENT, user_id=42)
    record = json.loads(dc.record(deployment, KEY_A, 7))
    assert record == {
        "environment": "prod",
        "token_endpoint": "https://freepod.eu/api/oauth/token",
        "request": {
            "grant_type": "client_credentials",
            "client_id": "7c1e2f4a-0b3d-4e5f-8a9b-0c1d2e3f4a5b",
            "client_secret": dc.derive(KEY_A, DEPLOYMENT, 42, 7),
        },
    }
    assert "scope" not in json.dumps(record)


# ── a delegate whose deletion failed is gone (task 1.7) ──────────────────


def test_a_delegate_whose_deletion_failed_is_not_live(db_session):
    deployment = _deployment(db_session)
    header = f"deployment:{deployment.id}"
    assert delegation.live_delegate(db_session, user_id=deployment.user_id, value=header) == deployment.id
    deployment.status = DEPLOYMENT_STATUS_ERROR
    deployment.deleted_at = datetime.now(UTC)
    db_session.commit()
    assert delegation.live_delegate(db_session, user_id=deployment.user_id, value=header) is None
    assert delegation.list_selection(db_session, user_id=deployment.user_id, delegate_id=deployment.id) == []
