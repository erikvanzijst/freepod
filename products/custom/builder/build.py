#!/usr/bin/env python3
"""Entrypoint for one build: fetch, extract, plan, build, push, report.

Everything this container touches is tenant-controlled except its own code, so
each stage is written to fail closed:

  * the artifact is fetched with a presigned URL that expires and grants read
    on exactly one object — there is no credential here to steal;
  * the archive is extracted through Python's `tarfile` "data" filter with
    explicit size and entry bounds, because a sandbox is a containment
    boundary, not a reason to honor a traversal entry;
  * the result is reported through the pod's termination message, so nothing in
    this container ever needs write access to anything.

Any failure exits non-zero with the reason on stdout. The worker treats a
non-zero exit, or a success reporting no usable image, as a failed build.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

# Pinned by digest and version-matched to the `railpack` binary in the
# Dockerfile (v0.43.0). The build plan is a contract between the two, so this
# is about that coupling rather than supply chain: a digest is
# content-addressed, and `ghcr.io/railwayapp/railpack-frontend:v0.43.0`
# resolves to exactly this.
FRONTEND_IMAGE = (
    "ghcr.io/railwayapp/railpack-frontend"
    "@sha256:355ef61fae6f2551103cd8b10c710cb07167dd353d561f15c69b8d7ac1c676cc"
)

# The name the frontend looks for inside `--local dockerfile=`.
PLAN_FILENAME = "railpack-plan.json"

DOCKERFILE_NAME = "Dockerfile"

# The Dockerfile frontend, pinned and mirrored the same way the Railpack one
# is, and passed to every Dockerfile build as BUILDKIT_SYNTAX. That build-arg
# overrides a `# syntax=` directive, which is the point: whatever interprets a
# Dockerfile is a client of the build daemon rather than a build step — it
# emits its own LLB, names its own cache imports, and sits on the daemon's
# image-resolution path — so the tenant must not get to choose it.
DOCKERFILE_FRONTEND_REPO = "docker/dockerfile"
DOCKERFILE_FRONTEND_DIGEST = (
    "sha256:4edf897a3ffa55b89f906fc8cc78afdb3f1834cc9c7083565e611a8a7d5fe99e"
)

# The port the platform assigns, mirroring `containerPort` in
# products/custom/chart/values.yaml. Only ever used to warn: the builder cannot
# see the chart, and a build that guessed wrong must not fail a good image.
PLATFORM_PORT = 8080

# Where the Railpack images live upstream, and therefore the registry the
# internal one is configured to stand in for. Not a general mirror: this is the
# only host whose pulls are worth redirecting, since it is the only one a build
# reaches before running any of the tenant's own code.
UPSTREAM_REGISTRY = "ghcr.io"

# Where an owner's images live. A prefix keeps tenant content apart from the
# mirrored upstream repositories at the registry root (authenticated-tenant-
# registry D12).
IMAGE_REPO_PREFIX = "u"

# Platform input for seeding a fresh state volume, embedded in this image.
SEED_SITE = Path("/usr/local/share/caelus/seed/site")
SEED_DOCKERFILE = Path("/usr/local/share/caelus/seed/dockerfile")

PRUNE_TIMEOUT_SECONDS = 60.0
PRUNE_STOP_GRACE_SECONDS = 15.0

DIGEST_PREFIX = "sha256:"
DIGEST_HEX_LEN = 64

# The container is its own cgroup root, so its accounting covers every process
# the build runs — BuildKit's included — and nothing a build step can write to.
# On the default runtime that is the kernel's cgroup v2. In a gVisor sandbox it
# is the sandbox's own emulated cgroup v1 tree, which counts the build's
# processes and not the sandbox itself.
CGROUP_ROOT = Path("/sys/fs/cgroup")

# How often working set is sampled. Builds last about a minute, so this is what
# makes the memory integral mean something.
MEMORY_SAMPLE_SECONDS = 2.0

# Kubernetes truncates a termination message at 4 KiB, which would cut the JSON
# short and lose the whole report. The error text is the only unbounded part.
MAX_ERROR_CHARS = 2048


class BuildFailure(Exception):
    """A build that failed for a reason worth showing the user."""


def log(message: str) -> None:
    """Emit a progress line.

    Plain text, no control sequences: this output is stored verbatim and
    replayed to users through the build log endpoint.
    """
    print(f"==> {message}", flush=True)


def _env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise BuildFailure(f"required environment variable {name} is not set")
    return value


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise BuildFailure(f"{name} must be an integer, got {raw!r}") from exc


class _BoundedReader:
    """A read-only view of `stream` that refuses to yield more than `limit`.

    This bounds the *compressed* input as it arrives, which is what lets the
    archive be extracted straight off the socket rather than staged on disk
    first. Exceptions raised here propagate out through `tarfile` untouched,
    so the failure keeps its own message rather than being reported as a
    corrupt archive.
    """

    def __init__(self, stream, limit: int) -> None:
        self._stream = stream
        self._limit = limit
        self.bytes_read = 0

    def read(self, size: int = -1) -> bytes:
        try:
            chunk = self._stream.read(size)
        except (urllib.error.URLError, OSError) as exc:
            # The transfer died part-way. Distinguished from a malformed
            # archive so the user is told the download failed, not that their
            # tarball is broken.
            raise BuildFailure(f"could not retrieve the project archive: {exc}") from exc
        self.bytes_read += len(chunk)
        if self.bytes_read > self._limit:
            raise BuildFailure(f"project archive exceeds the {self._limit} byte limit")
        return chunk


@contextlib.contextmanager
def open_artifact(url: str, *, max_bytes: int):
    """Open the project archive for streaming, bounded at `max_bytes`.

    Nothing is staged on disk: the archive is extracted as it arrives, so the
    pod's ephemeral storage only ever holds the *extracted* tree rather than
    the tree plus a copy of the tarball it came from.

    `urlopen` raises before any body is read, so an expired credential or a
    reaped artifact is reported here with its status rather than surfacing
    later as an extraction error.
    """
    log(f"Streaming project archive (limit {max_bytes} bytes)")
    try:
        response = urllib.request.urlopen(url, timeout=120)  # noqa: S310 — presigned https
    except urllib.error.HTTPError as exc:
        # Most likely an expired credential or an artifact reaped by the
        # bucket's lifecycle rule; say which so the user can act on it.
        raise BuildFailure(
            f"could not retrieve the project archive: HTTP {exc.code} {exc.reason}"
        ) from exc
    except urllib.error.URLError as exc:
        raise BuildFailure(f"could not retrieve the project archive: {exc.reason}") from exc

    with response:
        yield _BoundedReader(response, max_bytes)


def extract_stream(fileobj, dest: Path, *, max_bytes: int, max_entries: int) -> None:
    """Unpack a tar stream into `dest`, rejecting anything that escapes it.

    `filter="data"` is Python's own answer to untrusted tarballs: it refuses
    absolute paths, `..` traversal, links pointing outside the destination,
    and device/special files. The size and entry bounds are applied *before*
    each member is written, so a decompression bomb is stopped rather than
    merely noticed — the member that would breach a limit is never extracted
    at all.

    Opened in `r|*` stream mode, which reads strictly forward and never seeks,
    so it works directly on a socket. That also means members must be handled
    in the order they arrive — which this loop does anyway.
    """
    log(f"Extracting archive (limit {max_bytes} bytes, {max_entries} entries)")
    dest.mkdir(parents=True, exist_ok=True)
    entries = 0
    total = 0
    try:
        with tarfile.open(fileobj=fileobj, mode="r|*") as tar:
            for member in tar:
                entries += 1
                if entries > max_entries:
                    raise BuildFailure(
                        f"project archive has more than {max_entries} entries"
                    )
                # The data filter *rewrites* an absolute path to a relative one
                # rather than refusing it, so this adds nothing to containment
                # — it is purely about telling the truth. Silently relocating
                # `/app/main.py` to `app/main.py` would surface much later as
                # an unexplained "no project detected", which is a worse
                # experience than saying the archive is malformed.
                if member.name.startswith("/"):
                    raise BuildFailure(
                        f"project archive contains an absolute path: {member.name}"
                    )
                if member.isreg():
                    total += member.size
                    if total > max_bytes:
                        raise BuildFailure(
                            f"project archive expands beyond the {max_bytes} byte limit"
                        )
                tar.extract(member, path=dest, filter="data")
    except tarfile.TarError as exc:
        # Covers both a corrupt archive and a member the data filter refused,
        # e.g. one resolving outside the extraction directory. A failure of the
        # transfer itself raises BuildFailure from the reader and passes
        # through here untouched, keeping the two causes distinguishable.
        if getattr(fileobj, "bytes_read", -1) == 0:
            raise BuildFailure("the project archive is empty") from exc
        raise BuildFailure(f"could not extract the project archive: {exc}") from exc

    log(f"Extracted {entries} entries, {total} bytes")


def _run(command: list[str], *, stage: str, env: dict[str, str] | None = None) -> None:
    """Run a subprocess, streaming its output into ours, and fail on non-zero.

    Output is inherited rather than captured so progress appears in the build
    log as it happens, which is the whole point of a log a user can poll.
    """
    log(f"{stage}: {' '.join(command)}")
    result = subprocess.run(command, check=False, env=env)
    if result.returncode != 0:
        raise BuildFailure(f"{stage} failed with exit status {result.returncode}")


def select_builder(source: Path) -> str:
    return "dockerfile" if (source / DOCKERFILE_NAME).is_file() else "railpack"


def prepare_plan(source: Path, plan_dir: Path) -> None:
    """Detect the project's stack and emit a build plan.

    `--error-missing-start` turns "we could not work out how to run this" into
    a clear failure here, rather than an image that builds and then cannot be
    started by the chart.
    """
    plan_dir.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "railpack",
            "prepare",
            str(source),
            "--plan-out",
            str(plan_dir / PLAN_FILENAME),
            "--error-missing-start",
        ],
        stage="Detecting project stack",
    )
    if not (plan_dir / PLAN_FILENAME).is_file():
        raise BuildFailure("stack detection produced no build plan")


class GcPolicy(NamedTuple):
    """Byte sizes bounding BuildKit's state on a persistent volume."""

    reserved: int
    max_used: int
    min_free: int


