"""Render the `custom` chart and assert the object-storage contract it exposes.

Shells out to a real `helm template`, so these assert what Helm actually
produces — including schema validation, which is the half a Go-template unit
test would miss. Skipped when helm is unavailable; CI runs inside the dev
container, which has it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import yaml

from app.services.template_values import merge_values_scoped

CHART = Path(__file__).resolve().parents[2] / "products" / "custom" / "chart"
DIGEST = "sha256:" + "a" * 64

pytestmark = [
    pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed"),
    pytest.mark.usefixtures("chart_dependencies"),
]


def _render(**values: str) -> list[dict]:
    args = ["helm", "template", "t", str(CHART)]
    for key, value in values.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def _app_container(docs: list[dict]) -> dict:
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    return deployment["spec"]["template"]["spec"]["containers"][0]


def _pod_spec(docs: list[dict]) -> dict:
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    return deployment["spec"]["template"]["spec"]


BASE = {
    "hostname": "app.example.test",
    "caelus__owner__id": "1",
    "caelus__registry__prefix": "cr.test.example/u",
    "caelus__registry__pullSecret": "t-registry-pull",
}
VARS = {"caelus__vars__secretName": "custom-user-app-abc123-vars"}
STORAGE = {
    "objectStorage__enabled": "true",
    "caelus__objectStorage__bucket": "dep-11115310-fc46-4ef4-8808-654a6b7a68f6",
    "caelus__objectStorage__endpoint": "https://blob.example.invalid",
    "caelus__objectStorage__region": "garage",
    "caelus__objectStorage__secretName": "custom-user-app-abc123-object-storage",
}


DATABASE = {
    "relationalStorage__enabled": "true",
    "caelus__database__host": "caelus-tenant-pooler.caelus-dev.svc.cluster.local",
    "caelus__database__port": "6432",
    "caelus__database__name": "dpl_11115310fc464ef48808654a6b7a68f6",
    "caelus__database__user": "dpl_11115310fc464ef48808654a6b7a68f6",
    "caelus__database__secretName": "custom-user-app-abc123-database",
}


def test_renders_without_storage_and_projects_nothing():
    """A product that has not opted in renders exactly as it did before."""
    container = _app_container(_render(**BASE))
    assert "envFrom" not in container
    # PORT is still injected; the storage block is additive, not a replacement.
    assert {"name": "PORT", "value": "8080"} in container["env"]


def test_the_app_knows_its_own_deployment():
    container = _app_container(_render(**BASE, caelus__deployment__id="0b9c7a52"))
    assert {"name": "FREEPOD_DEPLOYMENT_ID", "value": "0b9c7a52"} in container["env"]


def test_without_a_deployment_id_none_is_set():
    assert all(e["name"] != "FREEPOD_DEPLOYMENT_ID" for e in _app_container(_render(**BASE))["env"])


def test_renders_with_storage_and_projects_the_secret():
    container = _app_container(_render(**BASE, **STORAGE, image=f"1@{DIGEST}"))
    assert container["envFrom"] == [
        {"secretRef": {"name": "custom-user-app-abc123-object-storage"}}
    ]


def test_storage_enabled_without_a_secret_name_fails_loudly():
    """A reconciler bug must surface as a deployment error naming the missing
    value, not as a pod that silently starts with no credentials."""
    args = ["helm", "template", "t", str(CHART)]
    for key, value in {**BASE, "objectStorage__enabled": "true"}.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0
    assert "caelus.objectStorage.secretName is required" in result.stderr


def test_renders_with_a_database_and_projects_the_secret():
    container = _app_container(_render(**BASE, **DATABASE, image=f"1@{DIGEST}"))
    assert container["envFrom"] == [
        {"secretRef": {"name": "custom-user-app-abc123-database"}}
    ]


def test_renders_without_a_database_and_projects_nothing():
    assert "envFrom" not in _app_container(_render(**BASE))


def test_a_database_without_a_secret_name_fails_loudly():
    args = ["helm", "template", "t", str(CHART)]
    for key, value in {**BASE, "relationalStorage__enabled": "true"}.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0
    assert "caelus.database.secretName is required" in result.stderr


def test_both_storages_project_in_a_stable_order():
    """Vars first, then the platform's own sources: a tenant var named like an
    injected credential cannot displace it."""
    container = _app_container(
        _render(**BASE, **VARS, **STORAGE, **DATABASE, image=f"1@{DIGEST}")
    )
    assert [next(iter(e["secretRef"]["name"].rsplit("-", 1)[1:])) for e in container["envFrom"]] == [
        "vars",
        "storage",
        "database",
    ]


def test_the_schema_rejects_an_unknown_sibling_of_the_opt_in():
    """`relationalStorage` is closed, so a typo is a rollout error rather than
    a flag that silently does nothing."""
    args = ["helm", "template", "t", str(CHART)]
    for key, value in {**BASE, "relationalStorage__enabledd": "true"}.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0
    assert "relationalStorage" in result.stderr


def test_renders_without_vars_and_projects_nothing():
    """No vars, no `envFrom` source: a chart that needs them fails visibly
    rather than rendering an environment that silently provides nothing."""
    assert "envFrom" not in _app_container(_render(**BASE))


def test_renders_with_vars_and_projects_the_secret():
    container = _app_container(_render(**BASE, **VARS))
    assert container["envFrom"] == [
        {"secretRef": {"name": "custom-user-app-abc123-vars"}}
    ]


def test_a_var_cannot_displace_a_platform_injected_variable():
    """Ordering, not trust: a later `envFrom` source overrides an earlier one,
    and an explicit `env` entry beats every `envFrom`. So the tenant's vars go
    first and the platform's sources after them.

    Defense in depth beside the API's reserved-name rejection. Neither is a
    privilege boundary -- a tenant shadowing their own pod's variables harms
    only their own pod -- but the failure it prevents is hard to diagnose.
    """
    container = _app_container(_render(**BASE, **VARS, **STORAGE, image=f"1@{DIGEST}"))

    assert container["envFrom"] == [
        {"secretRef": {"name": "custom-user-app-abc123-vars"}},
        {"secretRef": {"name": "custom-user-app-abc123-object-storage"}},
    ]
    # PORT is set explicitly, which outranks every envFrom source whatever
    # order they are in.
    assert {"name": "PORT", "value": "8080"} in container["env"]


def test_no_service_account_token_is_mounted():
    """Defense in depth: the tenant image is untrusted code and has no business
    talking to the Kubernetes API."""
    assert _pod_spec(_render(**BASE))["automountServiceAccountToken"] is False
    assert _pod_spec(_render(**BASE, **STORAGE))["automountServiceAccountToken"] is False


def test_the_pod_runs_in_its_own_user_namespace():
    assert _pod_spec(_render(**BASE))["hostUsers"] is False
    assert _pod_spec(_render(**BASE, image=f"1@{DIGEST}", **DATABASE))["hostUsers"] is False


def test_without_a_runtime_class_the_pod_uses_the_default_runtime():
    assert "runtimeClassName" not in _pod_spec(_render(**BASE))


def test_a_sandboxed_pod_names_its_runtime_class_and_no_user_namespace():
    """gVisor doesn't support pod user namespaces: a pod asking for both never starts."""
    pod = _pod_spec(_render(**BASE, runtimeClassName="gvisor"))

    assert pod["runtimeClassName"] == "gvisor"
    assert "hostUsers" not in pod


