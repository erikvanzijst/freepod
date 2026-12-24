"""The Kubernetes side of a build: the Job manifest, and the calls against it.

Everything that talks to the cluster goes through ``BuildJobClient``, so the
worker's logic can be tested against a fake without a cluster. The real
implementation shells out to ``kubectl``, matching ``app/provisioner.py``.

One call deliberately does *not* use ``app/proc.py``: reading a build's output.
``proc.CommandRunner`` is typed ``CompletedProcess[str]`` and decodes, and build
output is a tenant-controlled byte stream that must reach the ``bytea`` log
column unmodified — see design D12.
"""

from __future__ import annotations

import json
import logging
import math
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from tempfile import NamedTemporaryFile
from typing import Any, Protocol
from uuid import UUID

from app import egress_gate
from app.config import CaelusSettings
from app.proc import run_command
from app.services import registry_tokens

logger = logging.getLogger(__name__)

# Selects a build's pods without depending on the Job's own naming.
BUILD_ID_LABEL = "caelus.dev/build-id"

CACHE_SLOT_LABEL = "caelus.dev/build-cache-slot"
COMPONENT_LABEL = "app.kubernetes.io/component"
SEED_COMPONENT = "build-seed"
SELECTED_NODE_ANNOTATION = "volume.kubernetes.io/selected-node"

JOB_NAME_PREFIX = "build-"

# The build tree. Bounded because a tenant controls what gets written here:
# the extracted source (capped in the builder at 800 MiB) plus whatever the
# build itself produces.
WORK_DIR = "/home/user/work"
WORK_SIZE_LIMIT = "2Gi"

# BuildKit's own state, on an emptyDir when the build has no pool volume. Much
# larger than the work tree because a dependency install writes every layer
# here. BuildKit's default GC policy is sized for a dedicated builder, so the
# bound is the emptyDir's; a pool volume is bounded by the GC policy the
# worker passes instead.
BUILDKIT_DIR = "/home/user/.local/share/buildkit"
BUILDKIT_SIZE_LIMIT = "6Gi"

WORK_VOLUME = "work"
BUILDKIT_VOLUME = "buildkit"
# gVisor serves an unmounted /tmp from the sandbox's memory; this keeps it on
# disk and inside the ephemeral-storage limit, as on the default runtime.
TMP_VOLUME = "tmp"

# The node label and taint key naming a pool of nodes reserved for tenant code.
NODE_POOL_LABEL = "caelus.dev/node-pool"

SEED_CPU_REQUEST = "100m"

# Resource envelope for one build. On a
# fallback to a shared node, the 500m request is what weighs the build against
# tenant traffic under contention. ephemeral-storage must cover both emptyDirs,
# since they count against it.
CPU_REQUEST = "500m"
CPU_LIMIT = "6"
MEMORY_REQUEST = "1Gi"
MEMORY_LIMIT = "8Gi"
EPHEMERAL_STORAGE_LIMIT = "8Gi"

# The gVisor sandbox's own CPU and memory. A sandboxed build's container adds them
# to its requests and limits, so they are reserved, and billed, with the build.
SANDBOX_CPU = "10m"
SANDBOX_MEMORY = "80Mi"

# How long a finished Job (and its pod, and therefore its logs) survives.
# This is the window in which a restarted worker can still adopt an outcome
# rather than losing it, so it is generous relative to the poll interval.
TTL_SECONDS_AFTER_FINISHED = 3600

MIRRORED_REPOSITORIES = (
    "railwayapp/railpack-frontend",
    "railwayapp/railpack-builder",
    "railwayapp/railpack-runtime",
    "docker/dockerfile",
)

# Past the build's deadline, so a build that runs to it can still push (D7).
CAPABILITY_MARGIN_SECONDS = 600


def job_name(build_id: UUID | str) -> str:
    return f"{JOB_NAME_PREFIX}{build_id}"


def _mirrored_access() -> list[dict[str, Any]]:
    return [{"type": "repository", "name": n, "actions": ["pull"]} for n in MIRRORED_REPOSITORIES]


