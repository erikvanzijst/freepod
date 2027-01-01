"""The Matrix chart and its catalog template: Sign in with Freepod.

With `auth.enabled` and `auth.protocol: oidc`, Tuwunel signs people in through
the platform's OpenID Provider and refuses passwords. Without it, the chart renders the password and registration token server
it always did. Shells out to a real `helm template`; skipped when helm is
unavailable.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

import jsonschema
import pytest
import yaml

PRODUCTS = Path(__file__).resolve().parents[3] / "products"
CHART = PRODUCTS / "matrix" / "chart"
CATALOG = PRODUCTS / "catalog" / "matrix" / "matrix.yaml"

HOST = "chat.example.test"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed")

SSO = {
    "auth": {"enabled": True, "protocol": "oidc", "access": "listed"},
    "caelus": {
        "oidc": {
            "issuer": "https://login.example.test",
            "clientId": "0e7c2c9e-1111-2222-3333-444455556666",
            "secretName": "t-oidc",
        },
        "vars": {"secretName": "t-vars"},
    },
}


def _helm_template(tmp_path: Path, values: dict) -> subprocess.CompletedProcess:
    values_file = tmp_path / "values.yaml"
    values_file.write_text(yaml.safe_dump({"serverName": HOST, **values}))
    return subprocess.run(
        ["helm", "template", "t", str(CHART), "-f", str(values_file)],
        capture_output=True,
        text=True,
        check=False,
    )


def _render(tmp_path: Path, values: dict) -> list[dict]:
    result = _helm_template(tmp_path, values)
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if isinstance(doc, dict)]


def _without(values: dict, path: str) -> dict:
    out = json.loads(json.dumps(values))
    *parents, leaf = path.split(".")
    node = out
    for key in parents:
        node = node[key]
    del node[leaf]
    return out


def _env(docs: list[dict]) -> dict[str, dict]:
    container = next(
        c
        for d in docs
        if d["kind"] == "Deployment"
        for c in d["spec"]["template"]["spec"]["containers"]
        if c["name"] == "tuwunel"
    )
    return {e["name"]: e for e in container["env"]}


def _element_config(docs: list[dict]) -> dict:
    cm = next(
        d
        for d in docs
        if d["kind"] == "ConfigMap" and d["metadata"]["name"].endswith("element-web")
    )
    return json.loads(cm["data"]["config.json"])


def _catalog() -> dict:
    return yaml.safe_load(CATALOG.read_text())


def test_without_sso_the_server_keeps_passwords_and_the_registration_token(tmp_path):
    docs = _render(tmp_path, {"caelus": {"vars": {"secretName": "t-vars"}}})
    env = _env(docs)

    assert not [name for name in env if name.startswith("TUWUNEL_IDENTITY_PROVIDER__")]
    assert "TUWUNEL_AUTHENTICATION__LOGIN__WITH_PASSWORD" not in env
    assert env["TUWUNEL_ALLOW_REGISTRATION"]["value"] == "true"
    assert env["TUWUNEL_REGISTRATION_TOKEN"]["valueFrom"]["secretKeyRef"] == {
        "name": "t-vars",
        "key": "TUWUNEL_REGISTRATION_TOKEN",
    }
    assert "sso_redirect_options" not in _element_config(docs)


@pytest.mark.parametrize("values", [{"caelus": {"vars": {"secretName": "t-vars"}}}, SSO])
def test_element_web_on_the_deployments_host_skips_the_approval_page(tmp_path, values):
    env = _env(_render(tmp_path, values))

    assert json.loads(env["TUWUNEL_AUTHENTICATION__OIDC__APPROVED_REDIRECT_HOSTS"]["value"]) == [
        HOST
    ]


@pytest.mark.parametrize(
    "auth", [{"enabled": False, "protocol": "oidc"}, {"enabled": True, "protocol": "header"}]
)
def test_sso_needs_enabled_and_oidc(tmp_path, auth):
    env = _env(_render(tmp_path, {**SSO, "auth": {**auth, "access": "listed"}}))

    assert "TUWUNEL_IDENTITY_PROVIDER__FREEPOD__CLIENT_ID" not in env


def test_sso_configures_the_freepod_provider(tmp_path):
    env = _env(_render(tmp_path, SSO))
    value = {name: e.get("value") for name, e in env.items()}

    assert value["TUWUNEL_IDENTITY_PROVIDER__FREEPOD__BRAND"] == "freepod"
    assert (
        value["TUWUNEL_IDENTITY_PROVIDER__FREEPOD__CLIENT_ID"] == SSO["caelus"]["oidc"]["clientId"]
    )
    assert value["TUWUNEL_IDENTITY_PROVIDER__FREEPOD__ISSUER_URL"] == "https://login.example.test"
    assert (
        value["TUWUNEL_IDENTITY_PROVIDER__FREEPOD__CALLBACK_URL"]
        == f"https://{HOST}/_tuwunel/sso/callback/freepod"
    )
    assert env["TUWUNEL_IDENTITY_PROVIDER__FREEPOD__CLIENT_SECRET"]["valueFrom"][
        "secretKeyRef"
    ] == {
        "name": "t-oidc",
        "key": "OIDC_CLIENT_SECRET",
    }
    assert value["TUWUNEL_AUTHENTICATION__LOGIN__WITH_PASSWORD"] == "false"
    assert value["TUWUNEL_REGISTRATION__DISPLAYNAME_SUFFIX"] == ""


def test_sso_leaves_naming_and_the_first_admin_to_tuwunel(tmp_path):
    """Tuwunel's defaults name an account after the handle, then the email's
    local part, then a generated ID, and skip any name already taken. Trusting
    the provider would instead hand an existing account to anyone whose claim
    names it, such as `@alice` to the next `alice@` address."""
    env = _env(_render(tmp_path, SSO))

    for name in ("TRUSTED", "USERID_CLAIMS"):
        assert f"TUWUNEL_IDENTITY_PROVIDER__FREEPOD__{name}" not in env
    assert "TUWUNEL_ADMIN__EXECUTE" not in env


def test_sso_closes_registration_even_with_a_vars_secret(tmp_path):
    env = _env(_render(tmp_path, SSO))

    assert env["TUWUNEL_ALLOW_REGISTRATION"]["value"] == "false"
    assert "TUWUNEL_REGISTRATION_TOKEN" not in env


def test_sso_sends_element_to_freepod_from_its_welcome_page(tmp_path):
    assert _element_config(_render(tmp_path, SSO))["sso_redirect_options"] == {
        "on_welcome_page": True
    }


@pytest.mark.parametrize(
    "path",
    ["caelus.oidc.issuer", "caelus.oidc.clientId", "caelus.oidc.secretName"],
)
def test_sso_refuses_to_render_without_what_it_needs(tmp_path, path):
    result = _helm_template(tmp_path, _without(SSO, path))

    assert result.returncode != 0
    assert path in result.stderr


@pytest.mark.parametrize("access", ["anyone", None])
def test_sso_refuses_to_render_without_an_access_list(tmp_path, access):
    auth = {"enabled": True, "protocol": "oidc"} | ({"access": access} if access else {})
    result = _helm_template(tmp_path, {**SSO, "auth": auth})

    assert result.returncode != 0
    assert "auth.access listed" in result.stderr


def test_the_template_declares_the_charts_callback(tmp_path):
    callback = _env(_render(tmp_path, SSO))["TUWUNEL_IDENTITY_PROVIDER__FREEPOD__CALLBACK_URL"][
        "value"
    ]
    auth = _catalog()["template"]["system_values"]["auth"]

    assert auth["oidc"]["redirectPaths"] == [urlparse(callback).path]
    assert auth["protocol"] == "oidc"
    assert auth["access"] == "listed"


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
    ("auth", "token", "valid"),
    [
        ({"enabled": True}, None, True),
        ({"enabled": False}, None, False),
        ({"enabled": False}, "a-secret-token", True),
    ],
)
def test_the_registration_token_is_asked_for_only_without_sign_in(auth, token, valid):
    schema = _catalog()["template"]["values_schema"]
    values = {"serverName": HOST, "federation": {"enabled": True}, "auth": auth}
    if token:
        values["TUWUNEL_REGISTRATION_TOKEN"] = token

    assert jsonschema.Draft202012Validator(schema).is_valid(values) is valid


def _ingress_paths(docs: list[dict]) -> dict[str, dict]:
    ingress = next(d for d in docs if d["kind"] == "Ingress")
    return {p["path"]: p for p in ingress["spec"]["rules"][0]["http"]["paths"]}


def _element_web(docs: list[dict]) -> dict:
    deploy = next(
        d
        for d in docs
        if d["kind"] == "Deployment" and d["metadata"]["name"].endswith("element-web")
    )
    return deploy["spec"]["template"]["spec"]["containers"][0]


def test_sso_serves_freepods_skin_for_tuwunels_pages(tmp_path):
    docs = _render(tmp_path, SSO)
    cm = next(
        d
        for d in docs
        if d["kind"] == "ConfigMap" and d["metadata"]["name"].endswith("element-web")
    )
    css = cm["data"]["account.css"]
    route = _ingress_paths(docs)["/_tuwunel/oidc/account.css"]
    mounts = {m["mountPath"]: m for m in _element_web(docs)["volumeMounts"]}

    assert ".auth-card" in css
    assert "url('https://login.example.test/assets/fonts/" in css
    assert "@ISSUER@" not in css
    assert route["pathType"] == "Exact"
    assert route["backend"]["service"]["name"].endswith("element-web")
    assert mounts["/app/_tuwunel/oidc/account.css"]["subPath"] == "account.css"


@pytest.mark.parametrize("values", [{}, {**SSO, "elementWeb": {"enabled": False}}])
def test_tuwunel_keeps_its_own_stylesheet_otherwise(tmp_path, values):
    docs = _render(tmp_path, values)

    assert "/_tuwunel/oidc/account.css" not in _ingress_paths(docs)
    assert not [d for d in docs if "account.css" in (d.get("data") or {})]


@pytest.mark.parametrize(("plan", "size"), [({}, "10Gi"), ({"storageSize": "50Gi"}, "50Gi")])
def test_the_disk_limit_sizes_the_claim_the_server_mounts(tmp_path, plan, size):
    docs = _render(tmp_path, {"caelus": {"plan": plan}})
    [claim] = [d for d in docs if d["kind"] == "PersistentVolumeClaim"]
    # Existing servers have their data on a claim with this name.
    assert claim["metadata"]["name"] == "data-t-matrix-0"
    assert claim["spec"]["resources"]["requests"]["storage"] == size
    [server] = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == "t-matrix"]
    assert server["spec"]["template"]["spec"]["volumes"] == [
        {"name": "data", "persistentVolumeClaim": {"claimName": "data-t-matrix-0"}}
    ]