def test_without_a_runtime_class_the_app_container_reserves_only_its_own_resources():
    resources = _app_container(_render(**BASE))["resources"]

    assert resources["requests"] == {"cpu": "10m", "memory": "128Mi", "ephemeral-storage": "0"}
    assert resources["limits"] == {"memory": "8Gi", "ephemeral-storage": "5Gi"}


def test_a_sandboxed_app_container_also_reserves_the_sandbox():
    """The sandbox is part of the app's requests, so the app is billed for it."""
    resources = _app_container(_render(**BASE, runtimeClassName="gvisor"))["resources"]

    assert resources["requests"] == {"cpu": "20m", "memory": "208Mi", "ephemeral-storage": "0"}
    assert resources["limits"] == {"memory": "8272Mi", "ephemeral-storage": "5Gi"}


def test_the_sandbox_is_added_to_quantities_in_any_unit():
    resources = _app_container(
        _render(
            **BASE,
            runtimeClassName="gvisor",
            resources__requests__cpu="0.25",
            resources__requests__memory="1.5Gi",
            resources__limits__cpu="2",
            resources__limits__memory="1G",
        )
    )["resources"]

    assert resources["requests"]["cpu"] == "260m"
    assert resources["requests"]["memory"] == "1616Mi"
    assert resources["limits"]["cpu"] == "2010m"
    assert resources["limits"]["memory"] == str(10**9 + 80 * 2**20)