def build_access(user_id: int) -> list[dict[str, Any]]:
    """Everything one build may touch, by exact name (D8)."""
    return [
        {
            "type": "repository",
            "name": registry_tokens.image_repository(user_id),
            "actions": ["pull", "push"],
        },
        *_mirrored_access(),
    ]


def seed_access() -> list[dict[str, Any]]:
    return _mirrored_access()


def build_capability(*, build_id: UUID | str, user_id: int, settings: CaelusSettings) -> str:
    """The build's registry authorization, minted here and handed to the pod (D7)."""
    return registry_tokens.mint(
        registry_tokens.signer(settings),
        issuer=settings.registry_token_issuer,
        audience=settings.registry_host,
        subject=f"build:{build_id}",
        access=build_access(user_id),
        ttl_seconds=settings.build_deadline_seconds + CAPABILITY_MARGIN_SECONDS,
    ).token


def seed_capability(*, name: str, settings: CaelusSettings) -> str:
    return registry_tokens.mint(
        registry_tokens.signer(settings),
        issuer=settings.registry_token_issuer,
        audience=settings.registry_host,
        subject=f"seed:{name}",
        access=seed_access(),
        ttl_seconds=settings.build_seed_deadline_seconds + CAPABILITY_MARGIN_SECONDS,
    ).token


def cache_pvc_name(slot: int, generation: int) -> str:
    return f"buildkit-cache-{slot}-g{generation}"


def seed_job_name(slot: int, generation: int) -> str:
    return f"caelus-seed-{slot}-g{generation}"


def cache_pvc_manifest(
    *, slot: int, generation: int, node: str, settings: CaelusSettings
) -> dict[str, Any]:
    """A pool volume, provisioned on `node` before any pod needs it."""
    return {
        "apiVersion": "v1",
        "kind": "PersistentVolumeClaim",
        "metadata": {
            "name": cache_pvc_name(slot, generation),
            "namespace": settings.builds_namespace,
            "labels": {
                CACHE_SLOT_LABEL: str(slot),
                "app.kubernetes.io/managed-by": "caelus",
            },
            "annotations": {SELECTED_NODE_ANNOTATION: node},
        },
        "spec": {
            "accessModes": ["ReadWriteOnce"],
            "storageClassName": settings.build_cache_storage_class,
            "resources": {"requests": {"storage": str(int(settings.build_cache_max_used))}},
        },
    }


def _gc_env(settings: CaelusSettings) -> list[dict[str, str]]:
    return [
        {"name": "CAELUS_BUILDKIT_GC", "value": "1"},
        {"name": "CAELUS_BUILDKIT_RESERVED", "value": str(int(settings.build_cache_reserved))},
        {"name": "CAELUS_BUILDKIT_MAX_USED", "value": str(int(settings.build_cache_max_used))},
        {"name": "CAELUS_BUILDKIT_MIN_FREE", "value": str(int(settings.build_cache_min_free))},
    ]


def node_pool_scheduling(pool: str) -> dict[str, Any]:
    """Tolerate the pool's taint and prefer its nodes, without requiring them:
    a build still runs elsewhere while the pool has no schedulable node."""
    return {
        "tolerations": [
            {"key": NODE_POOL_LABEL, "operator": "Equal", "value": pool, "effect": "NoSchedule"}
        ],
        "affinity": {
            "nodeAffinity": {
                "preferredDuringSchedulingIgnoredDuringExecution": [
                    {
                        "weight": 100,
                        "preference": {
                            "matchExpressions": [
                                {"key": NODE_POOL_LABEL, "operator": "In", "values": [pool]}
                            ]
                        },
                    }
                ]
            }
        },
    }


