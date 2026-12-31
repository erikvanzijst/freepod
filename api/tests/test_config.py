import os
from datetime import date

import pytest
from app.config import CaelusSettings


def test_default_values(monkeypatch):
    # Remove any CAELUS_* env vars so we test true defaults
    for key in list(os.environ):
        if key.startswith("CAELUS_"):
            monkeypatch.delenv(key)
    settings = CaelusSettings(
        _env_file=None,
    )
    assert settings.database_url == "postgresql+psycopg://caelus:caelus@localhost:5432/caelus"
    assert settings.log_level == "INFO"
    assert settings.domain == ""
    assert settings.tenant_domain == ""
    assert settings.platform_domains == []
    assert settings.reserved_handles == []
    assert settings.storage_classes == []
    assert settings.storage_class is None
    assert settings.feedback_email == ""
    assert settings.feedback_per_day == 20
    assert (settings.free_allowance_cents, settings.starting_credit_cents) == (200, 1000)
    assert settings.billing_start == date(2027, 1, 1)


def test_billing_settings(monkeypatch):
    monkeypatch.setenv("CAELUS_FREE_ALLOWANCE_CENTS", "10000")
    monkeypatch.setenv("CAELUS_STARTING_CREDIT_CENTS", "0")
    monkeypatch.setenv("CAELUS_BILLING_START", "2026-12-01")
    settings = CaelusSettings(_env_file=None)
    assert (settings.free_allowance_cents, settings.starting_credit_cents) == (10000, 0)
    assert settings.billing_start == date(2026, 12, 1)

    with pytest.raises(ValueError, match="1st of a month"):
        CaelusSettings(_env_file=None, billing_start="2026-12-02")


def test_retired_hostname_settings_are_gone():
    assert "wildcard_domains" not in CaelusSettings.model_fields
    assert "reserved_hostnames" not in CaelusSettings.model_fields