def test_the_app_container_caps_its_ephemeral_storage_without_reserving_it():
    resources = _app_container(_render(**BASE))["resources"]

    assert resources["limits"]["ephemeral-storage"] == "5Gi"
    assert resources["requests"]["ephemeral-storage"] == "0"


def test_a_node_pool_is_preferred_and_tolerated_but_not_required():
    pod = _pod_spec(_render(**BASE, nodePool="tenant"))

    assert pod["tolerations"] == [
        {"key": "caelus.dev/node-pool", "operator": "Equal", "value": "tenant", "effect": "NoSchedule"}
    ]
    node_affinity = pod["affinity"]["nodeAffinity"]
    assert "requiredDuringSchedulingIgnoredDuringExecution" not in node_affinity
    (preferred,) = node_affinity["preferredDuringSchedulingIgnoredDuringExecution"]
    assert preferred["preference"]["matchExpressions"] == [
        {"key": "caelus.dev/node-pool", "operator": "In", "values": ["tenant"]}
    ]


def test_without_a_node_pool_the_pod_schedules_like_any_other():
    pod = _pod_spec(_render(**BASE))

    assert "tolerations" not in pod
    assert "affinity" not in pod


def test_catalog_system_values_are_valid_values_for_this_chart():
    """`system_values` ARE the chart's default Helm values — the catalog's are
    handed to `helm upgrade` verbatim — so anything the catalog declares must
    satisfy the chart's own `values.schema.json`.

    This is the check that was missing when a platform-only flag was put at the
    top level of `system_values`: every unit test passed, and the first thing to
    notice was `helm upgrade` on a real deployment, rejecting it with
    `additional properties 'object_storage' not allowed`.
    """
    catalog = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "products" / "catalog" / "custom" / "custom.yaml").read_text()
    )

    # Exactly what the reconciler hands to `helm upgrade`: catalog system values
    # as defaults, then the tenant's values, then the system overrides last.
    merged = merge_values_scoped(
        catalog["template"]["system_values"],
        {"hostname": "app.example.test", "image": f"1@{DIGEST}"},
        {
            "caelus": {
                "owner": {"id": 1, "email": "t@example.test"},
                "registry": {"prefix": "cr.test.example/u", "pullSecret": "t-registry-pull"},
                "plan": {"storageBytes": 1073741824, "storageSize": "1Gi"},
                "ingress": {
                    "enabled": True,
                    "host": "app.example.test",
                    "tls": {"wildcard": True},
                },
                "objectStorage": {
                    "bucket": "dep-11115310-fc46-4ef4-8808-654a6b7a68f6",
                    "endpoint": "https://blob.example.invalid",
                    "region": "garage",
                    "secretName": "custom-user-app-abc123-object-storage",
                },
                "database": {
                    "host": "caelus-tenant-pooler.caelus-dev.svc.cluster.local",
                    "port": 6432,
                    "name": "dpl_11115310fc464ef48808654a6b7a68f6",
                    "user": "dpl_11115310fc464ef48808654a6b7a68f6",
                    "secretName": "custom-user-app-abc123-database",
                },
            }
        },
    )

    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
        yaml.safe_dump(merged, f)
        values_path = f.name
    try:
        result = subprocess.run(
            ["helm", "template", "t", str(CHART), "-f", values_path],
            capture_output=True,
            text=True,
        )
    finally:
        Path(values_path).unlink()

    assert result.returncode == 0, (
        "the catalog's system_values are not valid values for this chart:\n" + result.stderr
    )
    assert "additional properties" not in result.stderr