def build_job_manifest(
    *,
    build_id: UUID | str,
    user_id: int,
    artifact_url: str,
    settings: CaelusSettings,
    cache_pvc: str | None = None,
) -> dict[str, Any]:
    """The Job that runs one build.

    Security posture, and why each part is what it is:

    - ``serviceAccountName`` is the permissionless builder account and
      ``automountServiceAccountToken`` is false, so there is no Kubernetes
      credential in the pod even by accident.
    - With ``build_runtime_class`` set, the pod runs in that sandbox (gVisor),
      which handles BuildKit's user namespace and mounts itself, so both
      container profiles stay ``RuntimeDefault`` and ``/tmp`` gets a disk-backed
      volume instead of the sandbox's memory-backed one.
    - Without it, ``seccompProfile`` and ``appArmorProfile`` are ``Unconfined``,
      because rootless BuildKit must create a user namespace and mount inside
      it, which the default profiles block on the host kernel. Either way the pod
      is unprivileged, running as uid 1000 with no host mounts and no host
      network.
    - ``backoffLimit: 0`` — a failed build is terminal and is never retried
      automatically. Recovery is creating a new build.
    - The egress gate runs first, so no build step runs before the namespace's
      NetworkPolicy is enforced for the pod (``app/egress_gate.py``).
    - ``activeDeadlineSeconds`` puts the deadline where Kubernetes will enforce
      it even if no worker is alive; the worker only intervenes past a grace
      period, as a backstop.
    - With ``cache_pvc``, BuildKit's state is that pool volume, which holds no
      other owner's state (build-cache-volumes), instead of an emptyDir.
    """
    _require_builder_image(settings)
    capability = build_capability(build_id=build_id, user_id=user_id, settings=settings)
    labels = {
        BUILD_ID_LABEL: str(build_id),
        "app.kubernetes.io/managed-by": "caelus",
        COMPONENT_LABEL: "build",
    }
    env = [
        {"name": "CAELUS_ARTIFACT_URL", "value": artifact_url},
        {"name": "CAELUS_USER_ID", "value": str(user_id)},
        {"name": "CAELUS_BUILD_ID", "value": str(build_id)},
        {"name": "CAELUS_REGISTRY", "value": settings.registry_host},
        {"name": "CAELUS_REGISTRY_TOKEN", "value": capability},
        {"name": "CAELUS_WORKDIR", "value": WORK_DIR},
        {"name": "CAELUS_ARTIFACT_MAX_BYTES", "value": str(settings.artifact_max_bytes)},
    ]
    if cache_pvc is not None:
        env += _gc_env(settings)
    return _job_manifest(
        name=job_name(build_id),
        labels=labels,
        env=env,
        cpu_request=CPU_REQUEST,
        deadline_seconds=settings.build_deadline_seconds,
        cache_pvc=cache_pvc,
        settings=settings,
    )


def seed_job_manifest(
    *, slot: int, generation: int, settings: CaelusSettings
) -> dict[str, Any]:
    """The Job that fills a slot's spare volume with platform input only.

    No artifact, owner or build id: the builder's seed mode reads none, and
    without the build-id label the build read helpers never see the pod.
    """
    _require_builder_image(settings)
    name = seed_job_name(slot, generation)
    env = [
        {"name": "CAELUS_SEED", "value": "1"},
        {"name": "CAELUS_REGISTRY", "value": settings.registry_host},
        {"name": "CAELUS_REGISTRY_TOKEN", "value": seed_capability(name=name, settings=settings)},
        {"name": "CAELUS_WORKDIR", "value": WORK_DIR},
        *_gc_env(settings),
    ]
    return _job_manifest(
        name=name,
        labels={
            "app.kubernetes.io/managed-by": "caelus",
            COMPONENT_LABEL: SEED_COMPONENT,
            CACHE_SLOT_LABEL: str(slot),
        },
        env=env,
        cpu_request=SEED_CPU_REQUEST,
        deadline_seconds=settings.build_seed_deadline_seconds,
        cache_pvc=cache_pvc_name(slot, generation),
        settings=settings,
    )


def _plus_cpu(quantity: str, extra: str) -> str:
    """The sum of two CPU quantities, in millicores. Only the forms this module uses."""

    def millicores(q: str) -> int:
        return int(q[:-1]) if q.endswith("m") else int(q) * 1000

    return f"{millicores(quantity) + millicores(extra)}m"


def _plus_memory(quantity: str, extra: str) -> str:
    """The sum of two memory quantities, in MiB. Only the forms this module uses."""

    def mebibytes(q: str) -> int:
        return int(q[:-2]) * {"Mi": 1, "Gi": 1024}[q[-2:]]

    return f"{mebibytes(quantity) + mebibytes(extra)}Mi"


