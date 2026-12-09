"""The BookStack chart renders what the catalog pins and the reconciler injects.

`upstream.version_path` points into `template.system_values`, and the upgrader
writes the winning tag there and nowhere else. BookStack's image runs twice per
pod -- the setup init container and the application -- so a tag that reached
only one of them would migrate the schema with one release and serve it with
another.

The owner account is written from `caelus.owner.email`, which the reconciler
injects; a chart that ignored it would sign every tenant in as the standalone
default.

With `auth.enabled` and `auth.protocol: oidc`, BookStack signs people in through
the platform's OpenID Provider instead of passwords. It finds a signed-in
person's account by their subject alone, so the owner account carries the
owner's. Shells out to a real `helm template`; skipped when helm is unavailable.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import jsonschema
import pytest
import yaml


PRODUCTS = Path(__file__).resolve().parents[2] / "products"
CHART = PRODUCTS / "bookstack" / "chart"
CATALOG = PRODUCTS / "catalog" / "bookstack" / "bookstack.yaml"
REPOSITORY = "docker.io/solidnerd/bookstack"

pytestmark = [
    pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed"),
    pytest.mark.usefixtures("chart_dependencies"),
]


SUBJECT = "6f1c2d3e-aaaa-bbbb-cccc-0123456789ab"

SSO = {
    "auth": {"enabled": True, "protocol": "oidc", "access": "listed"},
    "caelus": {
        "oidc": {
            "issuer": "https://login.example.test",
            "clientId": "0e7c2c9e-1111-2222-3333-444455556666",
            "secretName": "t-oidc",
        },
        "owner": {"email": "owner@example.test", "subject": SUBJECT},
        "vars": {"secretName": "t-vars"},
    },
}


def _helm_template(tmp_path: Path, values: dict) -> subprocess.CompletedProcess:
    values_file = tmp_path / "values.yaml"
    values_file.write_text(yaml.safe_dump({"host": "wiki.example.test", "image": {"tag": "test"}, **values}))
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


def _containers(docs: list[dict]) -> dict[str, dict]:
    containers = {}
    for doc in docs:
        pod = doc.get("spec", {}).get("template", {}).get("spec", {})
        for container in pod.get("initContainers", []) + pod.get("containers", []):
            containers[container["name"]] = container
    return containers


def _bookstack_tags(docs: list[dict]) -> dict[str, str]:
    tags = {}
    for name, container in _containers(docs).items():
        reference, at, digest = container["image"].partition("@")
        repo, _, tag = reference.rpartition(":")
        if repo == REPOSITORY:
            tags[name] = tag + at + digest
    return tags


def _catalog() -> dict:
    return yaml.safe_load(CATALOG.read_text())


def test_catalog_version_path_drives_both_bookstack_containers(tmp_path):
    catalog = _catalog()
    node = catalog
    for key in catalog["upstream"]["version_path"].split("."):
        node = node[key]

    tags = _bookstack_tags(_render(tmp_path, catalog["template"]["system_values"]))
    assert tags == {"setup": str(node), "bookstack": str(node)}


def test_the_owner_account_uses_the_injected_email(tmp_path):
    docs = _render(tmp_path, {"caelus": {"owner": {"email": "owner@example.test"}}})
    env = {e["name"]: e.get("value") for e in _containers(docs)["setup"]["env"]}
    assert env["BOOKSTACK_ADMIN_EMAIL"] == "owner@example.test"


def _owner_name(tmp_path: Path, name: str | None) -> str:
    owner = {"email": "owner@example.test"} | ({"name": name} if name is not None else {})
    docs = _render(tmp_path, {"caelus": {"owner": owner}})
    return _env(_containers(docs)["setup"])["BOOKSTACK_ADMIN_NAME"]["value"]


def test_the_owner_account_takes_the_owners_name(tmp_path):
    assert _owner_name(tmp_path, "Ana Ångström") == "Ana Ångström"


def test_the_owners_name_is_cut_to_what_bookstack_allows(tmp_path):
    """BookStack's profile takes at most 100 characters; the cut counts
    characters, not bytes, so a multi-byte name is not split mid-character."""
    assert _owner_name(tmp_path, "Å" * 150) == "Å" * 100


@pytest.mark.parametrize("name", [None, "", "  ", "A"])
def test_without_a_usable_name_the_owner_account_is_named_admin(tmp_path, name):
    """create-admin refuses a name under two characters, which would fail the
    first start; the chart's own default stands in."""
    assert _owner_name(tmp_path, name) == "Admin"


def test_the_deploy_dialog_does_not_ask_for_a_name():
    """The owner's name comes from their Freepod account. A deployment still
    holding the old `admin` value must drop it when it moves to this template."""
    schema = _catalog()["template"]["values_schema"]
    assert "admin" not in schema["properties"]
    assert not jsonschema.Draft202012Validator(schema).is_valid(
        {"host": "wiki.example.test", "auth": {"enabled": True}, "admin": {"name": "Ana"}}
    )


