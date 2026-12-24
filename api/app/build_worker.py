"""The build worker: one repeating, non-blocking pass.

Each pass does four things, plus a periodic fifth, and blocks on none of them:

1. **advance** every `running` build — mirror its Job's output into the log,
   adopt its outcome if it finished, and enforce the deadline backstop;
2. **claim** queued builds while below the in-flight limit, creating a Job for
   each;
3. **recover**, which is not a separate step — it *is* step 1. Visiting every
   running build on every pass is what makes a worker restart survivable: a
   build whose worker died is picked up by whichever worker runs next, and its
   log self-heals because the log is a mirror rather than an append;
4. **record** the usage of finished builds whose windows have settled into the
   usage ledger (`app/services/usage/builds.py`);
5. **sweep** the build cache volume pool about once a minute
   (`app/services/build_cache.py`): reclaim, retire and reseed slots, delete
   every pool volume and seed Job the slot rows no longer name, and seed spares
   while no build is waiting.

Advancing before claiming is deliberate: a build that finished this pass frees
its in-flight slot immediately rather than a whole interval later.

Nothing here follows a log stream or waits for a build. Blocking for the
duration of a build would make recovery a second writer racing this one over
whether a build succeeded — at an in-flight limit of 1, a single long build
would suspend recovery entirely, exactly when it is most needed.
"""

from __future__ import annotations

import logging
import os
import re
import signal
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlmodel import Session, select

from app.config import CaelusSettings, get_settings
from app.db import session_scope
from app.models import BuildORM
from app.services import artifacts as artifact_service
from app.services import build_cache
from app.services import builds as build_service
from app.services.build_constants import (
    BUILD_STATUS_FAILED,
    BUILD_STATUS_QUEUED,
    BUILD_STATUS_RUNNING,
    BUILD_STATUS_SUCCEEDED,
)
from app.services.usage import builds as build_usage
from app.services.build_jobs import (
    BUILDKIT_VOLUME,
    MEMORY_LIMIT,
    WORK_VOLUME,
    BuildJobClient,
    BuildUsage,
    KubectlBuildJobClient,
    PvcTerminating,
    build_job_manifest,
    job_is_complete,
    job_is_failed,
    job_name,
    cache_pvc_manifest,
    parse_image_from_termination_message,
    parse_usage_from_termination_message,
    termination_reported,
)

logger = logging.getLogger(__name__)

# Appended when a build's output is discarded at the cap. ASCII, and counted
# against the cap itself, so the stored log never exceeds the configured size.
TRUNCATION_MARKER = b"\n[log truncated: build produced more than %d bytes]\n"


@dataclass
class PassResult:
    """What one pass did — returned for logging and for tests to assert on."""

    claimed: list[UUID]
    succeeded: list[UUID]
    failed: list[UUID]
    advanced: int
    usage_recorded: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.claimed or self.succeeded or self.failed or self.usage_recorded)


# ---------------------------------------------------------------------------
# Log mirroring
# ---------------------------------------------------------------------------


def truncate_log(data: bytes, *, cap: int) -> bytes:
    """`data` bounded to `cap` bytes, ending with a marker when truncated.

    The marker is included *within* the cap rather than appended past it, so
    the column bound is the real one.
    """
    if len(data) <= cap:
        return data
    marker = TRUNCATION_MARKER % cap
    keep = max(cap - len(marker), 0)
    return data[:keep] + marker[: cap - keep]


# The gate's own message names cluster internals; the tenant gets this.
GATE_FAILURE_LOG_LINE = (
    b"freepod: the build could not start because its network isolation was not"
    b" ready in time. This is a platform problem, not your code; start the build again.\n"
)

OOM_LOG_LINE = (
    "freepod: the build was stopped because it ran out of memory: a build may use at most"
    f" {MEMORY_LIMIT}. Make it use less, for example by running fewer jobs in parallel or"
    " lowering a compiler's heap size, and start the build again.\n"
).encode()