def gc_policy_from_env() -> GcPolicy | None:
    """The GC policy the worker asked for, or None for a state that dies with the pod."""
    if os.environ.get("CAELUS_BUILDKIT_GC") != "1":
        return None
    return GcPolicy(
        reserved=_env_int("CAELUS_BUILDKIT_RESERVED", 2 * 10**9),
        max_used=_env_int("CAELUS_BUILDKIT_MAX_USED", 6 * 10**9),
        min_free=_env_int("CAELUS_BUILDKIT_MIN_FREE", 10 * 10**9),
    )


def buildkitd_config(registry: str, gc: GcPolicy | None = None) -> str:
    """The ephemeral daemon's configuration, as TOML.

    A mirror that does not have an image is not an error: BuildKit puts the
    upstream host last in the same list and falls through to it. So a railpack
    bump whose new base images have not been mirrored yet still builds, just at
    the old speed — which is why this may be configured before, or without, any
    mirroring having happened.
    """
    config = f'[registry."{UPSTREAM_REGISTRY}"]\n  mirrors = ["{registry}"]\n'
    if gc is not None:
        config += (
            "\n[worker.oci]\n"
            "  gc = true\n"
            f'  reservedSpace = "{gc.reserved}"\n'
            f'  maxUsedSpace = "{gc.max_used}"\n'
            f'  minFreeSpace = "{gc.min_free}"\n'
        )
    return config