def _require_builder_image(settings: CaelusSettings) -> None:
    if not settings.builder_image:
        raise ValueError(
            "CAELUS_BUILDER_IMAGE is not set; the build worker cannot run a build "
            "without one. It is supplied by Terraform (builder_image in tf/app)."
        )


def _job_manifest(
    *,
    name: str,
    labels: dict[str, str],
    env: list[dict[str, str]],
    cpu_request: str,
    deadline_seconds: int,
    cache_pvc: str | None,
    settings: CaelusSettings,
) -> dict[str, Any]:
    sandboxed = bool(settings.build_runtime_class)
    profile = "RuntimeDefault" if sandboxed else "Unconfined"
    buildkit_volume: dict[str, Any] = (
        {"name": BUILDKIT_VOLUME, "persistentVolumeClaim": {"claimName": cache_pvc}}
        if cache_pvc is not None
        else {"name": BUILDKIT_VOLUME, "emptyDir": {"sizeLimit": BUILDKIT_SIZE_LIMIT}}
    )
    manifest = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": name,
            "namespace": settings.builds_namespace,
            "labels": dict(labels),
        },
        "spec": {
            "backoffLimit": 0,
            "activeDeadlineSeconds": deadline_seconds,
            "ttlSecondsAfterFinished": TTL_SECONDS_AFTER_FINISHED,
            "template": {
                "metadata": {"labels": dict(labels)},
                "spec": {
                    "restartPolicy": "Never",
                    "serviceAccountName": "caelus-builder",
                    "automountServiceAccountToken": False,
                    "securityContext": {
                        "runAsUser": 1000,
                        "runAsGroup": 1000,
                        "seccompProfile": {"type": profile},
                        "appArmorProfile": {"type": profile},
                    },
                    "containers": [
                        {
                            "name": "build",
                            "image": settings.builder_image,
                            # The pod's result. Kubernetes surfaces this through
                            # pod status, which is how the build reports its
                            # image without holding any credential.
                            "terminationMessagePath": "/dev/termination-log",
                            "terminationMessagePolicy": "File",
                            "env": env,
                            "resources": {
                                "requests": {
                                    "cpu": cpu_request,
                                    "memory": MEMORY_REQUEST,
                                },
                                "limits": {
                                    "cpu": CPU_LIMIT,
                                    "memory": MEMORY_LIMIT,
                                    "ephemeral-storage": EPHEMERAL_STORAGE_LIMIT,
                                },
                            },
                            "volumeMounts": [
                                {"name": WORK_VOLUME, "mountPath": WORK_DIR},
                                {"name": BUILDKIT_VOLUME, "mountPath": BUILDKIT_DIR},
                            ],
                        }
                    ],
                    "volumes": [
                        {"name": WORK_VOLUME, "emptyDir": {"sizeLimit": WORK_SIZE_LIMIT}},
                        buildkit_volume,
                    ],
                },
            },
        },
    }
    if settings.build_node_pool:
        manifest["spec"]["template"]["spec"].update(node_pool_scheduling(settings.build_node_pool))
    if sandboxed:
        pod = manifest["spec"]["template"]["spec"]
        pod["runtimeClassName"] = settings.build_runtime_class
        resources = pod["containers"][0]["resources"]
        for bound in ("requests", "limits"):
            resources[bound]["cpu"] = _plus_cpu(resources[bound]["cpu"], SANDBOX_CPU)
            resources[bound]["memory"] = _plus_memory(resources[bound]["memory"], SANDBOX_MEMORY)
        pod["containers"][0]["volumeMounts"].append({"name": TMP_VOLUME, "mountPath": "/tmp"})
        pod["volumes"].append({"name": TMP_VOLUME, "emptyDir": {}})
    # Builds run tenant code with network access, and are created by kubectl
    # rather than Helm, so the post-renderer never sees them.
    egress_gate.inject(
        manifest["spec"]["template"]["spec"],
        egress_gate.gate_container(
            image=settings.egress_gate_image,
            deadline_seconds=settings.egress_gate_deadline_seconds,
        ),
    )
    return manifest


