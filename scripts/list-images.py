# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Print every container image the platform and the product catalog run.

Platform images are the literal image references in tf/. Product images come
from rendering each catalog product's published chart with its system values.
Images that upstream Helm charts in tf/ pick themselves are not listed.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

IMAGE_REF = re.compile(
    r"^(?:[a-z0-9.-]+(?::[0-9]+)?/)?[a-z0-9._-]+(?:/[a-z0-9._-]+)*"
    r"(?::[A-Za-z0-9._-]+)?(?:@sha256:[0-9a-f]{64})?$"
)

CAELUS_VALUES = {
    "api": {"environment": "prod", "secretName": "scan"},
    "appAuth": {"verifyUrl": "http://scan.invalid/verify"},
    "database": {"secretName": "scan"},
    "deployment": {"id": "00000000-0000-0000-0000-000000000000"},
    "ingress": {"enabled": True, "host": "scan.example.org", "tls": {"secretName": "scan"}},
    "objectStorage": {"secretName": "scan"},
    "office": {"secretName": "scan", "url": "https://office.example.org"},
    "oidc": {"clientId": "scan", "issuer": "https://login.example.org/realms/scan", "secretName": "scan"},
    "owner": {
        "email": "owner@example.org",
        "handle": "scan",
        "id": 1,
        "name": "Scan",
        "subject": "00000000-0000-0000-0000-000000000000",
    },
    "plan": {"storageBytes": 1073741824, "storageSize": "1Gi"},
    "registry": {"prefix": "cr.example.org/u/1", "pullSecret": "scan"},
    "releaseId": "scan",
    "vars": {"secretName": "scan"},
}


def terraform_images() -> set[str]:
    images = set()
    for path in (ROOT / "tf").rglob("*.tf"):
        for value in re.findall(r'"([^"\s]+)"', path.read_text()):
            value = value.replace("${local.image_tag}", "master")
            if "$" in value or ".svc" in value or ":" not in value.split("/")[-1]:
                continue
            if IMAGE_REF.match(value) and re.search(r"[a-z]", value.split(":")[0].split("@")[0]):
                images.add(value)
    return images


def canonical(ref: str) -> str:
    name, _, digest = ref.partition("@")
    repository, tag = name, ""
    if ":" in name.rsplit("/", 1)[-1]:
        repository, tag = name.rsplit(":", 1)
    first = repository.split("/", 1)[0]
    if "/" not in repository:
        repository = f"docker.io/library/{repository}"
    elif "." not in first and ":" not in first and first != "localhost":
        repository = f"docker.io/{repository}"
    return repository + (f":{tag}" if tag else "") + (f"@{digest}" if digest else "")


def dedupe(images: set[str]) -> list[str]:
    pinned = {ref.partition("@")[0] for ref in images if "@" in ref}
    return sorted(ref for ref in images if "@" in ref or ref not in pinned)


def hostname_paths(schema: dict, path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    paths = []
    if path and str(schema.get("title", "")).lower() == "hostname":
        paths.append(path)
    for key, child in (schema.get("properties") or {}).items():
        paths += hostname_paths(child, path + (key,))
    return paths


def merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


def collect(node, images: set[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "image" and isinstance(value, str):
                images.add(value)
            else:
                collect(value, images)
    elif isinstance(node, list):
        for item in node:
            collect(item, images)


def product_images(catalog_file: Path) -> set[str]:
    template = yaml.safe_load(catalog_file.read_text()).get("template") or {}
    values: dict = {"caelus": CAELUS_VALUES}
    for path in hostname_paths(template.get("values_schema") or {}):
        node = values
        for key in path[:-1]:
            node = node.setdefault(key, {})
        node[path[-1]] = "scan.example.org"
    merge(values, template.get("system_values") or {})

    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as values_file:
        yaml.safe_dump(values, values_file)
        values_file.flush()
        rendered = subprocess.run(
            ["helm", "template", "scan", template["chart_ref"],
             "--version", str(template["chart_version"]), "-f", values_file.name],
            capture_output=True, text=True,
        )
    if rendered.returncode:
        raise RuntimeError(f"{catalog_file}: {rendered.stderr.strip()}")

    images: set[str] = set()
    for document in yaml.safe_load_all(rendered.stdout):
        collect(document, images)
    return images


def main() -> int:
    images = terraform_images()
    failed = False
    for catalog_file in sorted((ROOT / "products" / "catalog").glob("*/*.yaml")):
        if catalog_file.name == "releases.yaml":
            continue
        try:
            images |= product_images(catalog_file)
        except RuntimeError as error:
            print(error, file=sys.stderr)
            failed = True
    print("\n".join(dedupe({canonical(ref) for ref in images})))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