# The kubelet's eviction messages (pkg/kubelet/eviction) name the node's
# thresholds and other tenants' containers, so only the limit is passed on.
_EMPTYDIR_EVICTION = re.compile(r'Usage of EmptyDir volume "([^"]+)" exceeds the limit "([^"]+)"')
_STORAGE_EVICTION = re.compile(
    r'(?:exceeded its local ephemeral storage limit "|exceeds the total limit of containers )'
    r'([^". ]+)'
)
_NODE_EVICTION = re.compile(r"The node (?:was low on resource|had condition)")


def eviction_log_line(message: str) -> bytes:
    """The line a tenant reads for a build the kubelet evicted."""
    if match := _EMPTYDIR_EVICTION.search(message):
        volume, limit = match.groups()
        if volume == BUILDKIT_VOLUME:
            what = f"wrote more than {limit} of image layers and build cache"
            remedy = "Install fewer or smaller dependencies"
        elif volume == WORK_VOLUME:
            what = f"grew its working copy of the project past {limit}"
            remedy = "Make the project and what its build generates smaller"
        else:
            what = f"used more than {limit} of build storage"
            remedy = "Make the build smaller"
        return (
            f"freepod: the build was stopped because it {what}, the most a build may use."
            f" {remedy} and start the build again.\n"
        ).encode()
    if match := _STORAGE_EVICTION.search(message):
        return (
            f"freepod: the build was stopped because it used more than {match.group(1)} of"
            " disk space, the most a build may use. Make the build smaller and start it again.\n"
        ).encode()
    if _NODE_EVICTION.search(message):
        return (
            b"freepod: the build was stopped because the machine running it ran short of"
            b" resources. This is a platform problem, not your code; start the build again.\n"
        )
    return (
        b"freepod: the build was stopped by the platform before it finished."
        b" Start the build again.\n"
    )


def merge_log(stored: bytes, fresh: bytes | None, *, cap: int) -> bytes:
    """The log to store, given what is already stored and what was just read.

    The log is a *mirror* of the Job's current output, re-read in full each
    pass, which needs no offset bookkeeping and lets a restarted worker resume
    with no notion of its own position. The one hazard of that design is that a
    container runtime may rotate older output away, so a later read can be
    shorter than an earlier one — and clients have already read the longer
    version at byte offsets that must stay meaningful. A read that returns less
    than what is stored is therefore discarded, never applied.
    """
    if not fresh:
        return stored
    candidate = truncate_log(fresh, cap=cap)
    if len(candidate) < len(stored):
        return stored
    return candidate


# ---------------------------------------------------------------------------
# Claiming
# ---------------------------------------------------------------------------


def _running_count(session: Session) -> int:
    return len(
        session.exec(select(BuildORM).where(BuildORM.status == BUILD_STATUS_RUNNING)).all()
    )


class PoolNode:
    """The build pool's node, looked up at most once per pass and only when needed."""

    def __init__(self, client: BuildJobClient, settings: CaelusSettings) -> None:
        self._client = client
        self._settings = settings
        self._looked_up = False
        self._node: str | None = None

    def __call__(self) -> str | None:
        if not self._looked_up and self._settings.build_node_pool:
            self._looked_up = True
            try:
                self._node = self._client.build_pool_node(self._settings.build_node_pool)
            except Exception:
                logger.exception("Could not look up the build pool's node; no cache volumes")
        return self._node


def _claim_next_build(
    session: Session,
    *,
    now: datetime,
    settings: CaelusSettings | None = None,
    pool_node: PoolNode | None = None,
) -> BuildORM | None:
    """Atomically move the oldest queued build to `running`, or return None.

    Mirrors ``JobService.claim_next_job``: ``FOR UPDATE SKIP LOCKED`` so
    concurrent workers step over each other's rows rather than blocking.

    The claim is a single statement because two workers each reading "oldest
    queued" and then writing would hand the same build to both. Its cache
    volume lease commits with it, so a crash leaves either neither or both.
    """
    build = session.exec(
        select(BuildORM)
        .where(BuildORM.status == BUILD_STATUS_QUEUED)
        .order_by(BuildORM.created_at, BuildORM.id)  # type: ignore[arg-type]
        .with_for_update(skip_locked=True)
        .limit(1)
    ).first()
    if build is None:
        return None
    # Held under FOR UPDATE until the commit, so this remains a single claim.
    build.status = BUILD_STATUS_RUNNING
    build.started_at = now
    session.add(build)
    if (
        settings is not None
        and pool_node is not None
        and settings.build_cache_volumes > 0
        and pool_node() is not None
    ):
        session.flush()
        build_cache.lease(
            session,
            build,
            settings=settings,
            now=now,
        )
    session.commit()
    session.refresh(build)
    return build