def test_env_var_loading(monkeypatch):
    monkeypatch.setenv("CAELUS_DATABASE_URL", "postgresql+psycopg://user:pw@example:5432/other")
    monkeypatch.setenv("CAELUS_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("CAELUS_DOMAIN", "freepod.eu")
    settings = CaelusSettings(_env_file=None)
    assert settings.database_url == "postgresql+psycopg://user:pw@example:5432/other"
    assert settings.log_level == "DEBUG"
    assert settings.domain == "freepod.eu"


def test_list_field_json_parsing(monkeypatch):
    monkeypatch.setenv("CAELUS_PLATFORM_DOMAINS", '["freepod.eu","freepod.app"]')
    monkeypatch.setenv("CAELUS_RESERVED_HANDLES", '["www","admin"]')
    settings = CaelusSettings(_env_file=None)
    assert settings.platform_domains == ["freepod.eu", "freepod.app"]
    assert settings.reserved_handles == ["www", "admin"]


def test_storage_classes_json_parsing(monkeypatch):
    monkeypatch.setenv("CAELUS_STORAGE_CLASSES", '["ceph-freepod-dev"]')
    assert CaelusSettings(_env_file=None).storage_classes == ["ceph-freepod-dev"]


def test_storage_class_on_the_list_is_accepted(monkeypatch):
    monkeypatch.setenv("CAELUS_STORAGE_CLASSES", '["ceph-freepod-dev"]')
    monkeypatch.setenv("CAELUS_STORAGE_CLASS", "ceph-freepod-dev")
    assert CaelusSettings(_env_file=None).storage_class == "ceph-freepod-dev"


def test_storage_class_off_the_list_refuses_to_load(monkeypatch):
    monkeypatch.setenv("CAELUS_STORAGE_CLASSES", '["ceph-freepod-dev"]')
    monkeypatch.setenv("CAELUS_STORAGE_CLASS", "ceph-freepod")
    with pytest.raises(ValueError, match="'ceph-freepod'"):
        CaelusSettings(_env_file=None)


def test_var_encryption_keys_are_comma_separated(monkeypatch):
    """Unlike the other list fields, this one is not JSON.

    It arrives from a Kubernetes Secret an operator edits by hand, where a
    mistyped bracket costs the readability of every stored var. A Fernet key
    is urlsafe base64, so it never contains a comma.
    """
    monkeypatch.setenv("CAELUS_VAR_ENCRYPTION_KEYS", " newest= , older= ")
    settings = CaelusSettings(_env_file=None)
    assert settings.var_encryption_keys == ["newest=", "older="]


def test_var_encryption_keys_default_to_empty(monkeypatch):
    monkeypatch.delenv("CAELUS_VAR_ENCRYPTION_KEYS", raising=False)
    assert CaelusSettings(_env_file=None).var_encryption_keys == []


def test_tenant_db_settings_default_to_absent(monkeypatch):
    """A product that has not opted in never reads these, so nothing may
    require them at startup: an environment with no tenant cluster -- and every
    migration, test and CLI invocation -- must still construct settings."""
    for key in list(os.environ):
        if key.startswith("CAELUS_TENANT_DB_"):
            monkeypatch.delenv(key)
    settings = CaelusSettings(_env_file=None)
    assert settings.tenant_db_host == ""
    assert settings.tenant_db_admin_password == ""
    assert settings.tenant_db_pooler_host == ""
    # The names and ports are conventions, not per-environment facts, so they
    # carry defaults while the addresses and the credential do not.
    assert settings.tenant_db_port == 5432
    assert settings.tenant_db_admin_user == "caelus_admin"
    assert settings.tenant_db_maintenance_db == "postgres"
    assert settings.tenant_db_pooler_port == 6432


def test_tenant_db_settings_from_env(monkeypatch):
    monkeypatch.setenv("CAELUS_TENANT_DB_HOST", "caelus-tenant-postgres.caelus-dev.svc.cluster.local")
    monkeypatch.setenv("CAELUS_TENANT_DB_ADMIN_PASSWORD", "s3cret")
    monkeypatch.setenv("CAELUS_TENANT_DB_POOLER_HOST", "caelus-tenant-pooler.caelus-dev.svc.cluster.local")
    monkeypatch.setenv("CAELUS_TENANT_DB_POOLER_PORT", "6432")
    settings = CaelusSettings(_env_file=None)
    assert settings.tenant_db_host == "caelus-tenant-postgres.caelus-dev.svc.cluster.local"
    assert settings.tenant_db_admin_password == "s3cret"
    assert settings.tenant_db_pooler_host == "caelus-tenant-pooler.caelus-dev.svc.cluster.local"
    assert settings.tenant_db_pooler_port == 6432


def test_registry_settings_default_to_absent(monkeypatch):
    for key in list(os.environ):
        if key.startswith("CAELUS_REGISTRY_"):
            monkeypatch.delenv(key)
    settings = CaelusSettings(_env_file=None)
    assert settings.registry_host == ""
    assert settings.registry_token_issuer == ""
    assert settings.registry_signing_private_key == ""
    assert settings.registry_pull_hmac_key == ""


def test_registry_signing_key_survives_the_environment(monkeypatch):
    """The PEM arrives through a Secret's env_from, newlines and all."""
    from app.services import registry_tokens

    key = registry_tokens.generate_private_key()
    monkeypatch.setenv("CAELUS_REGISTRY_SIGNING_PRIVATE_KEY", registry_tokens.private_key_pem(key))
    loaded = registry_tokens.load_private_key(
        CaelusSettings(_env_file=None).registry_signing_private_key
    )
    assert registry_tokens.key_id(loaded.public_key()) == registry_tokens.key_id(key.public_key())


def test_environment_defaults_to_dev(monkeypatch):
    """An unconfigured platform is never production."""
    monkeypatch.delenv("CAELUS_ENVIRONMENT", raising=False)
    assert CaelusSettings(_env_file=None).environment == "dev"


def test_environment_from_env(monkeypatch):
    monkeypatch.setenv("CAELUS_ENVIRONMENT", "prod")
    assert CaelusSettings(_env_file=None).environment == "prod"


def test_static_path_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CAELUS_STATIC_PATH", str(tmp_path))
    settings = CaelusSettings(_env_file=None)
    assert settings.static_path == tmp_path


def test_legacy_database_url_not_read(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://old-host/old-db")
    monkeypatch.delenv("CAELUS_DATABASE_URL", raising=False)
    settings = CaelusSettings(_env_file=None)
    assert settings.database_url == "postgresql+psycopg://caelus:caelus@localhost:5432/caelus"


def test_get_settings_is_cached():
    from app.config import get_settings

    get_settings.cache_clear()
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
    get_settings.cache_clear()


def test_usage_tenant_db_namespace(monkeypatch):
    monkeypatch.delenv("CAELUS_USAGE_TENANT_DB_NAMESPACE", raising=False)
    assert CaelusSettings(_env_file=None).usage_tenant_db_namespace == ""

    monkeypatch.setenv("CAELUS_USAGE_TENANT_DB_NAMESPACE", "caelus-dev")
    assert CaelusSettings(_env_file=None).usage_tenant_db_namespace == "caelus-dev"


def test_usage_bucket_namespace(monkeypatch):
    monkeypatch.delenv("CAELUS_USAGE_BUCKET_NAMESPACE", raising=False)
    assert CaelusSettings(_env_file=None).usage_bucket_namespace == ""

    monkeypatch.setenv("CAELUS_USAGE_BUCKET_NAMESPACE", "caelus-garage-dev")
    assert CaelusSettings(_env_file=None).usage_bucket_namespace == "caelus-garage-dev"


def test_feedback_email_from_env(monkeypatch):
    monkeypatch.setenv("CAELUS_FEEDBACK_EMAIL", "feedback@example.com")
    assert CaelusSettings(_env_file=None).feedback_email == "feedback@example.com"


def test_the_build_cache_pool_is_off_by_default(monkeypatch):
    for name in (
        "CAELUS_BUILD_CACHE_VOLUMES", "CAELUS_BUILD_CACHE_STORAGE_CLASS",
        "CAELUS_BUILD_CACHE_MAX_USED", "CAELUS_BUILD_CACHE_RESERVED",
        "CAELUS_BUILD_CACHE_MIN_FREE", "CAELUS_BUILD_SEED_DEADLINE_SECONDS",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = CaelusSettings(_env_file=None)

    assert settings.build_cache_volumes == 0
    assert settings.build_cache_storage_class == "local-path"
    assert (
        settings.build_cache_max_used, settings.build_cache_reserved, settings.build_cache_min_free
    ) == (6_000_000_000, 2_000_000_000, 10_000_000_000)
    assert settings.build_seed_deadline_seconds == 600


def test_the_build_cache_pool_is_set_from_the_environment(monkeypatch):
    monkeypatch.setenv("CAELUS_BUILD_CACHE_VOLUMES", "2")
    monkeypatch.setenv("CAELUS_BUILD_CACHE_STORAGE_CLASS", "fast")
    monkeypatch.setenv("CAELUS_BUILD_CACHE_MAX_USED", "8GB")
    monkeypatch.setenv("CAELUS_BUILD_CACHE_MIN_FREE", "12000000000")
    settings = CaelusSettings(_env_file=None)

    assert settings.build_cache_volumes == 2
    assert settings.build_cache_storage_class == "fast"
    assert settings.build_cache_max_used == 8_000_000_000
    assert settings.build_cache_min_free == 12_000_000_000
