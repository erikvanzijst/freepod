"""A deployment's own storage limits (deployment-storage-limits)."""

from __future__ import annotations

from uuid import UUID

import pytest
from pydantic import ValidationError

from app.config import CaelusSettings, get_settings
from app.models import DeploymentORM, ProductORM
from tests.conftest import auth_header, create_user

EMAIL = "limits@example.com"


def _create(client, db_session, system_values: dict, *, claim: str | None = None, **payload):
    user_id = create_user(client, EMAIL)["id"]
    product_id = client.post("/api/products", json={"name": "app", "description": "d"}).json()["id"]
    template_id = client.post(
        f"/api/products/{product_id}/templates",
        json={
            "chart_ref": "oci://example/chart",
            "chart_version": "1.0.0",
            "system_values_json": system_values,
        },
    ).json()["id"]
    client.put(f"/api/products/{product_id}", json={"template_id": template_id})
    db_session.get(ProductORM, product_id).disk_claim = claim
    db_session.commit()
    return client.post(
        f"/api/users/{user_id}/deployments",
        json={"desired_template_id": template_id, **payload},
        headers=auth_header(EMAIL),
    )


def _limits(db_session, resp) -> tuple[int | None, int | None, int | None]:
    assert resp.status_code == 201, resp.text
    row = db_session.get(DeploymentORM, UUID(resp.json()["deployment"]["id"]))
    return row.disk_limit_bytes, row.database_limit_bytes, row.object_limit_bytes


@pytest.fixture
def disk_default(monkeypatch):
    monkeypatch.setenv("CAELUS_DEFAULT_DISK_LIMIT_BYTES", str(3 * 2**30))
    get_settings.cache_clear()
    yield 3 * 2**30
    monkeypatch.undo()
    get_settings.cache_clear()


GIB = 1024**3
DEVELOPER = {"objectStorage": {"enabled": True}, "relationalStorage": {"enabled": True}}


def test_creating_records_the_default_disk_limit(client, db_session, disk_default):
    """Recorded rather than resolved later, so that changing a default changes no app."""
    assert _limits(db_session, _create(client, db_session, {}, claim="library")) == (disk_default, None, None)


def test_an_app_without_a_claim_has_no_disk_limit(client, db_session):
    assert _limits(db_session, _create(client, db_session, {})) == (None, None, None)


def test_an_app_with_a_database_and_a_bucket_records_both(client, db_session):
    assert _limits(db_session, _create(client, db_session, DEVELOPER)) == (None, GIB, 10 * GIB)


def test_an_account_without_a_payment_method_gets_the_free_limits(client, db_session, monkeypatch):
    for name, size in (("DISK", 5 * GIB), ("DATABASE", GIB // 4), ("OBJECT", GIB)):
        monkeypatch.setenv(f"CAELUS_FREE_{name}_LIMIT_BYTES", str(size))
    get_settings.cache_clear()
    try:
        resp = _create(client, db_session, DEVELOPER, claim="library")
        assert _limits(db_session, resp) == (5 * GIB, GIB // 4, GIB)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize("field", ["disk_limit_bytes", "plan_template_id"])
def test_a_create_cannot_name_a_limit_or_a_plan(client, db_session, field):
    assert _create(client, db_session, {}, **{field: 1}).status_code == 422


@pytest.mark.parametrize("kind", ["disk", "database", "object"])
def test_a_default_limit_must_be_positive(kind):
    with pytest.raises(ValidationError):
        CaelusSettings(**{f"default_{kind}_limit_bytes": 0}, _env_file=None)


def test_settings_this_version_does_not_know_are_ignored(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("CAELUS_MOLLIE_API_KEY=test\n")
    monkeypatch.setenv("CAELUS_MOLLIE_REDIRECT_URL", "https://example.test")
    assert not hasattr(CaelusSettings(_env_file=env_file), "mollie_api_key")