def _start_build(
    session: Session,
    build: BuildORM,
    *,
    client: BuildJobClient,
    settings: CaelusSettings,
    pool_node: PoolNode | None = None,
) -> None:
    """Create the Kubernetes Job for a freshly claimed build.

    ``job_id`` is recorded only *after* the Job exists. A crash in between
    therefore leaves a `running` build with a null ``job_id``, which is
    unambiguous — the Job may or may not exist, but nothing recorded says it
    does — and the next pass fails that build rather than guessing. Its cache
    volume stays marked dirty, so the slot's next build gets a new one.
    """
    # The owner is the deployment's: it scopes the artifact key, the image
    # repository and the push capability alike.
    owner_id = build_service.build_owner_id(session, build)
    artifact_url = artifact_service.artifact_download_url(
        owner_id, build.artifact_id, settings=settings
    )
    cache_pvc = None
    if build.cache_slot is not None and build.cache_generation is not None:
        node = pool_node() if pool_node is not None else None
        if node is None:
            raise RuntimeError("build has a cache volume but the build pool has no node")
        manifest = cache_pvc_manifest(
            slot=build.cache_slot, generation=build.cache_generation, node=node, settings=settings
        )
        try:
            client.ensure_pvc(manifest)
        except PvcTerminating:
            build_cache.replace_lost_volume(session, build)
            manifest = cache_pvc_manifest(
                slot=build.cache_slot, generation=build.cache_generation, node=node, settings=settings
            )
            client.ensure_pvc(manifest)
        cache_pvc = manifest["metadata"]["name"]
    manifest = build_job_manifest(
        build_id=build.id,
        user_id=owner_id,
        artifact_url=artifact_url,
        settings=settings,
        cache_pvc=cache_pvc,
    )
    client.create_job(manifest)

    build.job_id = job_name(build.id)
    session.add(build)
    session.commit()
    logger.info("Started build id=%s job=%s", build.id, build.job_id)


# ---------------------------------------------------------------------------
# Advancing a running build
# ---------------------------------------------------------------------------


def _finish(
    session: Session,
    build: BuildORM,
    *,
    status: str,
    image: str | None = None,
    now: datetime,
    reason: str,
    usage: BuildUsage | None = None,
    reported: bool = False,
) -> None:
    """Record a terminal outcome. `reported` means the container ended by
    itself with a termination message, the one ending that leaves its cache
    volume reusable."""
    build.transition_to(status, image=image, now=now)
    if reported:
        build_cache.mark_clean(session, build)
    # Stored with the outcome, because the report goes with the Job. Without
    # one the columns stay null and the build is estimated when recorded.
    if usage is not None:
        build.usage_cpu_seconds = usage.cpu_seconds
        build.usage_memory_byte_seconds = usage.memory_byte_seconds
        build.usage_memory_peak_bytes = usage.memory_peak_bytes
        build.usage_started_at = usage.started_at
        build.usage_finished_at = usage.finished_at
    session.add(build)
    session.commit()
    logger.info("Build id=%s -> %s (%s)", build.id, status, reason)


def _append_log_line(build: BuildORM, line: bytes) -> None:
    stored = bytes(build.log or b"")
    separator = b"\n" if stored and not stored.endswith(b"\n") else b""
    build.log = stored + separator + line


def _release_volume(client: BuildJobClient, build: BuildORM) -> None:
    """Delete a finished pool build's Job once its outcome is recorded: its
    pod would otherwise hold the volume against deletion until the Job's TTL."""
    if build.cache_slot is not None and build.job_id is not None:
        client.delete_job(build.job_id)


