"""The Discourse chart renders what the catalog pins and the reconciler injects.

`upstream.version_path` points into `template.system_values`, and the upgrader
writes the winning tag there and nowhere else. Discourse's image runs twice per
pod, as the setup init container and as the application server, and both must
run the catalog's tag, digest included.

The owner account is created from `caelus.owner.email` and `caelus.owner.name`,
which the reconciler injects; a chart that ignored it would sign every tenant in as the standalone
default.

With Sign in with Freepod, nothing may sign in except through the provider, the
client secret stays out of every rendered object, and the forum stays open to
anonymous readers: no forward-auth in front, and its registration settings left
to the tenant. Shells out to a real `helm template`; skipped when helm is
unavailable.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import jsonschema
import pytest
import yaml


PRODUCTS = Path(__file__).resolve().parents[2] / "products"
CHART = PRODUCTS / "discourse" / "chart"
CATALOG = PRODUCTS / "catalog" / "discourse" / "discourse.yaml"
REPOSITORY = "docker.io/discourse/discourse"

pytestmark = [
    pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed"),
    pytest.mark.usefixtures("chart_dependencies"),
]


HOST = "forum.example.test"
ISSUER = "https://login.example.test"
SSO = {
    "auth": {"enabled": True, "protocol": "oidc", "access": "anyone"},
    "caelus": {
        "oidc": {"issuer": ISSUER, "clientId": "dep-1", "secretName": "t-oidc"},
        "owner": {"email": "owner@example.test", "id": 7},
    },
}


def _helm_template(tmp_path: Path, values: dict, namespace: str = "default") -> subprocess.CompletedProcess:
    values_file = tmp_path / "values.yaml"
    values_file.write_text(yaml.safe_dump({"host": HOST, "image": {"tag": "test"}, **values}))
    return subprocess.run(
        ["helm", "template", "t", str(CHART), "-n", namespace, "-f", str(values_file)],
        capture_output=True,
        text=True,
    )


def _render(tmp_path: Path, values: dict, namespace: str = "default") -> list[dict]:
    result = _helm_template(tmp_path, values, namespace)
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if isinstance(doc, dict)]


def _pods(docs: list[dict]) -> dict[str, dict]:
    return {
        d["metadata"]["name"]: d["spec"]["template"]["spec"]
        for d in docs
        if d["kind"] in ("Deployment", "StatefulSet")
    }


def _containers(docs: list[dict]) -> dict[str, dict]:
    containers = {}
    for pod in _pods(docs).values():
        for container in pod.get("initContainers", []) + pod.get("containers", []):
            containers[container["name"]] = container
    return containers


def _discourse_tags(docs: list[dict]) -> dict[str, str]:
    tags = {}
    for name, container in _containers(docs).items():
        reference, at, digest = container["image"].partition("@")
        repo, _, tag = reference.rpartition(":")
        if repo == REPOSITORY:
            tags[name] = tag + at + digest
    return tags


def _catalog() -> dict:
    return yaml.safe_load(CATALOG.read_text())


def test_catalog_version_path_drives_both_discourse_containers(tmp_path):
    catalog = _catalog()
    node = catalog
    for key in catalog["upstream"]["version_path"].split("."):
        node = node[key]

    tags = _discourse_tags(_render(tmp_path, catalog["template"]["system_values"]))
    assert tags == {"setup": str(node), "discourse": str(node)}


def test_the_owner_account_uses_the_injected_email(tmp_path):
    docs = _render(tmp_path, {"caelus": {"owner": {"email": "owner@example.test"}}})
    env = {e["name"]: e.get("value") for e in _containers(docs)["setup"]["env"]}
    assert env["DISCOURSE_ADMIN_EMAIL"] == "owner@example.test"


def _owner_name(tmp_path: Path, name: str | None) -> str:
    owner = {"email": "owner@example.test"} | ({"name": name} if name is not None else {})
    docs = _render(tmp_path, {"caelus": {"owner": owner}})
    env = {e["name"]: e.get("value") for e in _containers(docs)["setup"]["env"]}
    return env["DISCOURSE_ADMIN_NAME"]


def test_the_owner_account_takes_the_owners_name(tmp_path):
    assert _owner_name(tmp_path, "Ana Ångström") == "Ana Ångström"


def test_the_owners_name_is_cut_to_what_discourse_stores(tmp_path):
    """Discourse stores at most 255 characters; the cut counts characters,
    not bytes, so a multi-byte name is not split mid-character."""
    assert _owner_name(tmp_path, "Å" * 300) == "Å" * 255


@pytest.mark.parametrize("name", [None, "", "  "])
def test_without_a_name_the_owner_account_is_named_admin(tmp_path, name):
    assert _owner_name(tmp_path, name) == "Admin"


def test_the_owner_account_is_named_after_the_owners_handle(tmp_path):
    """Sign in with Freepod sends the handle as preferred_username, from which
    Discourse suggests a member's username; the owner's seeded account gets the
    same, padded at the front, since a username may not end with an underscore."""
    docs = _render(tmp_path, {"caelus": {"owner": {"email": "owner@example.test", "handle": "ana"}}})
    env = {e["name"]: e.get("value") for e in _containers(docs)["setup"]["env"]}
    seed = next(d for d in docs if d["metadata"]["name"] == "t-seed")["data"]["seed_owner.rb"]

    assert env["DISCOURSE_ADMIN_USERNAME"] == "ana"
    assert 'handle.rjust(User.username_length.begin, "_")' in seed
    assert "username: UserNameSuggester.suggest(base)" in seed


def test_without_a_handle_the_username_is_suggested_from_the_name(tmp_path):
    docs = _render(tmp_path, {"caelus": {"owner": {"email": "owner@example.test"}}})
    env = {e["name"] for e in _containers(docs)["setup"]["env"]}
    seed = next(d for d in docs if d["metadata"]["name"] == "t-seed")["data"]["seed_owner.rb"]

    assert "DISCOURSE_ADMIN_USERNAME" not in env
    assert 'handle.empty? ? name' in seed


def test_the_deploy_dialog_does_not_ask_for_a_name():
    """The owner's name comes from their Freepod account. A deployment still
    holding the old `admin` value must drop it when it moves to this template."""
    schema = _catalog()["template"]["values_schema"]
    assert "admin" not in schema["properties"]
    values = {"host": "forum.example.test", "DISCOURSE_ADMIN_PASSWORD": "x" * 15}
    validator = jsonschema.Draft202012Validator(schema)
    assert validator.is_valid(values)
    assert not validator.is_valid(values | {"admin": {"name": "Ana"}})


def test_a_platform_supplied_password_suppresses_the_generated_one(tmp_path):
    docs = _render(tmp_path, {"caelus": {"vars": {"secretName": "t-vars"}}})
    secrets = {d["metadata"]["name"] for d in docs if d["kind"] == "Secret"}
    assert secrets == {"t-db"}
    env = {e["name"]: e for e in _containers(docs)["setup"]["env"]}
    assert env["DISCOURSE_ADMIN_PASSWORD"]["valueFrom"]["secretKeyRef"]["name"] == "t-vars"


def test_the_secret_key_base_is_one_discourse_accepts(tmp_path):
    """Anything but 128 lowercase hex digits is silently replaced with a key
    Discourse keeps in Redis, which a Redis without its volume would lose."""
    (secret,) = [d for d in _render(tmp_path, {}) if d["metadata"]["name"] == "t-db"]
    assert re.fullmatch(r"[0-9a-f]{128}", secret["stringData"]["DISCOURSE_SECRET_KEY_BASE"])


def test_every_pod_prefers_the_catalog_node_pool(tmp_path):
    """The database and cache volumes are created wherever their pods first
    land, so all three pods must ask for the same pool."""
    pool = _catalog()["template"]["system_values"]["nodePool"]
    pods = _pods(_render(tmp_path, {"nodePool": pool}))
    assert set(pods) == {"t-discourse", "t-postgres", "t-redis"}
    for pod in pods.values():
        assert pod["hostUsers"] is False
        assert pod["tolerations"] == [
            {"key": "caelus.dev/node-pool", "operator": "Equal", "value": pool, "effect": "NoSchedule"}
        ]
        (term,) = pod["affinity"]["nodeAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"]
        assert term["preference"]["matchExpressions"][0]["values"] == [pool]


def test_the_edge_does_what_upstreams_nginx_does(tmp_path):
    docs = _render(tmp_path, {}, namespace="ns")
    middlewares = {
        d["metadata"]["name"]: d["spec"] for d in docs if d["kind"] == "Middleware"
    }
    assert middlewares["t-strip-accel"] == {"headers": {"customRequestHeaders": {"X-Accel-Mapping": ""}}}
    assert "buffering" in middlewares["t-buffer-uploads"]
    cache = middlewares["t-cache-static"]["headers"]["customResponseHeaders"]["Cache-Control"]
    assert "immutable" in cache

    ingresses = {d["metadata"]["name"]: d for d in docs if d["kind"] == "Ingress"}
    chains = {
        name: ing["metadata"]["annotations"]["traefik.ingress.kubernetes.io/router.middlewares"]
        for name, ing in ingresses.items()
    }
    assert chains == {
        "t-ingress": "ns-t-strip-accel@kubernetescrd",
        "t-uploads": "ns-t-strip-accel@kubernetescrd,ns-t-buffer-uploads@kubernetescrd",
        "t-static": "ns-t-strip-accel@kubernetescrd,ns-t-cache-static@kubernetescrd",
    }

    def paths(name):
        return {p["path"] for p in ingresses[name]["spec"]["rules"][0]["http"]["paths"]}

    assert paths("t-uploads") == {"/uploads.json", "/admin/backups/upload"}
    assert paths("t-static") == {"/assets/", "/plugins/", "/images/emoji/"}


def test_redis_clears_an_empty_lost_and_found_first(tmp_path):
    """storage-chart-contract: redis:8's entrypoint skips its ownership fix while
    a fresh volume's lost+found is there."""
    pod = _pods(_render(tmp_path, {}))["t-redis"]
    [init] = pod["initContainers"]
    assert init["image"] == pod["containers"][0]["image"]
    assert init["command"] == ["sh", "-c", "rmdir /data/lost+found 2>/dev/null || true"]
    assert init["volumeMounts"] == [{"name": "data", "mountPath": "/data"}]