class BuildJobClient(Protocol):
    """The cluster operations a build worker performs.

    Narrow on purpose: this is the seam the worker's tests replace, so every
    method here is one the fake has to be honest about.
    """

    def create_job(self, manifest: dict[str, Any]) -> None: ...

    def get_job(self, name: str) -> dict[str, Any] | None: ...

    def delete_job(self, name: str) -> None: ...

    def read_log(self, build_id: str) -> bytes | None: ...

    def read_termination_message(self, build_id: str) -> str | None: ...

    def read_gate_failure(self, build_id: str) -> str | None: ...

    def read_eviction(self, build_id: str) -> str | None: ...

    def read_oom_kill(self, build_id: str) -> bool: ...

    def build_pool_node(self, pool: str) -> str | None: ...

    def ensure_pvc(self, manifest: dict[str, Any]) -> None: ...

    def ensure_job(self, manifest: dict[str, Any]) -> None: ...

    def list_cache_pvcs(self) -> list["ClusterObject"]: ...

    def list_seed_jobs(self) -> list["ClusterObject"]: ...

    def delete_pvc(self, name: str) -> None: ...

    def list_released_cache_pvs(
        self, storage_class: str, *, released_before: datetime
    ) -> list[str]: ...


@dataclass(frozen=True)
class ClusterObject:
    name: str
    deleting: bool


class PvcTerminating(Exception):
    """A pool volume that is wanted exists but is being deleted."""


def _since(timestamp: str | None, moment: datetime) -> bool:
    if not timestamp:
        return False
    try:
        at = datetime.fromisoformat(timestamp)
    except ValueError:
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return at > moment


def _get_json(args: list[str]) -> dict[str, Any] | None:
    completed = subprocess.run(
        ["kubectl", "get", *args, "-o", "json"], capture_output=True, text=True, check=False
    )
    if completed.returncode != 0:
        return None
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError:
        return None


def _list(args: list[str]) -> list[dict[str, Any]]:
    """The listed items; a failed list raises, since the sweep must not read it as empty."""
    completed = subprocess.run(
        ["kubectl", "get", *args, "-o", "json"], capture_output=True, text=True, check=False
    )
    if completed.returncode != 0:
        raise RuntimeError(f"kubectl get {' '.join(args)} failed: {completed.stderr.strip()}")
    return json.loads(completed.stdout).get("items", [])


def _objects(items: list[dict[str, Any]]) -> list[ClusterObject]:
    return [
        ClusterObject(
            name=item["metadata"]["name"],
            deleting=bool(item["metadata"].get("deletionTimestamp")),
        )
        for item in items
    ]


def _node_ready(node: dict[str, Any]) -> bool:
    if node.get("spec", {}).get("unschedulable"):
        return False
    return any(
        c.get("type") == "Ready" and c.get("status") == "True"
        for c in node.get("status", {}).get("conditions", [])
    )