def write_buildkitd_config(path: Path, registry: str, gc: GcPolicy | None = None) -> list[str]:
    """Write the daemon config and return the buildkitd flags that select it.

    Generated rather than baked into the image so `CAELUS_REGISTRY` stays the
    single place the registry is named; a checked-in TOML would be a second
    copy of that host, silently ignored whenever the two disagreed.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(buildkitd_config(registry, gc))
    return ["--config", str(path)]


def _megabytes(size: int) -> str:
    return f"{size / 1e6:g}"


def prune_command(gc: GcPolicy) -> list[str]:
    return [
        "buildctl-daemonless.sh",
        "prune",
        "--keep-storage",
        _megabytes(gc.max_used),
        "--keep-storage-min",
        _megabytes(gc.reserved),
        "--free-storage",
        _megabytes(gc.min_free),
    ]


def prune_state(gc: GcPolicy, buildkitd_flags: list[str], *, timeout: float = PRUNE_TIMEOUT_SECONDS) -> None:
    """Shrink the persistent state to the GC policy, never failing the build.

    The daemon only lives for one command, so its own periodic GC cannot be
    relied on. A prune that overruns is stopped with SIGTERM first, so the
    daemon closes its database before the container exits.
    """
    log("Pruning build cache")
    try:
        process = subprocess.Popen(
            prune_command(gc), env=buildkitd_env(buildkitd_flags), start_new_session=True
        )
    except OSError as exc:
        print(f"warning: could not prune the build cache: {exc}", flush=True)
        return
    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"warning: pruning the build cache took over {timeout:g}s; stopped", flush=True)
        _stop_group(process)
        return
    if returncode != 0:
        print(f"warning: pruning the build cache exited with status {returncode}", flush=True)


def _stop_group(process: subprocess.Popen) -> None:
    for sig, grace in ((signal.SIGTERM, PRUNE_STOP_GRACE_SECONDS), (signal.SIGKILL, None)):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, sig)
        try:
            process.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue


def image_repository(user_id: str) -> str:
    return f"{IMAGE_REPO_PREFIX}/{user_id}"


def write_docker_config(directory: Path, registry: str, token: str) -> Path:
    """Hand the build its registry capability, where BuildKit's client reads it.

    `registrytoken` is used verbatim as a bearer token, so nothing ever
    exchanges it for anything else: the capability is all the pod holds, and
    it names only this build's repositories. Outside the build context, so no
    build step is handed it as a file.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "config.json"
    path.touch(mode=0o600)
    path.write_text(json.dumps({"auths": {registry: {"registrytoken": token}}}))
    return directory