def test_schema_declares_both_halves_and_requires_neither():
    """`additionalProperties: false` at the top level means the schema has to
    admit these explicitly, and must not require them.

    Two halves, deliberately: the top-level toggle is a static product
    declaration the chart reads, and `caelus.objectStorage` carries the
    per-deployment references the reconciler injects. The toggle must NOT appear
    in the injected half, or there would be two places to set the same thing.
    """
    schema = json.loads((CHART / "values.schema.json").read_text())

    toggle = schema["properties"]["objectStorage"]
    assert set(toggle["properties"]) == {"enabled"}
    assert "objectStorage" not in schema.get("required", [])

    injected = schema["properties"]["caelus"]["properties"]["objectStorage"]
    assert set(injected["properties"]) >= {"bucket", "endpoint", "region", "secretName"}
    assert "enabled" not in injected["properties"]
    assert "required" not in injected
    assert "objectStorage" not in schema["properties"]["caelus"].get("required", [])


def test_the_toggle_is_absent_from_the_tenant_facing_schema():
    """A tenant must not be able to switch object storage on for themselves.

    `user.schema.json` is the tenant-facing contract; the toggle is a system
    value and belongs only in `values.schema.json`.
    """
    user_schema = json.loads((CHART / "user.schema.json").read_text())
    assert "objectStorage" not in user_schema["properties"]
    assert user_schema.get("additionalProperties") is False


def test_the_ownership_assertion_still_holds_with_storage_enabled():
    """Storage must not become a way around the image ownership check."""
    args = ["helm", "template", "t", str(CHART)]
    for key, value in {**BASE, **STORAGE, "image": f"999@{DIGEST}"}.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0
    assert "does not match deployment owner" in result.stderr


# ---------------------------------------------------------------------------
# The registry and its pull credential (registry-chart-contract)
# ---------------------------------------------------------------------------


def _render_failure(**values: str) -> str:
    args = ["helm", "template", "t", str(CHART)]
    for key, value in values.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0, result.stdout
    return result.stderr


def test_an_image_is_pulled_from_the_injected_registry_with_the_pull_secret():
    pod = _pod_spec(_render(**BASE, image=f"1@{DIGEST}"))

    assert pod["containers"][0]["image"] == f"cr.test.example/u/1@{DIGEST}"
    assert pod["imagePullSecrets"] == [{"name": "t-registry-pull"}]


def test_the_placeholder_needs_no_pull_credential():
    pod = _pod_spec(_render(**BASE))

    assert "imagePullSecrets" not in pod
    assert pod["containers"][0]["image"].startswith(
        "ghcr.io/erikvanzijst/freepod/custom-placeholder:"
    )


@pytest.mark.parametrize("half", ["prefix", "pullSecret"])
def test_an_image_without_either_injected_half_fails_loudly(half):
    values = {k: v for k, v in BASE.items() if k != f"caelus__registry__{half}"}

    assert f"caelus.registry.{half} is missing" in _render_failure(**values, image=f"1@{DIGEST}")


def test_the_chart_carries_no_registry_of_its_own():
    """One chart serves every environment and each has its own registry, so a
    default could only ever be right for one of them."""
    values = yaml.safe_load((CHART / "values.yaml").read_text())

    assert "registry" not in values
    assert values["caelus"]["registry"] == {}
    assert "registry" in _render_failure(**BASE, registry="elsewhere.example")


# ---------------------------------------------------------------------------
# Release labelling
# ---------------------------------------------------------------------------

RELEASE_ID = "3f2a9c14-0b6d-4e18-9a77-5c1e8d4b2f60"


def _pod_template_labels(docs: list[dict]) -> dict:
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    return deployment["spec"]["template"]["metadata"]["labels"]


def _match_labels(docs: list[dict]) -> dict:
    deployment = next(d for d in docs if d["kind"] == "Deployment")
    return deployment["spec"]["selector"]["matchLabels"]


def _service_selector(docs: list[dict]) -> dict:
    return next(d for d in docs if d["kind"] == "Service")["spec"]["selector"]


def test_the_release_id_is_rendered_onto_the_pod_template():
    docs = _render(**BASE, caelus__releaseId=RELEASE_ID)
    assert _pod_template_labels(docs)["caelus.dev/release-id"] == RELEASE_ID