def _advance_build(
    session: Session,
    build: BuildORM,
    *,
    client: BuildJobClient,
    settings: CaelusSettings,
    now: datetime,
    result: PassResult,
) -> None:
    """Mirror one running build's output, then decide whether it is done."""
    # Log first, and unconditionally: whatever happens to the build below, the
    # output explaining it should already be stored.
    fresh = client.read_log(str(build.id))
    merged = merge_log(bytes(build.log or b""), fresh, cap=settings.build_log_max_bytes)
    if merged != bytes(build.log or b""):
        build.log = merged
        session.add(build)
        session.commit()

    if build.job_id is None:
        # The worker died between claiming and recording the Job. Delete any
        # Job that was in fact created — the name is deterministic — so a
        # build we are about to give up on cannot keep consuming the node.
        client.delete_job(job_name(build.id))
        _finish(
            session, build, status=BUILD_STATUS_FAILED, now=now,
            reason="no Kubernetes Job was recorded for this build",
        )
        result.failed.append(build.id)
        return

    job = client.get_job(build.job_id)
    if job is None:
        _finish(
            session, build, status=BUILD_STATUS_FAILED, now=now,
            reason="its Kubernetes Job no longer exists",
        )
        result.failed.append(build.id)
        return

    if job_is_complete(job):
        message = client.read_termination_message(str(build.id))
        image = parse_image_from_termination_message(message)
        usage = parse_usage_from_termination_message(message)
        reported = termination_reported(message)
        if image:
            _finish(
                session, build, status=BUILD_STATUS_SUCCEEDED, image=image, now=now,
                reason="Job succeeded and reported an image", usage=usage, reported=reported,
            )
            result.succeeded.append(build.id)
            _release_volume(client, build)
        else:
            # A success that reports no usable image reference is not a usable
            # build: there is nothing a deployment could run.
            _finish(
                session, build, status=BUILD_STATUS_FAILED, now=now,
                reason="Job succeeded but reported no usable image", usage=usage,
                reported=reported,
            )
            result.failed.append(build.id)
            _release_volume(client, build)
        return

    if job_is_failed(job):
        reason = "Job terminated unsuccessfully"
        message = client.read_termination_message(str(build.id))
        reported = termination_reported(message)
        gate_failure = client.read_gate_failure(str(build.id))
        if gate_failure is not None:
            _append_log_line(build, GATE_FAILURE_LOG_LINE)
            reason = f"egress gate failed: {gate_failure}"
            reported = False
        elif (eviction := client.read_eviction(str(build.id))) is not None:
            _append_log_line(build, eviction_log_line(eviction))
            reason = f"evicted: {eviction}"
            reported = False
        elif client.read_oom_kill(str(build.id)):
            _append_log_line(build, OOM_LOG_LINE)
            reason = "out of memory"
        _finish(
            session, build, status=BUILD_STATUS_FAILED, now=now,
            reason=reason,
            usage=parse_usage_from_termination_message(message),
            reported=reported,
        )
        result.failed.append(build.id)
        _release_volume(client, build)
        return

    # Still running. Kubernetes owns the deadline via activeDeadlineSeconds;
    # this is only the backstop for Kubernetes having failed to enforce it, so
    # it waits a grace period beyond the deadline before intervening.
    started = build.started_at
    if started is not None:
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        overdue_at = started + timedelta(
            seconds=settings.build_deadline_seconds + settings.build_deadline_grace_seconds
        )
        if now > overdue_at:
            logger.warning(
                "Build id=%s is past its deadline and its Job is still active; deleting",
                build.id,
            )
            client.delete_job(build.job_id)
            _finish(
                session, build, status=BUILD_STATUS_FAILED, now=now,
                reason="exceeded its deadline and had to be terminated",
            )
            result.failed.append(build.id)
            return

    result.advanced += 1


# ---------------------------------------------------------------------------
# One pass
# ---------------------------------------------------------------------------