def buildkitd_env(extra_flags: list[str]) -> dict[str, str]:
    """This process's environment with `extra_flags` added to BUILDKITD_FLAGS.

    `buildctl-daemonless.sh` word-splits BUILDKITD_FLAGS into the daemon it
    spawns, so this is the only channel for a flag. Appended rather than
    assigned: the image already sets `--oci-worker-no-process-sandbox` there,
    without which rootless buildkitd does not start at all.
    """
    env = dict(os.environ)
    existing = env.get("BUILDKITD_FLAGS", "").split()
    env["BUILDKITD_FLAGS"] = " ".join(existing + extra_flags)
    return env


def _publish_args(*, image_ref: str, metadata_file: Path) -> list[str]:
    """The arguments that are the same whichever frontend produced the LLB."""
    return [
        "--output",
        f"type=image,name={image_ref},push=true",
        "--metadata-file",
        str(metadata_file),
        # Plain, not auto: auto would emit a redrawing TTY display, and
        # this output is stored and replayed rather than watched live.
        "--progress=plain",
    ]


def build_and_push(
    *,
    source: Path,
    plan_dir: Path,
    metadata_file: Path,
    image_ref: str,
    cache_key: str,
    buildkitd_flags: list[str],
) -> None:
    """Run the gateway build and push the result to the registry.

    `railpack build` cannot push — it can only export a filesystem to a local
    directory — so the two-phase `prepare` + gateway form is the only route to
    a registry, and is what upstream documents for platforms.

    `buildctl-daemonless.sh` spawns an ephemeral rootless buildkitd for this one
    invocation and tears it down after. Its state is either an emptyDir that
    dies with the pod or a pool volume that only ever holds this owner's state.
    """
    _run(
        [
            *railpack_build_args(source=source, plan_dir=plan_dir, cache_key=cache_key),
            *_publish_args(image_ref=image_ref, metadata_file=metadata_file),
        ],
        stage="Building and pushing image",
        env=buildkitd_env(buildkitd_flags),
    )