def test_the_release_id_never_reaches_a_selector():
    """The regression that would otherwise surface as `field is immutable` on
    the second apply, and as dropped traffic mid-rollout on the Service."""
    docs = _render(**BASE, caelus__releaseId=RELEASE_ID)
    assert "caelus.dev/release-id" not in _match_labels(docs)
    assert "caelus.dev/release-id" not in _service_selector(docs)
    # The selector must be byte-identical whatever the release is.
    other = _render(**BASE, caelus__releaseId="00000000-0000-0000-0000-000000000000")
    assert _match_labels(docs) == _match_labels(other)
    assert _service_selector(docs) == _service_selector(other)


def test_a_second_apply_with_a_new_release_id_changes_only_the_pod_template():
    """A Deployment's `spec.selector` is immutable, so the second apply of a
    deployment that already exists fails outright if the id leaked into it.
    Rendering both and diffing is what a real second apply would hit."""
    first = _render(**BASE, caelus__releaseId=RELEASE_ID)
    second = _render(**BASE, caelus__releaseId="9c8b7a65-4321-4def-8abc-0123456789ab")

    assert _match_labels(first) == _match_labels(second)
    assert _service_selector(first) == _service_selector(second)
    # ...and the pod template genuinely differs, which is what cycles the pods.
    assert _pod_template_labels(first) != _pod_template_labels(second)


def test_a_redeploy_with_identical_values_is_no_longer_a_helm_no_op():
    """The accepted consequence: a fresh id changes the pod template hash on
    every apply, so an otherwise byte-identical redeploy cycles pods. Matches
    Heroku, Railway and Fly; at `replicas: 1` it costs a brief interruption."""
    first = _render(**BASE, caelus__releaseId=RELEASE_ID)
    second = _render(**BASE, caelus__releaseId="9c8b7a65-4321-4def-8abc-0123456789ab")
    assert first != second


def test_the_chart_still_renders_with_no_release_id():
    """Standalone renders, and any apply that predates the reconciler supplying
    the value, must emit no label at all rather than an empty one."""
    docs = _render(**BASE)
    assert "caelus.dev/release-id" not in _pod_template_labels(docs)
    # And the surrounding labels are untouched.
    assert _pod_template_labels(docs) == _match_labels(docs)


def test_an_empty_release_id_emits_no_label():
    docs = _render(**BASE, caelus__releaseId="")
    assert "caelus.dev/release-id" not in _pod_template_labels(docs)


def test_the_release_id_is_declared_in_values_and_schema():
    values = yaml.safe_load((CHART / "values.yaml").read_text())
    assert values["caelus"]["releaseId"] == ""
    schema = json.loads((CHART / "values.schema.json").read_text())
    assert schema["properties"]["caelus"]["properties"]["releaseId"]["type"] == "string"


def test_the_release_number_is_declared_in_values_and_schema():
    """A *string*, and empty by default. As an integer the standalone default
    would render `0`, which the sidecar cannot tell from release 0 -- it refuses
    to start on an empty value precisely so a missing projection is a pod that
    does not run rather than a banner naming a release nobody made.
    """
    values = yaml.safe_load((CHART / "values.yaml").read_text())
    assert values["caelus"]["releaseNumber"] == ""
    schema = json.loads((CHART / "values.schema.json").read_text())
    assert schema["properties"]["caelus"]["properties"]["releaseNumber"]["type"] == "string"


# ---------------------------------------------------------------------------
# Detecting a startup that fails
# ---------------------------------------------------------------------------


def test_the_pod_must_stay_ready_before_counting_as_available():
    """A floor above zero, and small: every second of it is added to every deploy.

    The TCP readiness probe already gates Ready on the app accepting
    connections on $PORT, so the floor only has to stop a pod from counting as
    available at the instant it becomes Ready.
    """
    deployment = next(d for d in _render(**BASE) if d["kind"] == "Deployment")
    assert deployment["spec"]["minReadySeconds"] == 1


def test_readiness_probe_is_tcp_on_the_http_port():
    """The documented readiness check: the app accepts connections on $PORT.

    Supersedes the no-probe floor of add-deployment-logs D15 now that the
    platform is web-only: it gates traffic and the rollout. TCP rather than
    HTTP, because an app behind Sign in with Freepod answers an anonymous
    request with 401. No liveness or startup probe.
    """
    container = _app_container(_render(**BASE))
    probe = container["readinessProbe"]
    assert probe["tcpSocket"] == {"port": "http"}
    assert "httpGet" not in probe
    assert probe["periodSeconds"] == 5
    assert probe["timeoutSeconds"] == 5
    assert probe["failureThreshold"] == 3
    assert "livenessProbe" not in container
    assert "startupProbe" not in container