def _env(container: dict) -> dict[str, dict]:
    return {e["name"]: e for e in container["env"]}


@pytest.mark.parametrize(
    "auth",
    [None, {"enabled": False, "protocol": "oidc"}, {"enabled": True}],
    ids=["no auth", "disabled", "header protocol"],
)
def test_without_sso_discourse_keeps_its_own_accounts(tmp_path, auth):
    docs = _render(tmp_path, {"auth": auth} if auth else {})
    containers = _containers(docs)
    setup = _env(containers["setup"])
    seed = next(d for d in docs if d["metadata"]["name"] == "t-seed")["data"]["seed_owner.rb"]

    assert "DISCOURSE_ADMIN_PASSWORD" in setup
    assert 'password: ENV.fetch("DISCOURSE_ADMIN_PASSWORD")' in seed
    assert "t-admin" in {d["metadata"]["name"] for d in docs}
    assert "t-plugin" not in {d["metadata"]["name"] for d in docs}
    for name in ("setup", "discourse"):
        assert not [k for k in _env(containers[name]) if k.startswith("DISCOURSE_OPENID_CONNECT_")]
        assert "DISCOURSE_ENABLE_LOCAL_LOGINS" not in _env(containers[name])


def test_sso_pins_sign_in_to_the_provider(tmp_path):
    containers = _containers(_render(tmp_path, SSO))

    for name in ("setup", "discourse"):
        env = _env(containers[name])
        for key, value in {
            "DISCOURSE_OPENID_CONNECT_ENABLED": "true",
            "DISCOURSE_OPENID_CONNECT_DISCOVERY_DOCUMENT": f"{ISSUER}/.well-known/openid-configuration",
            "DISCOURSE_OPENID_CONNECT_CLIENT_ID": "dep-1",
            "DISCOURSE_OPENID_CONNECT_AUTHORIZE_SCOPE": "openid email profile",
            "DISCOURSE_OPENID_CONNECT_USE_PKCE": "true",
            "DISCOURSE_OPENID_CONNECT_MATCH_BY_EMAIL": "true",
            "DISCOURSE_ENABLE_LOCAL_LOGINS": "false",
            "DISCOURSE_ENABLE_LOCAL_LOGINS_VIA_EMAIL": "false",
            "DISCOURSE_ENABLE_PASSKEYS": "false",
            "DISCOURSE_ENABLE_DISCOURSE_CONNECT": "false",
            "DISCOURSE_ENFORCE_SECOND_FACTOR_ON_EXTERNAL_AUTH": "false",
            "DISCOURSE_AUTH_OVERRIDES_EMAIL": "true",
            "DISCOURSE_EMAIL_EDITABLE": "false",
        }.items():
            assert env[key]["value"] == value, key