def railpack_build_args(*, source: Path, plan_dir: Path, cache_key: str | None) -> list[str]:
    args = [
        "buildctl-daemonless.sh",
        "build",
        "--frontend=gateway.v0",
        "--opt",
        f"source={FRONTEND_IMAGE}",
        "--opt",
        f"filename={PLAN_FILENAME}",
    ]
    if cache_key is not None:
        # Namespaces the frontend's mount cache ids per owner, the same
        # boundary the per-owner state volume draws.
        args += ["--opt", f"build-arg:cache-key={cache_key}"]
    return args + ["--local", f"context={source}", "--local", f"dockerfile={plan_dir}"]


def dockerfile_frontend_ref(registry: str) -> str:
    """The pinned Dockerfile frontend, addressed through the internal registry."""
    return f"{registry}/{DOCKERFILE_FRONTEND_REPO}@{DOCKERFILE_FRONTEND_DIGEST}"


def build_and_push_dockerfile(
    *,
    source: Path,
    metadata_file: Path,
    image_ref: str,
    registry: str,
    buildkitd_flags: list[str],
) -> None:
    """Build the project's own Dockerfile and push the result."""
    _run(
        [
            *dockerfile_build_args(source=source, registry=registry),
            *_publish_args(image_ref=image_ref, metadata_file=metadata_file),
        ],
        stage="Building and pushing image from Dockerfile",
        env=buildkitd_env(buildkitd_flags),
    )


def dockerfile_build_args(*, source: Path, registry: str) -> list[str]:
    return [
        "buildctl-daemonless.sh",
        "build",
        "--frontend=dockerfile.v0",
        "--opt",
        f"filename={DOCKERFILE_NAME}",
        # Overrides any `# syntax=` directive in the file. See
        # DOCKERFILE_FRONTEND_REPO for why that override exists.
        "--opt",
        f"build-arg:BUILDKIT_SYNTAX={dockerfile_frontend_ref(registry)}",
        "--local",
        f"context={source}",
        "--local",
        f"dockerfile={source}",
    ]


def seed(*, workdir: Path, registry: str, buildkitd_flags: list[str]) -> None:
    """Fill a fresh state volume with what every build resolves before its own steps.

    Only platform input: the site and Dockerfile embedded in this image. Nothing
    is pushed. The Railpack result is exported to a discarded tar, since a solve
    with no export never unpacks the runtime image it merges onto.
    """
    plan_dir = workdir / "plan"
    log("Seeding the build cache with the Railpack images")
    prepare_plan(SEED_SITE, plan_dir)
    _run(
        [
            *railpack_build_args(source=SEED_SITE, plan_dir=plan_dir, cache_key=None),
            "--output",
            "type=tar,dest=/dev/null",
            "--progress=plain",
        ],
        stage="Building the seed site",
        env=buildkitd_env(buildkitd_flags),
    )
    log("Seeding the build cache with the Dockerfile frontend")
    _run(
        [*dockerfile_build_args(source=SEED_DOCKERFILE, registry=registry), "--progress=plain"],
        stage="Building the seed Dockerfile",
        env=buildkitd_env(buildkitd_flags),
    )


def read_image_config(registry: str, repository: str, digest: str, token: str) -> dict | None:
    """Fetch a pushed image's config document from the registry.

    Read back rather than inferred from the Dockerfile: `EXPOSE` is often
    inherited from a base image. Over a verified connection, with the build's
    capability as the bearer token.
    """
    accept = ", ".join(
        [
            "application/vnd.oci.image.manifest.v1+json",
            "application/vnd.docker.distribution.manifest.v2+json",
            "application/vnd.oci.image.index.v1+json",
            "application/vnd.docker.distribution.manifest.list.v2+json",
        ]
    )

    def fetch(path: str, headers: dict[str, str] | None = None) -> dict | None:
        request = urllib.request.Request(
            f"https://{registry}/v2/{repository}/{path}",
            headers={"Authorization": f"Bearer {token}", **(headers or {})},
        )
        with contextlib.closing(urllib.request.urlopen(request, timeout=30)) as response:
            return json.loads(response.read())

    try:
        manifest = fetch(f"manifests/{digest}", {"Accept": accept})
        # An index names per-platform manifests rather than a config; the
        # platform runs amd64, and a single-manifest push has no index at all.
        if manifest and "manifests" in manifest:
            entries = [
                entry
                for entry in manifest["manifests"]
                if entry.get("platform", {}).get("architecture") == "amd64"
            ]
            if not entries:
                return None
            manifest = fetch(f"manifests/{entries[0]['digest']}", {"Accept": accept})
        if not manifest or "config" not in manifest:
            return None
        blob = fetch(f"blobs/{manifest['config']['digest']}")
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        log(f"Could not inspect the published image: {exc}")
        return None
    return (blob or {}).get("config") or {}


