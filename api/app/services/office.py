"""Tenants of the environment's shared Document Server (tf/app/office).

A deployment whose template's system values set ``office.enabled`` is one
tenant. Its editor host is ``<deployment id>.<office base domain>``, which is
how the Document Server tells tenants apart, and its secret is derived from the
deployment ID, so nothing is stored. The reconciler publishes the secret twice:
in the deployment's namespace for the chart, and in the office namespace, where
the Document Server's sidecar writes it to ``tenants/<deployment id>/secret.key``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from uuid import UUID

from app.config import get_settings
from app.models import ProductTemplateVersionORM

SECRET_PREFIX = "office-tenant:v1:"

# The sidecar writes each Secret's keys into the directory this names.
TARGET_DIRECTORY_ANNOTATION = "k8s-sidecar-target-directory"
DEPLOYMENT_LABEL = "caelus.dev/deployment-id"


def is_enabled(template: ProductTemplateVersionORM) -> bool:
    """Whether the product opts in. System values only, like object storage."""
    office = (template.system_values_json or {}).get("office")
    return isinstance(office, dict) and office.get("enabled") is True


def is_configured() -> bool:
    settings = get_settings()
    return bool(settings.office_namespace and settings.office_base_domain and settings.office_tenant_key)


def tenant_secret(deployment_id: UUID) -> str:
    mac = hmac.new(
        get_settings().office_tenant_key.encode(),
        (SECRET_PREFIX + str(deployment_id)).encode(),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def editor_url(deployment_id: UUID) -> str:
    return f"https://{deployment_id}.{get_settings().office_base_domain}/"


def tenant_secret_name(deployment_id: UUID) -> str:
    """The Secret in the office namespace."""
    return f"tenant-{deployment_id}"


def tenant_selector(deployment_id: UUID) -> str:
    return f"{get_settings().office_tenant_label}=true,{DEPLOYMENT_LABEL}={deployment_id}"