def test_sso_sign_out_returns_to_the_forum(tmp_path):
    env = _env(_containers(_render(tmp_path, SSO))["discourse"])

    assert env["DISCOURSE_OPENID_CONNECT_RP_INITIATED_LOGOUT"]["value"] == "true"
    assert env["DISCOURSE_OPENID_CONNECT_RP_INITIATED_LOGOUT_INCLUDE_CLIENT_ID"]["value"] == "true"
    assert env["DISCOURSE_OPENID_CONNECT_RP_INITIATED_LOGOUT_REDIRECT"]["value"] == f"https://{HOST}/"


def test_the_client_secret_is_only_ever_a_reference(tmp_path):
    ref = _env(_containers(_render(tmp_path, SSO))["discourse"])["DISCOURSE_OPENID_CONNECT_CLIENT_SECRET"]

    assert ref["valueFrom"]["secretKeyRef"] == {"name": "t-oidc", "key": "OIDC_CLIENT_SECRET"}
    assert "value" not in ref


def test_with_sso_the_owner_has_no_password(tmp_path):
    docs = _render(tmp_path, SSO)
    setup = _env(_containers(docs)["setup"])
    seed = next(d for d in docs if d["metadata"]["name"] == "t-seed")["data"]["seed_owner.rb"]

    assert setup["DISCOURSE_ADMIN_EMAIL"]["value"] == "owner@example.test"
    assert "DISCOURSE_ADMIN_PASSWORD" not in setup
    assert "DISCOURSE_ADMIN_PASSWORD" not in seed
    assert "t-admin" not in {d["metadata"]["name"] for d in docs}