def run_pass(
    session: Session,
    *,
    client: BuildJobClient,
    settings: CaelusSettings | None = None,
    now: datetime | None = None,
    sweep: bool = False,
) -> PassResult:
    """Advance every running build, claim queued ones up to the limit, and,
    when `sweep` is set, bring the cache volume pool in line."""
    settings = settings or get_settings()
    now = now or datetime.now(UTC)
    result = PassResult(claimed=[], succeeded=[], failed=[], advanced=0)
    pool_node = PoolNode(client, settings)

    running = session.exec(
        select(BuildORM).where(BuildORM.status == BUILD_STATUS_RUNNING).order_by(
            BuildORM.started_at  # type: ignore[arg-type]
        )
    ).all()
    for build in running:
        try:
            _advance_build(
                session, build, client=client, settings=settings, now=now, result=result
            )
        except Exception:
            # One build's cluster hiccup must not stop the pass: the others
            # still need advancing, and this one is retried next pass.
            session.rollback()
            logger.exception("Failed to advance build id=%s", build.id)

    while _running_count(session) < settings.build_max_in_flight:
        build = _claim_next_build(session, now=now, settings=settings, pool_node=pool_node)
        if build is None:
            break
        try:
            _start_build(session, build, client=client, settings=settings, pool_node=pool_node)
            result.claimed.append(build.id)
        except Exception:
            # The build stays `running` with a null job_id and is failed by the
            # next pass, which also deletes any Job that did get created.
            session.rollback()
            logger.exception("Failed to start build id=%s", build.id)
            break

    if sweep:
        try:
            build_cache.sweep(session, client, settings, now=now, pool_node=pool_node)
        except Exception:
            session.rollback()
            logger.exception("Build cache sweep failed")

    # Last, and isolated: the ledger must never hold up running builds.
    try:
        result.usage_recorded = build_usage.record_settled_builds(
            session, now=now, settings=settings
        ).builds_recorded
    except Exception:
        session.rollback()
        logger.exception("Failed to record build usage")

    return result


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------


def run_build_worker(
    *,
    settings: CaelusSettings | None = None,
    client: BuildJobClient | None = None,
    emit: Any = None,
) -> None:
    """Repeat ``run_pass`` until signalled.

    A single process with a single loop: concurrency is the in-flight limit,
    not a process count, because one non-blocking pass can advance any number
    of running builds.
    """
    settings = settings or get_settings()
    client = client or KubectlBuildJobClient(namespace=settings.builds_namespace)
    shutdown = False

    def _handle_signal(signum: int, frame: object) -> None:
        nonlocal shutdown
        shutdown = True
        logger.info("Caught signal %s, finishing pass then exiting (pid=%s)", signum, os.getpid())

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    logger.info(
        "Build worker started: namespace=%s in_flight=%s interval=%ss",
        settings.builds_namespace,
        settings.build_max_in_flight,
        settings.build_worker_interval_seconds,
    )

    next_sweep = 0.0
    while not shutdown:
        sweep = time.monotonic() >= next_sweep
        if sweep:
            next_sweep = time.monotonic() + settings.build_cache_sweep_interval_seconds
        try:
            with session_scope() as session:
                result = run_pass(session, client=client, settings=settings, sweep=sweep)
            if result.changed and emit is not None:
                emit(
                    {
                        "claimed": [str(b) for b in result.claimed],
                        "succeeded": [str(b) for b in result.succeeded],
                        "failed": [str(b) for b in result.failed],
                        "advanced": result.advanced,
                        "usage_recorded": result.usage_recorded,
                    }
                )
        except Exception:
            # A pass that blew up entirely — a database blip, say — must not
            # kill the worker: the next pass re-reads everything from scratch.
            logger.exception("Build worker pass failed; continuing")

        # Interruptible sleep, so shutdown does not wait out a whole interval.
        deadline = time.monotonic() + settings.build_worker_interval_seconds
        while not shutdown and time.monotonic() < deadline:
            time.sleep(min(0.25, max(deadline - time.monotonic(), 0)))

    logger.info("Build worker exiting cleanly (pid=%s)", os.getpid())
