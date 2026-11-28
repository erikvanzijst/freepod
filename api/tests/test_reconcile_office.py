"""The reconciler makes an office-enabled deployment a tenant of the shared
Document Server: its derived secret in its own namespace and in the office
namespace before Helm runs, references only in the values, and both gone once
it no longer opts in or is deleted."""

from __future__ import annotations

import json

import pytest

from app.config import CaelusSettings
from app.models import (
    BillingInterval,
    DeploymentCreate,
    DeploymentORM,
    PlanORM,
    PlanTemplateVersionORM,
    ProductORM,
)
from app.models.core import _utcnow
from app.services import deployments, office, products, template_values, templates
from app.services.reconcile import DeploymentReconciler
from tests.conftest import make_accepted_user
from tests.provisioner_utils import FakeProvisioner
from tests.test_reconcile_object_storage import _helm_values

OFFICE_NS = "caelus-office-test"


def _office_settings(**overrides) -> CaelusSettings:
    values = {
        "tls_cluster_issuer": "letsencrypt-http",
        "domain": "example.test",
        "office_namespace": OFFICE_NS,
        "office_base_domain": "office.example.test",
        "office_tenant_key": "k" * 48,
        **overrides,
    }
    return CaelusSettings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    settings = _office_settings()
    monkeypatch.setattr("app.services.reconcile.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.office.get_settings", lambda: settings)


def _seed(db_session, *, office_values: dict | None) -> DeploymentORM:
    user = make_accepted_user(db_session, "office-user@example.com")
    product = products.create_product(
        db_session, payload=products.ProductCreate(name="office-product", description="d")
    )
    system_values: dict = {"replicas": 1}
    if office_values is not None:
        system_values["office"] = office_values
    template = templates.create_template(
        db_session,
        payload=templates.ProductTemplateVersionCreate(
            product_id=product.id,
            chart_ref="oci://example/chart",
            chart_version="1.2.3",
            system_values_json=system_values,
            values_schema_json={
                "type": "object",
                "properties": {"host": {"type": "string", "title": "hostname"}},
                "additionalProperties": False,
            },
        ),
    )
    product_orm = db_session.get(ProductORM, product.id)
    product_orm.template_id = template.id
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
            desired_template_id=template.id,
            user_values_json={"host": "docs.example.test"},
            plan_template_id=ptv.id,
        ),
    ).deployment.id
    return db_session.get(DeploymentORM, deployment_id)


def _reconcile(db_session, deployment: DeploymentORM) -> FakeProvisioner:
    provisioner = FakeProvisioner()
    DeploymentReconciler(session=db_session, provisioner=provisioner).reconcile(deployment.id)
    return provisioner


def _secrets(provisioner: FakeProvisioner) -> list[tuple[int, dict]]:
    return [
        (i, call[1])
        for i, call in enumerate(provisioner.calls)
        if call[0] == "upsert_secret"
        and (call[1]["namespace"] == OFFICE_NS or call[1]["name"].endswith("-office"))
    ]


def _removals(provisioner: FakeProvisioner) -> list[dict]:
    return [
        call[1]
        for call in provisioner.calls
        if call[0] == "delete_secrets_by_label"
        and (call[1]["namespace"] == OFFICE_NS or "caelus.dev/component=office" in call[1]["selector"])
    ]


def test_enabled_publishes_the_tenant_secret_twice_before_helm(db_session):
    deployment = _seed(db_session, office_values={"enabled": True})
    provisioner = _reconcile(db_session, deployment)

    [(tenant_at, tenant), (own_at, own)] = _secrets(provisioner)
    helm_at = next(i for i, call in enumerate(provisioner.calls) if call[0] == "helm_upgrade_install")
    secret = office.tenant_secret(deployment.id)
    assert tenant_at < helm_at and own_at < helm_at

    assert tenant["namespace"] == OFFICE_NS
    assert tenant["name"] == f"tenant-{deployment.id}"
    assert tenant["string_data"] == {"secret.key": secret}
    assert tenant["labels"]["caelus.dev/office-tenant"] == "true"
    assert tenant["labels"]["caelus.dev/deployment-id"] == str(deployment.id)
    assert tenant["annotations"] == {"k8s-sidecar-target-directory": str(deployment.id)}

    assert own["namespace"] == deployment.namespace
    assert own["name"] == f"{deployment.name}-office"
    assert own["string_data"] == {"OFFICE_JWT_SECRET": secret}

    values = _helm_values(provisioner)
    assert values["caelus"]["office"] == {
        "url": f"https://{deployment.id}.office.example.test/",
        "secretName": f"{deployment.name}-office",
    }
    assert secret not in json.dumps(values)
    assert _removals(provisioner) == []


def test_secrets_differ_per_deployment():
    a, b = office.tenant_secret("00000000-0000-0000-0000-000000000001"), office.tenant_secret(
        "00000000-0000-0000-0000-000000000002"
    )
    assert a != b and len(a) >= 43


@pytest.mark.parametrize("office_values", [None, {"enabled": False}, {"enabled": "true"}])
def test_not_enabled_publishes_nothing_and_removes_both(db_session, office_values):
    deployment = _seed(db_session, office_values=office_values)
    provisioner = _reconcile(db_session, deployment)
    assert _secrets(provisioner) == []
    assert "office" not in _helm_values(provisioner).get("caelus", {})
    removals = _removals(provisioner)
    assert {r["namespace"] for r in removals} == {OFFICE_NS, deployment.namespace}
    helm_at = [c[0] for c in provisioner.calls].index("helm_upgrade_install")
    assert all(provisioner.calls.index(("delete_secrets_by_label", r)) > helm_at for r in removals)


def test_unconfigured_environment_publishes_nothing(db_session, monkeypatch):
    settings = _office_settings(office_tenant_key="")
    monkeypatch.setattr("app.services.reconcile.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.office.get_settings", lambda: settings)
    deployment = _seed(db_session, office_values={"enabled": True})
    provisioner = _reconcile(db_session, deployment)
    assert _secrets(provisioner) == []
    assert "office" not in _helm_values(provisioner).get("caelus", {})


def test_delete_removes_the_tenant_secret(db_session):
    deployment = _seed(db_session, office_values={"enabled": True})
    _reconcile(db_session, deployment)
    deployment.deleted_at = _utcnow()
    db_session.add(deployment)
    db_session.commit()
    provisioner = _reconcile(db_session, deployment)
    [removal] = _removals(provisioner)
    assert removal["namespace"] == OFFICE_NS
    assert removal["selector"] == f"caelus.dev/office-tenant=true,caelus.dev/deployment-id={deployment.id}"


def test_user_values_cannot_shadow_the_injected_block(db_session):
    deployment = _seed(db_session, office_values={"enabled": True})
    merged = template_values.merge_values_scoped(
        {},
        {"caelus": {"office": {"url": "https://evil.example/", "secretName": "stolen"}}},
        DeploymentReconciler._build_office_overrides(deployment, "docs-office"),
    )
    assert merged["caelus"]["office"] == {
        "url": f"https://{deployment.id}.office.example.test/",
        "secretName": "docs-office",
    }