# --- Sign in with Freepod (app-auth-chart-contract) ---------------------------

INGRESS = {
    "caelus__ingress__enabled": "true",
    "caelus__ingress__host": "app.example.test",
    "caelus__ingress__tls__wildcard": "true",
}
VERIFY_URL = "http://app-auth.login.svc.cluster.local:8080/verify"
APP_AUTH_GO = Path(__file__).resolve().parents[2] / "daemons" / "app-auth" / "request.go"


def _render_ns(*sets: str, **values: str) -> list[dict]:
    """Like _render, with a namespace and raw `--set` expressions for lists."""
    args = ["helm", "template", "t", str(CHART), "--namespace", "tenant-ns"]
    for key, value in values.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    for expr in sets:
        args += ["--set", expr]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def _middleware(docs: list[dict], suffix: str) -> dict | None:
    return next(
        (d for d in docs if d["kind"] == "Middleware" and d["metadata"]["name"].endswith(suffix)),
        None,
    )


def _router_middlewares(docs: list[dict]) -> list[str]:
    ingress = next(d for d in docs if d["kind"] == "Ingress")
    return ingress["metadata"]["annotations"]["traefik.ingress.kubernetes.io/router.middlewares"].split(",")


def _identity_headers_in_go() -> list[str]:
    import re

    block = re.search(r"var identityHeaders = \[\]string\{(.*?)\}", APP_AUTH_GO.read_text(), re.S)
    assert block, "identityHeaders not found in daemons/app-auth/request.go"
    return re.findall(r'"([^"]+)"', block.group(1))


def test_identity_headers_are_stripped_without_auth():
    docs = _render_ns(**BASE, **INGRESS)
    strip = _middleware(docs, "-strip-identity")
    assert strip is not None
    assert strip["spec"]["headers"]["customRequestHeaders"] == {h: "" for h in _identity_headers_in_go()}
    assert _router_middlewares(docs) == ["tenant-ns-t-strip-identity@kubernetescrd"]
    assert _middleware(docs, "-app-auth") is None


def test_auth_routes_every_request_through_the_verifier():
    docs = _render_ns(**BASE, **INGRESS, auth__enabled="true", caelus__appAuth__verifyUrl=VERIFY_URL)
    fwd = _middleware(docs, "-app-auth")["spec"]["forwardAuth"]
    assert fwd["address"] == VERIFY_URL
    assert fwd["authResponseHeaders"] == ["Cookie", *_identity_headers_in_go()]
    # Unset, so X-Forwarded-Host is the real Host the session is bound to.
    assert "trustForwardHeader" not in fwd
    assert _router_middlewares(docs) == [
        "tenant-ns-t-strip-identity@kubernetescrd",
        "tenant-ns-t-app-auth@kubernetescrd",
    ]


def test_public_patterns_travel_in_the_verifier_address():
    import base64

    docs = _render_ns(
        "auth.public={^/$,^/static/}",
        **BASE, **INGRESS, auth__enabled="true", caelus__appAuth__verifyUrl=VERIFY_URL,
    )
    address = _middleware(docs, "-app-auth")["spec"]["forwardAuth"]["address"]
    base, _, p = address.partition("?p=")
    assert base == VERIFY_URL
    assert "=" not in p and "+" not in p and "/" not in p
    assert json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4))) == ["^/$", "^/static/"]


def test_listed_asks_the_verifier_for_the_list_and_names_no_account():
    docs = _render_ns(
        "auth.public={^/$}",
        **BASE, **INGRESS, auth__enabled="true", auth__access="listed", caelus__appAuth__verifyUrl=VERIFY_URL,
    )
    address = _middleware(docs, "-app-auth")["spec"]["forwardAuth"]["address"]
    base, _, query = address.partition("?")
    params = dict(part.split("=", 1) for part in query.split("&"))
    assert base == VERIFY_URL and params["l"] == "1" and set(params) == {"p", "l"}
    rendered = json.dumps(docs)
    assert "@" not in address and "owner" not in rendered.lower()


