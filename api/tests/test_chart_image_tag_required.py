"""A chart whose image tag the catalog pins refuses to render without one."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from tests.test_chart_release_label_contract import MINIMUM_VALUES, PLATFORM_KEY, PRODUCTS

pytestmark = [
    pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed"),
    pytest.mark.usefixtures("chart_dependencies"),
]

CHARTS = [
    "bookstack",
    "discourse",
    "docmost",
    "immich",
    "lemmy",
    "nextcloud",
    "nextcloud-sso",
    "openproject",
    "photoprism",
    "vaultwarden",
]


@pytest.mark.parametrize("chart", CHARTS)
def test_a_render_without_an_image_tag_fails(chart):
    args = [
        "helm", "template", "t", str(PRODUCTS / chart / "chart"),
        "--set-string", f"caelus.ssh.platformPublicKey={PLATFORM_KEY}",
        "--set", "host=app.example.test",
    ]
    for key, value in MINIMUM_VALUES.get(chart, {}).items():
        if key != "image.tag":
            args += ["--set", f"{key}={value}"]
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode != 0
    assert "image.tag is required" in result.stderr or "/image/tag" in result.stderr, result.stderr