class KubectlBuildJobClient:
    """``BuildJobClient`` over the ``kubectl`` binary."""

    def __init__(self, *, namespace: str) -> None:
        self._namespace = namespace

    def create_job(self, manifest: dict[str, Any]) -> None:
        self.create(manifest, what="build Job")

    def get_job(self, name: str) -> dict[str, Any] | None:
        """The Job, or None when it does not exist.

        A missing Job is an ordinary outcome — it may have been reaped by its
        TTL, or deleted by the deadline backstop — so it is not an error.
        """
        completed = subprocess.run(
            ["kubectl", "get", "job", name, "-n", self._namespace, "-o", "json"],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            return None
        try:
            return json.loads(completed.stdout)
        except json.JSONDecodeError:
            logger.warning("Unparseable Job JSON for %s", name)
            return None

    def delete_job(self, name: str) -> None:
        subprocess.run(
            [
                "kubectl", "delete", "job", name,
                "-n", self._namespace,
                "--ignore-not-found=true",
                # The pod goes with the Job; leaving it would keep consuming
                # the node after the build has been given up on.
                "--cascade=foreground",
                "--wait=false",
            ],
            capture_output=True,
            check=False,
        )

    def read_log(self, build_id: str) -> bytes | None:
        """A build's output so far, as raw bytes.

        Deliberately not routed through ``app/proc.py``: that decodes to ``str``,
        and this output is tenant-controlled bytes bound for a ``bytea`` column.
        Decoding here would force a lossy conversion that also shifts the byte
        offsets clients poll the log endpoint with.

        Returns None when there is nothing to read yet (the pod has not started,
        or has already been reaped), which is not a failure.
        """
        completed = subprocess.run(
            [
                "kubectl", "logs",
                "-n", self._namespace,
                "-l", f"{BUILD_ID_LABEL}={build_id}",
                "-c", "build",
                "--tail=-1",
                # Without this kubectl prints only the first pod's logs silently;
                # with backoffLimit 0 there is only ever one, but be explicit.
                "--max-log-requests=1",
            ],
            capture_output=True,
            check=False,
        )
        if completed.returncode != 0:
            return None
        return completed.stdout

    def _pods(self, build_id: str) -> list[dict[str, Any]]:
        completed = subprocess.run(
            [
                "kubectl", "get", "pods",
                "-n", self._namespace,
                "-l", f"{BUILD_ID_LABEL}={build_id}",
                "-o", "json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            return []
        try:
            return json.loads(completed.stdout).get("items", [])
        except json.JSONDecodeError:
            return []

    def read_termination_message(self, build_id: str) -> str | None:
        """The build container's termination message, if it has terminated."""
        for pod in self._pods(build_id):
            for status in pod.get("status", {}).get("containerStatuses", []):
                terminated = status.get("state", {}).get("terminated")
                if terminated and terminated.get("message"):
                    return terminated["message"]
        return None

    def read_gate_failure(self, build_id: str) -> str | None:
        """Why the egress gate failed the pod, if it did."""
        for pod in self._pods(build_id):
            for status in pod.get("status", {}).get("initContainerStatuses", []):
                if status.get("name") != egress_gate.CONTAINER_NAME:
                    continue
                terminated = status.get("state", {}).get("terminated") or {}
                if terminated.get("exitCode", 0) != 0:
                    return (terminated.get("message") or "").strip() or terminated.get(
                        "reason", "failed"
                    )
        return None

    def read_eviction(self, build_id: str) -> str | None:
        """The kubelet's message for an evicted or rejected pod, if it was one."""
        for pod in self._pods(build_id):
            status = pod.get("status", {})
            if status.get("reason") == "Evicted":
                return (status.get("message") or "").strip() or "Evicted"
        return None

    def read_oom_kill(self, build_id: str) -> bool:
        """Whether the build container was killed at its memory limit."""
        return any(
            status.get("name") == "build"
            and (status.get("state", {}).get("terminated") or {}).get("reason") == "OOMKilled"
            for pod in self._pods(build_id)
            for status in pod.get("status", {}).get("containerStatuses", [])
        )

    def build_pool_node(self, pool: str) -> str | None:
        """The pool's oldest Ready, schedulable node, which holds every pool volume."""
        nodes = [n for n in _list(["nodes", "-l", f"{NODE_POOL_LABEL}={pool}"]) if _node_ready(n)]
        nodes.sort(key=lambda n: (n["metadata"].get("creationTimestamp", ""), n["metadata"]["name"]))
        return nodes[0]["metadata"]["name"] if nodes else None

    def ensure_pvc(self, manifest: dict[str, Any]) -> None:
        name = manifest["metadata"]["name"]
        existing = _get_json(["pvc", name, "-n", self._namespace])
        if existing is not None:
            if existing["metadata"].get("deletionTimestamp"):
                raise PvcTerminating(f"build cache volume {name} is being deleted")
            return
        self.create(manifest, what="build cache volume")

    def ensure_job(self, manifest: dict[str, Any]) -> None:
        if self.get_job(manifest["metadata"]["name"]) is None:
            self.create_job(manifest)

    def list_cache_pvcs(self) -> list[ClusterObject]:
        return _objects(_list(["pvc", "-n", self._namespace, "-l", CACHE_SLOT_LABEL]))

    def list_seed_jobs(self) -> list[ClusterObject]:
        return _objects(
            _list(["jobs", "-n", self._namespace, "-l", f"{COMPONENT_LABEL}={SEED_COMPONENT}"])
        )

    def delete_pvc(self, name: str) -> None:
        subprocess.run(
            [
                "kubectl", "delete", "pvc", name,
                "-n", self._namespace,
                "--ignore-not-found=true",
                "--wait=false",
            ],
            capture_output=True,
            check=False,
        )

    def list_released_cache_pvs(
        self, storage_class: str, *, released_before: datetime
    ) -> list[str]:
        """Pool volumes whose claim is gone but whose directory was not removed.

        A volume released after `released_before` may still be in the
        provisioner's hands; one without a transition time is reported.
        """
        found = []
        for pv in _list(["pv"]):
            spec = pv.get("spec", {})
            status = pv.get("status", {})
            claim = spec.get("claimRef") or {}
            if (
                spec.get("storageClassName") == storage_class
                and claim.get("namespace") == self._namespace
                and str(claim.get("name", "")).startswith("buildkit-cache-")
                and status.get("phase") in ("Released", "Failed")
                and not _since(status.get("lastPhaseTransitionTime"), released_before)
            ):
                found.append(pv["metadata"]["name"])
        return found

    def create(self, manifest: dict[str, Any], *, what: str) -> None:
        with NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".json") as handle:
            json.dump(manifest, handle)
            handle.flush()
            run_command(
                ["kubectl", "create", "-n", self._namespace, "-f", handle.name],
                error_message=f"Failed to create {what}",
            )


def job_is_complete(job: dict[str, Any]) -> bool:
    return int(job.get("status", {}).get("succeeded") or 0) > 0


def job_is_failed(job: dict[str, Any]) -> bool:
    return int(job.get("status", {}).get("failed") or 0) > 0


def _termination_payload(message: str | None) -> dict[str, Any] | None:
    if not message:
        return None
    try:
        payload = json.loads(message)
    except (json.JSONDecodeError, TypeError):
        return None
    return payload if isinstance(payload, dict) else None


def termination_reported(message: str | None) -> bool:
    """Whether the build container exited by itself and reported an outcome."""
    return _termination_payload(message) is not None


def parse_image_from_termination_message(message: str | None) -> str | None:
    """The image reference a successful build reported, or None.

    The contract is a JSON object carrying an ``image`` key. A failure reports
    ``{"error": ...}`` with no ``image``, so requiring the key here is what
    makes a failure impossible to mistake for a success — and tenant build
    output cannot forge it, because this comes from the pod's termination
    message rather than from the log.
    """
    payload = _termination_payload(message)
    if payload is None:
        return None
    image = payload.get("image")
    return image if isinstance(image, str) and image else None


@dataclass(frozen=True)
class BuildUsage:
    """What a build container measured about its own run. Times are naive UTC."""

    cpu_seconds: float
    memory_byte_seconds: int
    memory_peak_bytes: int
    started_at: datetime
    finished_at: datetime


def _quantity(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(UTC).replace(tzinfo=None)


def parse_usage_from_termination_message(message: str | None) -> BuildUsage | None:
    """The usage a build reported beside its image or error, or None.

    Anything malformed yields None rather than a partial report: the build is
    then estimated at its requests, which is the documented fallback, where a
    half-read report would be a silent undercount.
    """
    payload = _termination_payload(message)
    usage = payload.get("usage") if payload else None
    if not isinstance(usage, dict):
        return None
    cpu = _quantity(usage.get("cpu_seconds"))
    memory = _quantity(usage.get("memory_byte_seconds"))
    peak = _quantity(usage.get("memory_peak_bytes"))
    started = _timestamp(usage.get("started_at"))
    finished = _timestamp(usage.get("finished_at"))
    if None in (cpu, memory, peak, started, finished) or finished < started:
        return None
    return BuildUsage(
        cpu_seconds=cpu,
        memory_byte_seconds=round(memory),
        memory_peak_bytes=round(peak),
        started_at=started,
        finished_at=finished,
    )