def test_a_platform_supplied_password_suppresses_the_generated_one(tmp_path):
    docs = _render(tmp_path, {"caelus": {"vars": {"secretName": "t-vars"}}})
    secrets = {d["metadata"]["name"] for d in docs if d["kind"] == "Secret"}
    assert secrets == {"t-db"}
    for name in ("setup", "bookstack"):
        sources = [s["secretRef"]["name"] for s in _containers(docs)[name]["envFrom"]]
        assert sources == ["t-vars", "t-db"]


def _env(container: dict) -> dict[str, dict]:
    return {e["name"]: e for e in container["env"]}


def _without(values: dict, path: str) -> dict:
    out = json.loads(json.dumps(values))
    *parents, leaf = path.split(".")
    node = out
    for key in parents:
        node = node[key]
    del node[leaf]
    return out


def test_without_sso_bookstack_keeps_its_own_accounts(tmp_path):
    containers = _containers(_render(tmp_path, {"caelus": {"vars": {"secretName": "t-vars"}}}))

    for name in ("setup", "bookstack"):
        env = _env(containers[name])
        assert env["AUTH_METHOD"]["value"] == "standard"
        assert not [key for key in env if key.startswith("OIDC_")]
    assert "BOOKSTACK_ADMIN_EXTERNAL_ID" not in _env(containers["setup"])


@pytest.mark.parametrize(
    "auth", [{"enabled": False, "protocol": "oidc"}, {"enabled": True, "protocol": "header"}]
)
def test_sso_needs_enabled_and_oidc(tmp_path, auth):
    containers = _containers(_render(tmp_path, {**SSO, "auth": {**auth, "access": "listed"}}))

    assert _env(containers["bookstack"])["AUTH_METHOD"]["value"] == "standard"


def test_sso_signs_in_through_the_freepod_provider(tmp_path):
    containers = _containers(_render(tmp_path, SSO))

    for name in ("setup", "bookstack"):
        env = _env(containers[name])
        value = {key: e.get("value") for key, e in env.items()}
        assert value["AUTH_METHOD"] == "oidc"
        assert value["AUTH_AUTO_INITIATE"] == "true"
        assert value["OIDC_NAME"] == "Freepod"
        assert value["OIDC_ISSUER"] == "https://login.example.test"
        assert value["OIDC_ISSUER_DISCOVER"] == "true"
        assert value["OIDC_CLIENT_ID"] == SSO["caelus"]["oidc"]["clientId"]
        assert env["OIDC_CLIENT_SECRET"]["valueFrom"]["secretKeyRef"] == {
            "name": "t-oidc",
            "key": "OIDC_CLIENT_SECRET",
        }


def test_sso_keys_the_owner_account_by_the_owners_subject(tmp_path):
    setup = _containers(_render(tmp_path, SSO))["setup"]
    env = {e["name"]: e.get("value") for e in setup["env"]}

    assert env["BOOKSTACK_ADMIN_EMAIL"] == "owner@example.test"
    assert env["BOOKSTACK_ADMIN_EXTERNAL_ID"] == SUBJECT
    assert '--external-auth-id="$BOOKSTACK_ADMIN_EXTERNAL_ID"' in setup["command"][-1]


def test_sso_gives_new_accounts_the_editor_role_until_the_owner_chooses(tmp_path):
    """BookStack leaves the registration role unset, which gives an account it
    creates at sign-in no role at all."""
    script = _containers(_render(tmp_path, SSO))["setup"]["command"][-1]

    assert 'setting()->has("registration-role")' in script
    assert 'where("display_name", "Editor")' in script


@pytest.mark.parametrize(
    "path",
    [
        "caelus.oidc.issuer",
        "caelus.oidc.clientId",
        "caelus.oidc.secretName",
        "caelus.owner.subject",
    ],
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


def test_the_template_declares_bookstacks_callback():
    auth = _catalog()["template"]["system_values"]["auth"]

    assert auth["oidc"]["redirectPaths"] == ["/oidc/callback"]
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
    ("auth", "password", "valid"),
    [
        ({"enabled": True}, None, True),
        ({"enabled": False}, None, False),
        ({"enabled": False}, "a-good-password", True),
    ],
)
def test_the_password_is_asked_for_only_without_sign_in(auth, password, valid):
    schema = _catalog()["template"]["values_schema"]
    values = {"host": "wiki.example.test", "auth": auth}
    if password:
        values["BOOKSTACK_ADMIN_PASSWORD"] = password

    assert jsonschema.Draft202012Validator(schema).is_valid(values) is valid
