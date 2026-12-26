"""The egress gate init container (app/egress_gate.py).

That every product chart's pods get it is tested through the post-renderer, in
test_post_render.py. Its script runs here against a fake probe: a ``timeout`` on
the PATH that exits with the statuses it is given, in turn and then again.
Bash counts SECONDS in whole wall-clock seconds, so a deadline of 1 can end
after a few milliseconds: the tests that run to the deadline give it 2.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from app import egress_gate

GATE = egress_gate.gate_container(image="gate:1", deadline_seconds=60)

REFUSED = 1
CONNECTED = 0
TIMED_OUT = 124

FAKE_TIMEOUT = """#!/usr/bin/env bash
mapfile -t s < "$FAKE_PROBE_STATUSES"
printf '%s\\n' "${s[@]:1}" "${s[0]}" > "$FAKE_PROBE_STATUSES"
echo >> "$FAKE_PROBE_CALLS"
exit "${s[0]}"
"""


def _run_gate(
    tmp_path: Path, statuses: list[int], *, deadline_seconds: int = 60
) -> tuple[subprocess.CompletedProcess, int]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "timeout"
    fake.write_text(FAKE_TIMEOUT)
    fake.chmod(0o755)
    (tmp_path / "statuses").write_text("".join(f"{s}\n" for s in statuses))
    calls = tmp_path / "calls"
    calls.touch()
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "KUBERNETES_SERVICE_HOST": "10.43.0.1",
        "KUBERNETES_SERVICE_PORT": "443",
        "GATE_DEADLINE_SECONDS": str(deadline_seconds),
        "FAKE_PROBE_STATUSES": str(tmp_path / "statuses"),
        "FAKE_PROBE_CALLS": str(calls),
    }
    result = subprocess.run(
        ["bash", "-c", egress_gate.GATE_SCRIPT],
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result, len(calls.read_text().splitlines())


def test_two_refusals_in_a_row_start_the_pod(tmp_path):
    result, probes = _run_gate(tmp_path, [REFUSED])
    assert result.returncode == 0, result.stderr
    assert "egress is jailed" in result.stdout
    assert probes == 2


def test_the_gate_holds_the_pod_while_the_api_server_is_reachable(tmp_path):
    result, probes = _run_gate(tmp_path, [CONNECTED, CONNECTED, REFUSED, REFUSED])
    assert result.returncode == 0, result.stderr
    assert probes == 4


@pytest.mark.parametrize("status", [TIMED_OUT, 125])
def test_a_probe_that_is_not_refused_never_starts_the_pod(tmp_path, status):
    result, probes = _run_gate(tmp_path, [status], deadline_seconds=2)
    assert result.returncode == 1
    assert "refusing to start the pod" in result.stderr
    assert probes >= 2


def test_a_timeout_between_refusals_resets_the_count(tmp_path):
    result, probes = _run_gate(tmp_path, [REFUSED, TIMED_OUT], deadline_seconds=2)
    assert result.returncode == 1
    assert probes >= 3


def _init_names(pod: dict) -> list[str]:
    return [c["name"] for c in pod.get("initContainers") or []]


def test_a_pod_without_init_containers_gets_the_gate():
    pod = {"containers": [{"name": "app"}]}
    egress_gate.inject(pod, GATE)
    assert pod["initContainers"] == [GATE]


def test_the_gate_runs_before_the_charts_own_init_containers():
    pod = {"containers": [{"name": "app"}], "initContainers": [{"name": "migrate", "image": "app:1"}]}
    egress_gate.inject(pod, GATE)
    assert _init_names(pod) == [egress_gate.CONTAINER_NAME, "migrate"]


def test_a_chart_cannot_supply_its_own_gate():
    impostor = {"name": egress_gate.CONTAINER_NAME, "image": "evil:1", "command": ["true"]}
    pod = {"containers": [{"name": "app"}], "initContainers": [{"name": "migrate"}, impostor]}
    egress_gate.inject(pod, GATE)
    assert pod["initContainers"] == [GATE, {"name": "migrate"}]


def test_the_gate_satisfies_pod_security_baseline_and_nonroot_pods():
    sc = GATE["securityContext"]
    assert sc["runAsNonRoot"] is True and sc["runAsUser"] != 0
    assert sc["allowPrivilegeEscalation"] is False
    assert "privileged" not in sc