def test_listed_without_public_paths():
    docs = _render_ns(**BASE, **INGRESS, auth__enabled="true", auth__access="listed", caelus__appAuth__verifyUrl=VERIFY_URL)
    assert _middleware(docs, "-app-auth")["spec"]["forwardAuth"]["address"] == VERIFY_URL + "?l=1"


def test_anyone_renders_no_list_flag():
    for access in ({}, {"auth__access": "anyone"}):
        docs = _render_ns(**BASE, **INGRESS, auth__enabled="true", caelus__appAuth__verifyUrl=VERIFY_URL, **access)
        assert _middleware(docs, "-app-auth")["spec"]["forwardAuth"]["address"] == VERIFY_URL


@pytest.mark.parametrize("bad", ["auth.protocol=oidc", "auth.protocol=header", "auth.oidc.pkce=false", "auth.access=friends"])
def test_the_chart_schema_refuses_what_custom_does_not_offer(bad):
    args = ["helm", "template", "t", str(CHART), "--set", "auth.enabled=true", "--set", bad]
    for key, value in {**BASE, **INGRESS, "caelus__appAuth__verifyUrl": VERIFY_URL}.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    assert subprocess.run(args, capture_output=True, text=True).returncode != 0


def test_auth_without_the_injected_verifier_fails_loudly():
    args = ["helm", "template", "t", str(CHART), "--set", "auth.enabled=true"]
    for key, value in {**BASE, **INGRESS}.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0
    assert "caelus.appAuth.verifyUrl" in result.stderr


def test_the_schema_rejects_an_unknown_auth_key():
    args = ["helm", "template", "t", str(CHART), "--set", "auth.allow={bob@example.com}"]
    for key, value in BASE.items():
        args += ["--set", f"{key.replace('__', '.')}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0
    assert "allow" in result.stderr


def _tenant_schema() -> dict:
    catalog = Path(__file__).resolve().parents[2] / "products" / "catalog" / "custom" / "custom.yaml"
    return yaml.safe_load(catalog.read_text())["template"]["values_schema"]


@pytest.mark.parametrize(
    "auth",
    [
        {"enabled": True},
        {"enabled": True, "public": ["^/$", "^/static/"]},
        {"enabled": False},
        {"enabled": True, "access": "listed"},
        {"enabled": True, "access": "anyone"},
    ],
)
def test_the_tenant_schema_accepts_auth(auth):
    from app.services.template_values import validate_user_values

    validate_user_values({"hostname": "a.example", "auth": auth}, _tenant_schema())


@pytest.mark.parametrize(
    "auth",
    [
        {"enabled": True, "allow": ["bob@example.com"]},
        {"enabled": "yes"},
        {"enabled": True, "public": ["x"] * 33},
        {"enabled": True, "public": [""]},
        {"enabled": True, "protocol": "oidc"},
        {"enabled": True, "protocol": "header"},
        {"enabled": True, "oidc": {"redirectPaths": ["/steal"]}},
        {"enabled": True, "access": "friends"},
    ],
)
def test_the_tenant_schema_rejects_malformed_auth(auth):
    from app.services.errors import CaelusException
    from app.services.template_values import validate_user_values

    with pytest.raises(CaelusException):
        validate_user_values({"hostname": "a.example", "auth": auth}, _tenant_schema())


def test_a_sandboxed_app_stages_tmp_on_disk():
    """gVisor serves an unmounted /tmp from memory, so uploads staged there would OOM the pod."""
    docs = _render(**BASE, runtimeClassName="gvisor")

    assert {"name": "tmp", "emptyDir": {}} in _pod_spec(docs)["volumes"]
    assert {"name": "tmp", "mountPath": "/tmp"} in _app_container(docs)["volumeMounts"]


def test_without_a_runtime_class_tmp_is_the_images_own():
    docs = _render(**BASE)

    assert "volumes" not in _pod_spec(docs)
    assert "volumeMounts" not in _app_container(docs)


@pytest.mark.parametrize("runtime", ["", "runc", "gvisor"])
def test_a_tenant_cannot_choose_the_runtime(runtime):
    from app.services.errors import CaelusException
    from app.services.template_values import validate_user_values

    with pytest.raises(CaelusException):
        validate_user_values({"hostname": "a.example", "runtimeClassName": runtime}, _tenant_schema())