def warn_about_runtime_contract(config: dict | None) -> None:
    """Warn about the two image shapes that deploy green and serve nothing."""
    if config is None:
        return

    # Only a *contradiction* is worth a line. Declaring nothing is the norm —
    # every Railpack-built image does, since nothing in its plan emits EXPOSE —
    # so warning about it would fire on almost every build and teach people to
    # skip the warning that means something.
    ports = list((config.get("ExposedPorts") or {}).keys())
    if ports and not any(port.split("/")[0] == str(PLATFORM_PORT) for port in ports):
        log(
            f"WARNING: this image declares {', '.join(sorted(ports))} but the platform "
            f"runs it with PORT={PLATFORM_PORT}. It may not serve traffic unless it "
            f"binds 0.0.0.0:$PORT."
        )

    if not config.get("Entrypoint") and not config.get("Cmd"):
        log(
            "WARNING: this image declares neither an entrypoint nor a command, so it "
            "has nothing to run and will exit immediately."
        )


def read_digest(metadata_file: Path) -> str:
    """Pull the pushed manifest's digest out of buildctl's metadata file.

    This is the authoritative digest — deriving it any other way (parsing log
    output, re-resolving the tag) would either be forgeable by build output or
    racy against another push to the same tag.
    """
    try:
        metadata = json.loads(metadata_file.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise BuildFailure(f"could not read build metadata: {exc}") from exc

    digest = metadata.get("containerimage.digest")
    if not isinstance(digest, str) or not digest.startswith(DIGEST_PREFIX):
        raise BuildFailure("build reported no image digest")

    hexpart = digest[len(DIGEST_PREFIX) :]
    if len(hexpart) != DIGEST_HEX_LEN or not all(c in "0123456789abcdef" for c in hexpart):
        raise BuildFailure(f"build reported a malformed image digest: {digest}")
    return digest


def _stat_value(path: Path, key: str) -> int:
    """One `key value` line from a cgroup flat-keyed file such as `cpu.stat`."""
    for line in path.read_text().splitlines():
        name, _, value = line.partition(" ")
        if name == key:
            return int(value)
    raise ValueError(f"{path.name} has no {key}")


def read_cpu_seconds(cgroup: Path) -> float:
    if (cgroup / "cpu.stat").exists():
        return _stat_value(cgroup / "cpu.stat", "usage_usec") / 1_000_000
    return int((cgroup / "cpuacct" / "cpuacct.usage").read_text()) / 1_000_000_000


def read_working_set(cgroup: Path) -> int:
    """Memory in use minus reclaimable file cache, as the kubelet defines it.

    The emulated v1 tree has no ``memory.stat``; its usage already leaves out the
    page cache, which lives outside the sandbox.
    """
    if not (cgroup / "memory.current").exists():
        return int((cgroup / "memory" / "memory.usage_in_bytes").read_text())
    current = int((cgroup / "memory.current").read_text())
    inactive_file = _stat_value(cgroup / "memory.stat", "inactive_file")
    return max(current - inactive_file, 0)


def read_memory_peak(cgroup: Path) -> int | None:
    """The kernel's high-water mark, or None where the cgroup keeps none (v1)."""
    if not (cgroup / "memory.peak").exists() and (cgroup / "memory").is_dir():
        return None
    return int((cgroup / "memory.peak").read_text())


def _utc_timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class UsageMeter:
    """Measures this container's run: CPU and peak memory from the cgroup at the
    end, and working set integrated into byte-seconds by a background thread.
    Where the cgroup keeps no peak, the peak is the largest working set sampled.

    Any failed read yields no report at all rather than a partial one: the
    worker estimates a build that reported nothing, and a silently low integral
    would be worse than that.
    """

    def __init__(
        self,
        cgroup: Path,
        *,
        interval: float = MEMORY_SAMPLE_SECONDS,
        clock=time.monotonic,
        wall=lambda: datetime.now(UTC),
    ) -> None:
        self._cgroup = cgroup
        self._interval = interval
        self._clock = clock
        self._wall = wall
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None
        self._last: tuple[float, int] | None = None
        self._byte_seconds = 0.0
        self._max_working_set = 0
        self._failed = False
        self._started_at: datetime | None = None

    def start(self) -> None:
        self._started_at = self._wall()
        self.sample()
        self._thread = threading.Thread(target=self._run, name="usage-meter", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stopped.wait(self._interval):
            self.sample()

    def sample(self) -> None:
        """Read working set now and add the trapezoid since the last reading."""
        with self._lock:
            now = self._clock()
            try:
                working_set = read_working_set(self._cgroup)
            except (OSError, ValueError):
                self._failed = True
                return
            if self._last is not None:
                then, previous = self._last
                self._byte_seconds += (previous + working_set) / 2 * (now - then)
            self._last = (now, working_set)
            self._max_working_set = max(self._max_working_set, working_set)

    def finish(self) -> dict | None:
        """Stop sampling and return the report, or None if anything was unreadable."""
        self._stopped.set()
        if self._thread is not None:
            self._thread.join()
        self.sample()
        finished_at = self._wall()
        if self._failed or self._started_at is None:
            return None
        try:
            cpu_seconds = read_cpu_seconds(self._cgroup)
            memory_peak = read_memory_peak(self._cgroup)
        except (OSError, ValueError):
            return None
        if memory_peak is None:
            memory_peak = self._max_working_set
        return {
            "cpu_seconds": round(cpu_seconds, 3),
            "memory_byte_seconds": round(self._byte_seconds),
            "memory_peak_bytes": memory_peak,
            "started_at": _utc_timestamp(self._started_at),
            "finished_at": _utc_timestamp(finished_at),
        }


def write_termination_message(path: Path, payload: dict) -> None:
    """Report the outcome through the pod's termination message.

    Purpose-built for this: a small structured result from a terminating
    container, surfaced through pod status, requiring no credential. Kubernetes
    caps it at 4 KiB, which is ample for one image reference and a usage
    report.

    Failing to write it must not mask the build's own outcome, so a write error
    is reported and swallowed.
    """
    try:
        path.write_text(json.dumps(payload))
    except OSError as exc:
        print(f"warning: could not write termination message to {path}: {exc}", flush=True)


def report(path: Path, payload: dict, meter: UsageMeter) -> None:
    """Write the outcome with this run's usage, on every exit path."""
    if "error" in payload:
        payload = {**payload, "error": payload["error"][:MAX_ERROR_CHARS]}
    usage = meter.finish()
    if usage is not None:
        payload = {**payload, "usage": usage}
    write_termination_message(path, payload)


def main() -> int:
    termination_log = Path(os.environ.get("CAELUS_TERMINATION_LOG", "/dev/termination-log"))
    if os.environ.get("CAELUS_SEED") == "1":
        return seed_main(termination_log)
    meter = UsageMeter(CGROUP_ROOT)
    meter.start()
    gc: GcPolicy | None = None
    buildkitd_flags: list[str] = []
    try:
        artifact_url = _env("CAELUS_ARTIFACT_URL")
        user_id = _env("CAELUS_USER_ID")
        build_id = _env("CAELUS_BUILD_ID")
        registry = _env("CAELUS_REGISTRY")
        token = _env("CAELUS_REGISTRY_TOKEN")
        workdir = Path(os.environ.get("CAELUS_WORKDIR", "/home/user/work"))

        max_artifact_bytes = _env_int("CAELUS_ARTIFACT_MAX_BYTES", 100 * 1024 * 1024)
        max_extracted_bytes = _env_int("CAELUS_EXTRACTED_MAX_BYTES", 800 * 1024 * 1024)
        max_entries = _env_int("CAELUS_ARCHIVE_MAX_ENTRIES", 100_000)

        source = workdir / "src"
        plan_dir = workdir / "plan"
        metadata_file = workdir / "metadata.json"

        # A fresh tree per run, so a retried Job cannot inherit a partial one.
        shutil.rmtree(source, ignore_errors=True)

        # The tag is registry-side bookkeeping and is never exposed through the
        # API. It exists so the manifest is not left untagged: an untagged
        # manifest is removable by a registry garbage collection pass run with
        # --delete-untagged, which would silently break every deployment
        # referencing it by digest.
        image_ref = f"{registry}/{image_repository(user_id)}:{build_id}"

        gc = gc_policy_from_env()
        buildkitd_flags = write_buildkitd_config(workdir / "buildkitd.toml", registry, gc)
        os.environ["DOCKER_CONFIG"] = str(write_docker_config(workdir / "docker", registry, token))

        log(f"Build {build_id}")
        with open_artifact(artifact_url, max_bytes=max_artifact_bytes) as stream:
            extract_stream(
                stream, source, max_bytes=max_extracted_bytes, max_entries=max_entries
            )

        builder = select_builder(source)
        if builder == "dockerfile":
            log("Building from the project's own Dockerfile")
            build_and_push_dockerfile(
                source=source,
                metadata_file=metadata_file,
                image_ref=image_ref,
                registry=registry,
                buildkitd_flags=buildkitd_flags,
            )
        else:
            log("No Dockerfile in the project root; detecting the project's stack")
            prepare_plan(source, plan_dir)
            build_and_push(
                source=source,
                plan_dir=plan_dir,
                metadata_file=metadata_file,
                image_ref=image_ref,
                cache_key=user_id,
                buildkitd_flags=buildkitd_flags,
            )
        digest = read_digest(metadata_file)

        warn_about_runtime_contract(
            read_image_config(registry, image_repository(user_id), digest, token)
        )

        # The registry host is deliberately stripped: this exact string is what
        # the client submits as the product's `image` user value, and the chart
        # re-attaches the host. Withholding it is what stops a tenant pointing
        # a deployment at an arbitrary registry.
        image = f"{user_id}@{digest}"
        log(f"Built {digest}")
        outcome: dict = {"image": image}
        status = 0

    except BuildFailure as exc:
        print(f"ERROR: {exc}", flush=True)
        # Deliberately carries no `image` key — the worker requires one to
        # treat a build as succeeded, so this can only ever read as a failure.
        outcome, status = {"error": str(exc)}, 1
    except Exception as exc:  # noqa: BLE001 — a crash here must still be a clean failure
        print(f"ERROR: unexpected build failure: {exc!r}", flush=True)
        outcome, status = {"error": f"unexpected failure: {exc!r}"}, 1

    if gc is not None:
        prune_state(gc, buildkitd_flags)
    report(termination_log, outcome, meter)
    return status


def seed_main(termination_log: Path) -> int:
    """Seed mode: reads no artifact, owner or tenant input of any kind."""
    try:
        registry = _env("CAELUS_REGISTRY")
        token = _env("CAELUS_REGISTRY_TOKEN")
        workdir = Path(os.environ.get("CAELUS_WORKDIR", "/home/user/work"))
        gc = gc_policy_from_env()
        buildkitd_flags = write_buildkitd_config(workdir / "buildkitd.toml", registry, gc)
        os.environ["DOCKER_CONFIG"] = str(write_docker_config(workdir / "docker", registry, token))
        seed(workdir=workdir, registry=registry, buildkitd_flags=buildkitd_flags)
        if gc is not None:
            prune_state(gc, buildkitd_flags)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: seeding failed: {exc}", flush=True)
        write_termination_message(termination_log, {"error": str(exc)[:MAX_ERROR_CHARS]})
        return 1
    log("Seeded")
    write_termination_message(termination_log, {"seeded": True})
    return 0


if __name__ == "__main__":
    sys.exit(main())
