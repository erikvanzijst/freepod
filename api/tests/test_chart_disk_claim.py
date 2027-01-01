"""Each catalog file names the claim that its chart sizes by the disk limit, and
the chart uses that limit for nothing else (storage-chart-contract)."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from tests.test_chart_release_label_contract import PLATFORM_KEY, PRODUCTS, _documents

pytestmark = [
    pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed"),
    pytest.mark.usefixtures("chart_dependencies"),
]

GIB = 1024**3
CATALOG = sorted(p.parent.name for p in (PRODUCTS / "catalog").glob("*/*.yaml"))

# What the platform and the install form always fill in.
VALUES = {
    "hostname": "app.example.test",
    "host": "app.example.test",
    "caelus": {
        "ssh": {"platformPublicKey": PLATFORM_KEY},
        "owner": {"id": "1", "email": "owner@example.test", "subject": "owner"},
        "oidc": {
            "issuer": "https://login.example.test/realms/r",
            "clientId": "app",
            "secretName": "oidc",
        },
        "appAuth": {"verifyUrl": "http://auth.example.test/verify"},
        "registry": {"prefix": "cr.test.example/u", "pullSecret": "registry-pull"},
        "objectStorage": {"secretName": "objects"},
        "database": {"secretName": "database"},
    },
}


def _merge(base: dict, over: dict) -> dict:
    merged = dict(base)
    for key, value in over.items():
        both = isinstance(value, dict) and isinstance(merged.get(key), dict)
        merged[key] = _merge(merged[key], value) if both else value
    return merged


def _flat(value, path=()) -> dict[tuple, object]:
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else None
    if not items:
        return {path: value}
    return {k: v for key, item in items for k, v in _flat(item, (*path, key)).items()}


def _render(chart: Path, release: str, catalog: dict, limit: int, tmp_path: Path) -> dict[tuple, object]:
    plan = {"storageBytes": limit, "storageSize": f"{limit // GIB}Gi"}
    values = _merge(catalog["template"].get("system_values") or {}, VALUES)
    values = _merge(values, {"caelus": {"plan": plan}})
    file = tmp_path / "values.yaml"
    file.write_text(yaml.safe_dump(values))
    result = subprocess.run(
        ["helm", "template", release, str(chart), "-f", str(file), "--skip-schema-validation"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    found = {}
    for _, doc in _documents(result.stdout):
        kind, name = doc["kind"], doc["metadata"]["name"]
        for template in (doc.get("spec") or {}).pop("volumeClaimTemplates", []):
            claim = f"{template['metadata']['name']}-{name}-0"
            found |= _flat(template, ("PersistentVolumeClaim", claim))
        found |= _flat(doc, (kind, name))
    return found


def sized_by_the_limit(slug: str, tmp_path: Path, chart: Path | None = None) -> dict[tuple, tuple]:
    """Everything in the rendered chart that differs between limits of 7 and 8 GiB."""
    catalog = yaml.safe_load((PRODUCTS / "catalog" / slug / f"{slug}.yaml").read_text())
    chart = chart or PRODUCTS / slug / "chart"
    release = f"{slug}-ab12cd"
    seven, again, eight = (_render(chart, release, catalog, n * GIB, tmp_path) for n in (7, 7, 8))
    # Generated secrets, and checksums of them, are new in every render.
    random = {path for path in seven.keys() | again.keys() if seven.get(path) != again.get(path)}
    return {
        path: (seven.get(path), eight.get(path))
        for path in seven.keys() | eight.keys()
        if path not in random and seven.get(path) != eight.get(path)
    }


def expected(claim: str | None, slug: str) -> dict[tuple, tuple]:
    if claim is None:
        return {}
    name = claim.replace("{release}", f"{slug}-ab12cd")
    return {("PersistentVolumeClaim", name, "spec", "resources", "requests", "storage"): ("7Gi", "8Gi")}


@pytest.mark.parametrize("slug", CATALOG)
def test_the_limit_sizes_only_the_claim_that_the_catalog_names(slug, tmp_path):
    product = yaml.safe_load((PRODUCTS / "catalog" / slug / f"{slug}.yaml").read_text())["product"]
    assert sized_by_the_limit(slug, tmp_path) == expected(product.get("disk_claim"), slug)
    assert (product.get("disk_claim") is None) == (slug == "custom")


def test_a_wrong_name_is_caught(tmp_path):
    assert sized_by_the_limit("immich", tmp_path) != expected("postgres", "immich")


def test_a_limit_used_elsewhere_is_caught(tmp_path):
    chart = tmp_path / "immich"
    shutil.copytree(PRODUCTS / "immich" / "chart", chart)
    (chart / "templates" / "other.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: other}\n"
        'data: {quota: "{{ .Values.caelus.plan.storageBytes }}"}\n'
    )
    assert ("ConfigMap", "other", "data", "quota") in sized_by_the_limit("immich", tmp_path, chart)
