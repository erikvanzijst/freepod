"""The Hermes Agent product's catalog chart.

Every Hermes test lives in this file. Shells out to a real `helm template`;
skipped when helm is unavailable.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml


PRODUCTS = Path(__file__).resolve().parents[3] / "products"
CHART = PRODUCTS / "hermes" / "chart"
CATALOG = PRODUCTS / "catalog" / "hermes" / "hermes.yaml"

HOST = "hermes-alice.example.test"

pytestmark = [
    pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed"),
    pytest.mark.usefixtures("chart_dependencies"),
]


def _system_values() -> dict:
    return yaml.safe_load(CATALOG.read_text())["template"]["system_values"]


def _values(**overrides) -> dict:
    """What the reconciler renders for a deployment of the catalog template."""
    values = {
        **_system_values(),
        "hostname": HOST,
        "caelus": {
            "releaseId": "r-1",
            "plan": {"storageSize": "10Gi"},
            "ingress": {"enabled": True, "host": HOST, "tls": {"wildcard": True}},
            "oidc": {"issuer": "https://login.example.test", "clientId": "dep-42", "secretName": "t-oidc"},
            "ssh": {"platformPublicKey": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIIV5/SURDe/M7JtAheJuxURSGgpFB8Yfrd/LY6c9+DzR platform"},
        },
    }
    for key, value in overrides.items():
        values[key] = value
    return values


def _helm_template(tmp_path: Path, values: dict) -> subprocess.CompletedProcess:
    values_file = tmp_path / "values.yaml"
    values_file.write_text(yaml.safe_dump(values))
    return subprocess.run(
        ["helm", "template", "t", str(CHART), "-f", str(values_file)],
        capture_output=True,
        text=True,
    )


def _render(tmp_path: Path, values: dict) -> list[dict]:
    result = _helm_template(tmp_path, values)
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if isinstance(doc, dict)]


def _pod(docs: list[dict]) -> dict:
    (deployment,) = [d for d in docs if d["kind"] == "Deployment"]
    return deployment["spec"]["template"]["spec"]


def _container(pod: dict, name: str = "hermes") -> dict:
    (container,) = [c for c in pod["containers"] if c["name"] == name]
    return container


def _managed_config(docs: list[dict]) -> dict:
    (config,) = [d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == "t-managed"]
    return yaml.safe_load(config["data"]["config.yaml"])


def test_the_catalog_forces_sign_in_with_freepod_over_oidc():
    document = yaml.safe_load(CATALOG.read_text())
    auth = document["template"]["system_values"]["auth"]
    assert auth == {
        "enabled": True,
        "protocol": "oidc",
        "access": "listed",
        "oidc": {"redirectPaths": ["/auth/callback"]},
    }
    assert "auth" not in document["template"]["values_schema"]["properties"]


@pytest.mark.parametrize("auth", [
    {"enabled": False, "protocol": "oidc"},
    {"enabled": True, "protocol": "header"},
])
def test_a_render_without_oidc_sign_in_fails(tmp_path, auth):
    result = _helm_template(tmp_path, _values(auth=auth))
    assert result.returncode != 0
    assert "auth.enabled must be true and auth.protocol oidc" in result.stderr


def test_the_managed_scope_pins_the_webapp_and_its_sign_in(tmp_path):
    config = _managed_config(_render(tmp_path, _values()))
    assert config["webapp"] == {
        "enabled": True,
        "host": "0.0.0.0",
        "port": 9120,
        "public_url": f"https://{HOST}",
    }
    assert config["dashboard"]["oauth"] == {"provider": "self-hosted"}
    assert config["dashboard"]["trusted_proxies"] == ["10.42.0.0/16"]


def test_the_oidc_credentials_reach_the_managed_env_by_reference(tmp_path):
    docs = _render(tmp_path, _values())
    pod = _pod(docs)
    (init,) = pod["initContainers"]
    assert init["envFrom"] == [{"secretRef": {"name": "t-oidc"}}]
    script = init["args"][0]
    for name in ("ISSUER", "CLIENT_ID", "CLIENT_SECRET"):
        assert f"HERMES_DASHBOARD_OIDC_{name}=" in script
    mount = next(m for m in _container(pod)["volumeMounts"] if m["mountPath"] == "/etc/hermes")
    assert mount["readOnly"] is True


def test_the_chart_holds_no_oidc_credential_of_its_own(tmp_path):
    docs = _render(tmp_path, _values())
    assert not [d for d in docs if d["kind"] == "Secret"]
    pod = _pod(docs)
    for container in pod["initContainers"] + pod["containers"]:
        assert not [e for e in container.get("env", []) if "OIDC" in e["name"]]


def test_the_image_keeps_its_own_supervisor_and_privilege_drop(tmp_path):
    pod = _pod(_render(tmp_path, _values()))
    container = _container(pod)
    assert "shareProcessNamespace" not in pod
    assert "securityContext" not in pod and "securityContext" not in container
    assert "command" not in container
    assert container["args"] == ["gateway", "run"]


def test_it_runs_sandboxed_on_the_tenant_pool(tmp_path):
    pod = _pod(_render(tmp_path, _values()))
    assert pod["runtimeClassName"] == "gvisor"
    assert "hostUsers" not in pod
    assert pod["tolerations"][0]["value"] == "tenant"


def test_the_sandbox_is_reserved_in_the_containers_resources(tmp_path):
    resources = _container(_pod(_render(tmp_path, _values())))["resources"]
    assert resources["requests"]["cpu"] == "60m"
    assert resources["requests"]["memory"] == "592Mi"
    assert resources["limits"]["memory"] == "4176Mi"


def test_without_a_runtime_class_it_uses_user_namespaces(tmp_path):
    pod = _pod(_render(tmp_path, _values(runtimeClassName="")))
    assert "runtimeClassName" not in pod
    assert pod["hostUsers"] is False
    assert _container(pod)["resources"]["requests"]["memory"] == "512Mi"


def test_one_pod_owns_the_data_volume(tmp_path):
    docs = _render(tmp_path, _values())
    (deployment,) = [d for d in docs if d["kind"] == "Deployment"]
    assert deployment["spec"]["strategy"] == {"type": "Recreate"}
    (claim,) = [d for d in docs if d["kind"] == "PersistentVolumeClaim"]
    assert claim["metadata"]["name"] == "data"
    assert claim["spec"]["resources"]["requests"]["storage"] == "10Gi"
    mount = next(m for m in _container(_pod(docs))["volumeMounts"] if m["name"] == "data")
    assert mount["mountPath"] == "/opt/data"


def test_probes_use_the_unauthenticated_status_endpoint(tmp_path):
    container = _container(_pod(_render(tmp_path, _values())))
    for probe in ("startupProbe", "readinessProbe", "livenessProbe"):
        assert container[probe]["httpGet"] == {"path": "/api/status", "port": "webapp"}


def test_sftp_serves_the_whole_data_volume_read_only(tmp_path):
    sidecar = _container(_pod(_render(tmp_path, _values())), "ssh")
    (mount,) = [m for m in sidecar["volumeMounts"] if m["name"] == "data"]
    assert mount["readOnly"] is True
    assert "subPath" not in mount


def test_the_timezone_is_the_containers_local_time(tmp_path):
    container = _container(_pod(_render(tmp_path, _values(timezone="Europe/Brussels"))))
    assert container["env"] == [{"name": "TZ", "value": "Europe/Brussels"}]


def test_without_a_timezone_the_container_runs_in_utc(tmp_path):
    assert "env" not in _container(_pod(_render(tmp_path, _values())))


@pytest.mark.parametrize(("timezone", "valid"), [
    ("Europe/Amsterdam", True),
    ("America/Argentina/Buenos_Aires", True),
    ("UTC", True),
    ("Etc/GMT+5", True),
    ("Europe/Amsterdam; rm -rf /", False),
    ("../etc/passwd", False),
    ("", False),
])
def test_the_catalog_accepts_only_timezone_names(timezone, valid):
    field = yaml.safe_load(CATALOG.read_text())["template"]["values_schema"]["properties"]["timezone"]
    assert bool(re.fullmatch(field["pattern"], timezone)) is valid
