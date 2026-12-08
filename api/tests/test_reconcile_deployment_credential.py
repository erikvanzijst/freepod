"""The reconciler publishes a deployment credential for a template that grants
scopes, names it to the chart by Secret only, and removes it once the grant is
gone (`deployment-credentials`, `deployment-credential-chart-contract`)."""

from __future__ import annotations

import base64
import json
import logging

import pytest

from app.config import CaelusSettings
from app.models import (
    BillingInterval,
    DeploymentReconcileJobORM,
    DeploymentCreate,
    DeploymentORM,
    PlanORM,
    PlanTemplateVersionORM,
    ProductORM,
)
from app.models.core import _utcnow
from app.services import deployment_credentials, deployments, products, template_values, templates
from app.services.jobs import JobService
from app.services.reconcile import DeploymentReconciler
from sqlmodel import select
from tests.conftest import make_accepted_user
from tests.provisioner_utils import FakeProvisioner
from tests.test_reconcile_object_storage import _helm_values

KEY_OLD = bytes(range(32))
KEY_NEW = bytes(range(100, 132))
KEYRING = "d1:" + base64.b64encode(KEY_OLD).decode()
ROTATED = "d2:" + base64.b64encode(KEY_NEW).decode() + "," + KEYRING
GRANT = {"scopes": ["deployments:write", "git:write"]}


def _configure(monkeypatch, **overrides) -> CaelusSettings:
    settings = CaelusSettings(
        _env_file=None,
        **{
            "tls_cluster_issuer": "letsencrypt-http",
            "domain": "freepod.eu",
            "environment": "prod",
            "deployment_credential_keys": KEYRING,
            **overrides,
        },
    )
    monkeypatch.setattr("app.services.reconcile.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.deployment_credentials.get_settings", lambda: settings)
    return settings


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    _configure(monkeypatch)


def _template(db_session, product_id: int, *, api: dict | None, version: str = "1.0.0") -> int:
    system_values: dict = {"replicas": 1}
    if api is not None:
        system_values["api"] = api
    return templates.create_template(
        db_session,
        payload=templates.ProductTemplateVersionCreate(
            product_id=product_id,
            chart_ref="oci://example/chart",
            chart_version=version,
            system_values_json=system_values,
            values_schema_json={
                "type": "object",
                "properties": {
                    "api": {
                        "type": "object",
                        "properties": {"scopes": {"type": "array", "items": {"type": "string"}}},
                        "additionalProperties": False,
                    },
                    "caelus": {"type": "object"},
                },
                "additionalProperties": False,
            },
        ),
    ).id


def _seed(db_session, *, api: dict | None, user_values: dict | None = None) -> DeploymentORM:
    user = make_accepted_user(db_session, "studio-owner@example.com")
    product = products.create_product(
        db_session, payload=products.ProductCreate(name="studio-product", description="d")
    )
    template_id = _template(db_session, product.id, api=api)
    product_orm = db_session.get(ProductORM, product.id)
    product_orm.template_id = template_id
    db_session.add(product_orm)
    db_session.commit()

    plan = PlanORM(name="plan", product_id=product.id, created_at=_utcnow())
    db_session.add(plan)
    db_session.flush()
    ptv = PlanTemplateVersionORM(
        plan_id=plan.id, price_cents=0, billing_interval=BillingInterval.MONTHLY, created_at=_utcnow()
    )
    db_session.add(ptv)
    db_session.flush()
    plan.template_id = ptv.id
    db_session.commit()

    deployment_id = deployments.create_deployment(
        db_session,
        payload=DeploymentCreate(
            user_id=user.id,
            desired_template_id=template_id,
            user_values_json=user_values or {},
            plan_template_id=ptv.id,
        ),
    ).deployment.id
    return db_session.get(DeploymentORM, deployment_id)


def _reconcile(db_session, deployment: DeploymentORM, provisioner: FakeProvisioner | None = None):
    """Reconcile as the worker would, finishing the queued job."""
    provisioner = provisioner or FakeProvisioner()
    DeploymentReconciler(session=db_session, provisioner=provisioner).reconcile(deployment.id)
    for job in db_session.exec(
        select(DeploymentReconcileJobORM).where(DeploymentReconcileJobORM.deployment_id == deployment.id)
    ).all():
        JobService(db_session).mark_job_done(job_id=job.id)
    return provisioner


def _published(provisioner: FakeProvisioner) -> list[tuple[int, dict]]:
    return [
        (i, call[1])
        for i, call in enumerate(provisioner.calls)
        if call[0] == "upsert_secret" and call[1]["name"].endswith("-freepod-credential")
    ]


def _removals(provisioner: FakeProvisioner) -> list[tuple[int, dict]]:
    return [
        (i, call[1])
        for i, call in enumerate(provisioner.calls)
        if call[0] == "delete_secrets_by_label"
        and "caelus.dev/component=deployment-credential" in call[1]["selector"]
    ]


def _helm_at(provisioner: FakeProvisioner) -> int:
    return next(i for i, call in enumerate(provisioner.calls) if call[0] == "helm_upgrade_install")


def _record(secret: dict) -> dict:
    return json.loads(secret["string_data"]["credential.json"])


