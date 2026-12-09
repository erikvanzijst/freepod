"""The catalog's pinned version reaches the PhotoPrism container.

`upstream.version_path` points into `template.system_values`, and the upgrader
writes the winning tag there and nowhere else. Nothing in the chart's own
release consults the catalog, so a key the chart does not read would leave the
upgrader bumping a value that never reaches a pod, silently.

PhotoPrism's versions are six-digit dates, which makes the pin unusual among
the curated products: written unquoted it is a YAML integer, and the chart's
values schema refuses it. Rendering the catalog's own system values is what
keeps that from reaching a tenant. Shells out to a real `helm template`;
skipped when helm is unavailable.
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
CHART = PRODUCTS / "photoprism" / "chart"
CATALOG = PRODUCTS / "catalog" / "photoprism" / "photoprism.yaml"
REPOSITORY = "docker.io/photoprism/photoprism"

pytestmark = [
    pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed"),
    pytest.mark.usefixtures("chart_dependencies"),
]


def _photoprism_tags(tmp_path: Path, values: dict) -> set[str]:
    values_file = tmp_path / "values.yaml"
    values_file.write_text(yaml.safe_dump({"host": "photos.example.test", "image": {"tag": "test"}, **values}))
    result = subprocess.run(
        ["helm", "template", "t", str(CHART), "-f", str(values_file)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    tags = set()
    for doc in yaml.safe_load_all(result.stdout):
        pod = ((doc or {}).get("spec") or {}).get("template", {}).get("spec", {})
        for container in pod.get("initContainers", []) + pod.get("containers", []):
            repo, _, tag = container["image"].rpartition(":")
            if repo == REPOSITORY:
                tags.add(tag)
    return tags


def _catalog() -> dict:
    return yaml.safe_load(CATALOG.read_text())


def test_catalog_version_path_drives_the_photoprism_image(tmp_path):
    catalog = _catalog()
    node = catalog
    for key in catalog["upstream"]["version_path"].split("."):
        node = node[key]

    assert _photoprism_tags(tmp_path, catalog["template"]["system_values"]) == {node}


def test_the_pinned_version_is_a_string():
    """A date read as an integer renders as one and fails the values schema."""
    assert isinstance(_catalog()["template"]["system_values"]["image"]["tag"], str)


def test_an_overridden_tag_reaches_the_container(tmp_path):
    assert _photoprism_tags(tmp_path, {"image": {"tag": "999999"}}) == {"999999"}


SUBJECT = "6f1c2d3e-aaaa-bbbb-cccc-0123456789ab"

SSO = {
    "auth": {"enabled": True, "protocol": "oidc", "access": "listed"},
    "caelus": {
        "oidc": {
            "issuer": "https://login.example.test",
            "clientId": "0e7c2c9e-1111-2222-3333-444455556666",
            "secretName": "t-oidc",
        },
        "owner": {"email": "owner@example.test", "subject": SUBJECT, "handle": "alice"},
    },
}


def _helm_template(tmp_path: Path, values: dict) -> subprocess.CompletedProcess:
    values_file = tmp_path / "values.yaml"
    values_file.write_text(yaml.safe_dump({"host": "photos.example.test", "image": {"tag": "test"}, **values}))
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


def _env(container: dict) -> dict[str, dict]:
    return {e["name"]: e for e in container["env"]}


def _secrets(docs: list[dict]) -> set[str]:
    return {doc["metadata"]["name"] for doc in docs if doc.get("kind") == "Secret"}


def _without(values: dict, path: str) -> dict:
    out = json.loads(json.dumps(values))
    *parents, leaf = path.split(".")
    node = out
    for key in parents:
        node = node[key]
    del node[leaf]
    return out


def test_without_sso_photoprism_keeps_its_own_accounts(tmp_path):
    docs = _render(tmp_path, {"caelus": {"vars": {"secretName": "t-vars"}}})
    containers = _containers(docs)
    env = _env(containers["photoprism"])

    assert not [key for key in env if key.startswith("PHOTOPRISM_OIDC_")]
    assert "owner" not in containers
    assert env["PHOTOPRISM_ADMIN_USER"]["value"] == "admin"
    assert [s["secretRef"]["name"] for s in containers["photoprism"]["envFrom"]] == ["t-vars", "t-db"]


@pytest.mark.parametrize(
    "auth", [{"enabled": False, "protocol": "oidc"}, {"enabled": True, "protocol": "header"}]
)
def test_sso_needs_enabled_and_oidc(tmp_path, auth):
    containers = _containers(_render(tmp_path, {**SSO, "auth": {**auth, "access": "listed"}}))

    assert "PHOTOPRISM_OIDC_URI" not in _env(containers["photoprism"])
    assert "owner" not in containers


def test_sso_signs_in_through_the_freepod_provider(tmp_path):
    env = _env(_containers(_render(tmp_path, SSO))["photoprism"])
    value = {key: e.get("value") for key, e in env.items()}

    assert value["PHOTOPRISM_OIDC_URI"] == "https://login.example.test"
    assert value["PHOTOPRISM_OIDC_CLIENT"] == SSO["caelus"]["oidc"]["clientId"]
    assert value["PHOTOPRISM_OIDC_PROVIDER"] == "Freepod"
    assert value["PHOTOPRISM_OIDC_REDIRECT"] == "true"
    assert env["PHOTOPRISM_OIDC_SECRET"]["valueFrom"]["secretKeyRef"] == {
        "name": "t-oidc",
        "key": "OIDC_CLIENT_SECRET",
    }


def test_sso_gives_people_on_the_access_list_an_account(tmp_path):
    env = _env(_containers(_render(tmp_path, SSO))["photoprism"])

    assert env["PHOTOPRISM_OIDC_REGISTER"]["value"] == "true"


def test_sso_binds_the_owner_account_to_the_owners_subject(tmp_path):
    owner = _containers(_render(tmp_path, SSO))["owner"]
    env = {e["name"]: e.get("value") for e in owner["env"]}
    script = owner["command"][-1]

    assert env["OWNER_SUBJECT"] == SUBJECT
    assert env["PHOTOPRISM_ADMIN_USER"] == "alice"
    assert script.index("photoprism migrations run") < script.index("photoprism users mod")
    assert '$col["Super Admin"] == "Yes"' in script
    assert '--auth oidc --auth-id "$OWNER_SUBJECT" "$owner"' in script


def test_sso_binds_the_owner_account_only_once(tmp_path):
    """`users mod --auth` signs the account out everywhere, so running it on
    every start would sign the owner out on every restart."""
    script = _containers(_render(tmp_path, SSO))["owner"]["command"][-1]

    assert '$col["Authentication"] != "OIDC"' in script
    assert script.index('!= "OIDC"') < script.index("photoprism users mod")


def test_sso_names_the_owner_account_after_the_owners_handle(tmp_path):
    env = _env(_containers(_render(tmp_path, SSO))["photoprism"])

    assert env["PHOTOPRISM_ADMIN_USER"]["value"] == "alice"


def test_sso_without_a_handle_names_the_owner_account_admin(tmp_path):
    env = _env(_containers(_render(tmp_path, _without(SSO, "caelus.owner.handle")))["photoprism"])

    assert env["PHOTOPRISM_ADMIN_USER"]["value"] == "admin"


def test_sso_gives_the_owner_no_password(tmp_path):
    """A deployment with SSO has no vars, so without this the generated
    standalone password would become the owner's."""
    docs = _render(tmp_path, SSO)

    assert _secrets(docs) == {"t-db"}
    sources = [s["secretRef"]["name"] for s in _containers(docs)["photoprism"]["envFrom"]]
    assert sources == ["t-db"]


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


def test_the_template_declares_photoprisms_callback():
    auth = _catalog()["template"]["system_values"]["auth"]

    assert auth["oidc"]["redirectPaths"] == ["/api/v1/oidc/redirect"]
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
    ("auth", "account", "valid"),
    [
        ({"enabled": True}, False, True),
        ({"enabled": False}, False, False),
        ({"enabled": False}, True, True),
    ],
)
def test_the_account_is_asked_for_only_without_sign_in(auth, account, valid):
    schema = _catalog()["template"]["values_schema"]
    values = {"host": "photos.example.test", "auth": auth}
    if account:
        values |= {"admin": {"username": "alice"}, "PHOTOPRISM_ADMIN_PASSWORD": "a-good-password"}

    assert jsonschema.Draft202012Validator(schema).is_valid(values) is valid