def test_the_logout_plugin_is_mounted_only_with_sso(tmp_path):
    docs = _render(tmp_path, SSO)
    plugin = next(d for d in docs if d["metadata"]["name"] == "t-plugin")["data"]["plugin.rb"]
    source = (CHART / "files" / "freepod-backchannel-logout" / "plugin.rb").read_text()
    pod = _pods(docs)["t-discourse"]
    mounts = {m["name"]: m for m in _containers(docs)["discourse"]["volumeMounts"]}

    assert plugin.strip() == source.strip()
    assert '"/freepod/backchannel-logout"' in plugin
    assert mounts["plugin"]["mountPath"] == "/var/www/discourse/plugins/freepod-backchannel-logout"
    assert mounts["plugin"]["readOnly"] is True
    assert {"name": "plugin", "configMap": {"name": "t-plugin"}} in pod["volumes"]
    assert "plugin" not in {m["name"] for m in _containers(docs)["setup"]["volumeMounts"]}


def test_a_changed_plugin_restarts_the_forum(tmp_path):
    docs = _render(tmp_path, SSO)
    template = next(
        d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "t-discourse"
    )["spec"]["template"]

    assert template["metadata"]["annotations"]["checksum/plugin"]


def test_with_sso_the_forum_stays_public_and_decides_who_joins(tmp_path):
    docs = _render(tmp_path, SSO)
    env = _env(_containers(docs)["discourse"])

    assert not [d for d in docs if d["kind"] == "Middleware" and "forwardAuth" in d["spec"]]
    for setting in ("LOGIN_REQUIRED", "ALLOW_NEW_REGISTRATIONS", "INVITE_ONLY", "MUST_APPROVE_USERS"):
        assert f"DISCOURSE_{setting}" not in env


@pytest.mark.parametrize(
    "missing, message",
    [
        ("issuer", "caelus.oidc.issuer"),
        ("clientId", "caelus.oidc.clientId"),
        ("secretName", "caelus.oidc.secretName"),
    ],
)
def test_sso_refuses_to_render_without_the_oidc_client(tmp_path, missing, message):
    oidc = {k: v for k, v in SSO["caelus"]["oidc"].items() if k != missing}
    result = _helm_template(tmp_path, {**SSO, "caelus": {**SSO["caelus"], "oidc": oidc}})

    assert result.returncode != 0
    assert message in result.stderr


def test_sso_refuses_to_render_without_the_owner(tmp_path):
    result = _helm_template(tmp_path, {**SSO, "caelus": {"oidc": SSO["caelus"]["oidc"]}})

    assert result.returncode != 0
    assert "caelus.owner.email" in result.stderr


def test_the_template_declares_discourses_callback_and_logout():
    auth = _catalog()["template"]["system_values"]["auth"]

    assert auth["protocol"] == "oidc"
    assert auth["access"] == "anyone"
    assert auth["oidc"]["redirectPaths"] == ["/auth/oidc/callback"]
    assert auth["oidc"]["backchannelLogoutPath"] == "/freepod/backchannel-logout"


def test_the_template_leaves_enabled_to_the_deployment():
    """A deployment that holds no `auth.enabled`, as every one created before
    the option existed, renders without SSO rather than switching modes."""
    assert "enabled" not in _catalog()["template"]["system_values"]["auth"]


def test_sign_in_is_an_immutable_choice_on_by_default():
    enabled = _catalog()["template"]["values_schema"]["properties"]["auth"]["properties"]["enabled"]

    assert enabled["default"] is True
    assert enabled["x-caelus-immutable"] is True
    assert "(Recommended)" in enabled["title"]


@pytest.mark.parametrize(
    ("auth", "password", "valid"),
    [
        ({"enabled": True}, None, True),
        ({"enabled": False}, None, False),
        ({"enabled": False}, "a-good-long-password", True),
    ],
)
def test_the_password_is_asked_for_only_without_sign_in(auth, password, valid):
    schema = _catalog()["template"]["values_schema"]
    values = {"host": HOST, "auth": auth}
    if password:
        values["DISCOURSE_ADMIN_PASSWORD"] = password

    assert jsonschema.Draft202012Validator(schema).is_valid(values) is valid