def test_a_granting_template_publishes_before_helm(db_session, caplog):
    deployment = _seed(db_session, api=GRANT)
    caplog.set_level(logging.DEBUG)
    provisioner = _reconcile(db_session, deployment)

    [(published_at, secret)] = _published(provisioner)
    assert published_at < _helm_at(provisioner)
    assert secret["name"] == f"{deployment.name}-freepod-credential"
    assert secret["namespace"] == deployment.namespace
    assert secret["labels"] == {
        "app.kubernetes.io/managed-by": "caelus",
        "app.kubernetes.io/instance": deployment.name,
        "caelus.dev/component": "deployment-credential",
    }
    credential = deployment_credentials.derive(KEY_OLD, deployment.id, deployment.user_id, 1)
    assert _record(secret) == {
        "environment": "prod",
        "token_endpoint": "https://freepod.eu/api/oauth/token",
        "request": {
            "grant_type": "client_credentials",
            "client_id": str(deployment.id),
            "client_secret": credential,
        },
    }

    values = _helm_values(provisioner)
    assert values["caelus"]["api"] == {
        "secretName": f"{deployment.name}-freepod-credential",
        "environment": "prod",
    }
    assert credential not in json.dumps(values)
    assert credential not in caplog.text
    assert _removals(provisioner) == []


def test_a_user_value_cannot_opt_in(db_session):
    deployment = _seed(db_session, api=None, user_values={"api": GRANT})
    provisioner = _reconcile(db_session, deployment)
    assert _published(provisioner) == []
    assert "api" not in _helm_values(provisioner).get("caelus", {})


@pytest.mark.parametrize("api", [{"scopes": []}, None], ids=["empty grant", "no grant"])
def test_no_grant_publishes_nothing(db_session, api):
    deployment = _seed(db_session, api=api)
    provisioner = _reconcile(db_session, deployment)
    assert _published(provisioner) == []
    assert "api" not in _helm_values(provisioner).get("caelus", {})


def test_an_unconfigured_environment_publishes_nothing_and_warns(db_session, monkeypatch, caplog):
    _configure(monkeypatch, deployment_credential_keys="")
    deployment = _seed(db_session, api=GRANT)
    caplog.set_level(logging.WARNING)
    provisioner = _reconcile(db_session, deployment)
    assert _published(provisioner) == []
    assert "api" not in _helm_values(provisioner).get("caelus", {})
    assert "no credential keyring" in caplog.text


def test_a_new_release_rewrites_the_secret_with_the_new_number(db_session):
    deployment = _seed(db_session, api=GRANT)
    _reconcile(db_session, deployment)

    template_id = _template(db_session, deployment.desired_template.product_id, api=GRANT, version="1.0.1")
    deployments.update_deployment(
        db_session,
        deployments.DeploymentUpdate(id=deployment.id, user_id=deployment.user_id, desired_template_id=template_id),
    )
    db_session.refresh(deployment)
    assert deployment.desired_release.number == 2

    [(_, secret)] = _published(_reconcile(db_session, deployment))
    assert _record(secret)["request"]["client_secret"] == deployment_credentials.derive(
        KEY_OLD, deployment.id, deployment.user_id, 2
    )


def test_a_reconcile_after_a_key_rotation_republishes_under_the_new_key(db_session, monkeypatch):
    deployment = _seed(db_session, api=GRANT)
    _reconcile(db_session, deployment)
    _configure(monkeypatch, deployment_credential_keys=ROTATED)
    [(_, secret)] = _published(_reconcile(db_session, deployment))
    assert _record(secret)["request"]["client_secret"] == deployment_credentials.derive(
        KEY_NEW, deployment.id, deployment.user_id, 1
    )


def test_user_values_cannot_shadow_the_injected_block(db_session):
    merged = template_values.merge_values_scoped(
        {},
        {"caelus": {"api": {"secretName": "stolen", "environment": "dev"}}},
        DeploymentReconciler._build_credential_overrides("studio-freepod-credential"),
    )
    assert merged["caelus"]["api"] == {"secretName": "studio-freepod-credential", "environment": "prod"}


def _drop_grant(db_session, deployment: DeploymentORM) -> None:
    template_id = _template(db_session, deployment.desired_template.product_id, api=None, version="1.0.1")
    deployments.update_deployment(
        db_session,
        deployments.DeploymentUpdate(id=deployment.id, user_id=deployment.user_id, desired_template_id=template_id),
    )
    db_session.refresh(deployment)


def test_dropping_the_grant_removes_the_secret_after_helm(db_session):
    deployment = _seed(db_session, api=GRANT)
    assert len(_published(_reconcile(db_session, deployment))) == 1

    _drop_grant(db_session, deployment)
    provisioner = _reconcile(db_session, deployment)
    assert _published(provisioner) == []
    assert "api" not in _helm_values(provisioner).get("caelus", {})
    [(removal_at, removal)] = _removals(provisioner)
    assert removal_at > _helm_at(provisioner)
    assert removal["namespace"] == deployment.namespace
    assert f"app.kubernetes.io/instance={deployment.name}" in removal["selector"]


def test_a_failed_helm_keeps_the_secret(db_session):
    deployment = _seed(db_session, api=GRANT)
    _reconcile(db_session, deployment)

    _drop_grant(db_session, deployment)
    provisioner = FakeProvisioner()
    provisioner.raise_on_upgrade = RuntimeError("helm upgrade failed")
    _reconcile(db_session, deployment, provisioner)
    assert _removals(provisioner) == []
