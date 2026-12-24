"""Build worker tests, against a faked Kubernetes client.

The fake stands in for the cluster at the `BuildJobClient` seam, so every
decision the worker makes — claiming, log mirroring, outcome adoption,
recovery, the deadline backstop — is exercised without a cluster. The database
is real, because the claim is a database-level atomicity property and faking it
would test nothing.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlmodel import select

from app import build_worker, egress_gate
from app.build_worker import merge_log, run_pass, truncate_log
from app.config import CaelusSettings
from app.models import BuildORM, UsageSampleORM, UsageSubjectORM
from app.services import build_jobs
from app.services.usage.builds import is_measured
from app.services.build_constants import (
    BUILD_STATUS_FAILED,
    BUILD_STATUS_QUEUED,
    BUILD_STATUS_RUNNING,
    BUILD_STATUS_SUCCEEDED,
)
import jwt

from app.services import registry_tokens
from app.services.build_jobs import (
    BUILD_ID_LABEL,
    CAPABILITY_MARGIN_SECONDS,
    MIRRORED_REPOSITORIES,
    NODE_POOL_LABEL,
    build_job_manifest,
    job_name,
)
from app.services.registry_tokens import RegistryKeyException
from tests.conftest import db_session, make_accepted_user, make_bare_deployment  # noqa: F401
from tests.usage_fixtures import seeded_catalog  # noqa: F401

IMAGE = "7@sha256:" + "d" * 64


class FakeCluster:
    """A pretend Kubernetes, honest about the parts the worker depends on."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.logs: dict[str, bytes] = {}
        self.termination: dict[str, str] = {}
        self.gate_failures: dict[str, str] = {}
        self.evictions: dict[str, str] = {}
        self.oom_kills: set[str] = set()
        self.created: list[dict] = []
        self.deleted: list[str] = []
        self.create_error: Exception | None = None
        self.node: str | None = "build-node-1"
        self.node_lookups = 0
        self.pvcs: dict[str, dict] = {}
        self.pvc_error: Exception | None = None
        self.deleted_pvcs: list[str] = []
        self.released: list[str] = []
        self.events: list[tuple[str, str]] = []

    # -- BuildJobClient ---------------------------------------------------
    def create_job(self, manifest: dict) -> None:
        if self.create_error is not None:
            raise self.create_error
        name = manifest["metadata"]["name"]
        self.jobs[name] = {
            "metadata": {"name": name, "labels": dict(manifest["metadata"].get("labels", {}))},
            "status": {},
        }
        self.created.append(manifest)
        self.events.append(("job", name))

    def get_job(self, name: str) -> dict | None:
        return self.jobs.get(name)

    def delete_job(self, name: str) -> None:
        self.deleted.append(name)
        self.jobs.pop(name, None)

    def read_log(self, build_id: str) -> bytes | None:
        return self.logs.get(build_id)

    def read_termination_message(self, build_id: str) -> str | None:
        return self.termination.get(build_id)

    def read_gate_failure(self, build_id: str) -> str | None:
        return self.gate_failures.get(build_id)

    def read_eviction(self, build_id: str) -> str | None:
        return self.evictions.get(build_id)

    def read_oom_kill(self, build_id: str) -> bool:
        return build_id in self.oom_kills

    def build_pool_node(self, pool: str) -> str | None:
        self.node_lookups += 1
        return self.node

    def ensure_pvc(self, manifest: dict) -> None:
        if self.pvc_error is not None:
            raise self.pvc_error
        name = manifest["metadata"]["name"]
        existing = self.pvcs.get(name)
        if existing is not None:
            if existing["deleting"]:
                raise build_jobs.PvcTerminating(name)
            return
        self.pvcs[name] = {"manifest": manifest, "deleting": False}
        self.events.append(("pvc", name))

    def ensure_job(self, manifest: dict) -> None:
        if manifest["metadata"]["name"] not in self.jobs:
            self.create_job(manifest)

    def list_cache_pvcs(self) -> list:
        return [build_jobs.ClusterObject(n, p["deleting"]) for n, p in self.pvcs.items()]

    def list_seed_jobs(self) -> list:
        return [
            build_jobs.ClusterObject(n, False)
            for n, j in self.jobs.items()
            if j["metadata"].get("labels", {}).get(build_jobs.COMPONENT_LABEL) == "build-seed"
        ]

    def delete_pvc(self, name: str) -> None:
        self.deleted_pvcs.append(name)
        self.pvcs.pop(name, None)

    def list_released_cache_pvs(self, storage_class: str, *, released_before) -> list[str]:
        self.released_before = released_before
        return list(self.released)

    # -- test helpers -----------------------------------------------------
    def complete(
        self, build_id: UUID, *, image: str | None = IMAGE, usage: dict | None = None
    ) -> None:
        self.jobs[job_name(build_id)]["status"] = {"succeeded": 1}
        if image is not None:
            self.termination[str(build_id)] = json.dumps(
                {"image": image, **({"usage": usage} if usage else {})}
            )

    def fail(
        self, build_id: UUID, *, error: str | None = "boom", usage: dict | None = None
    ) -> None:
        """`error=None` is a container killed before it could report anything."""
        self.jobs[job_name(build_id)]["status"] = {"failed": 1}
        if error is not None:
            self.termination[str(build_id)] = json.dumps(
                {"error": error, **({"usage": usage} if usage else {})}
            )

    def fail_gate(self, build_id: UUID, *, message: str = "egress-gate: still reachable") -> None:
        """The egress gate gave up, so the build container never ran."""
        self.jobs[job_name(build_id)]["status"] = {"failed": 1}
        self.gate_failures[str(build_id)] = message

    def evict(self, build_id: UUID, *, message: str) -> None:
        """The kubelet evicted the build pod; `message` is its status message."""
        self.jobs[job_name(build_id)]["status"] = {"failed": 1}
        self.evictions[str(build_id)] = message

    def oom_kill(self, build_id: UUID) -> None:
        """The kernel killed the build container at its memory limit."""
        self.fail(build_id, error=None)
        self.oom_kills.add(str(build_id))


@pytest.fixture
def cluster():
    return FakeCluster()


@pytest.fixture(scope="module")
def signing_key():
    return registry_tokens.generate_private_key()


@pytest.fixture
def settings(signing_key):
    return CaelusSettings(
        _env_file=None,
        s3_endpoint_url="https://blob.example.invalid",
        s3_bucket="test",
        s3_access_key_id="k",
        s3_secret_access_key="s",
        build_max_in_flight=1,
        # Terraform supplies these in a real environment; the defaults are
        # empty and `build_job_manifest` refuses to build a Job without them.
        builder_image="registry.invalid/caelus/builder:0.0.0-test",
        registry_host="cr.test.example",
        registry_token_issuer="caelus-test",
        registry_signing_private_key=registry_tokens.private_key_pem(signing_key),
        build_node_pool="tenant",
    )


@pytest.fixture(autouse=True)
def _no_presigning(monkeypatch):
    """The artifact URL is minted by the artifacts service; stub the signing."""
    monkeypatch.setattr(
        build_worker.artifact_service,
        "artifact_download_url",
        lambda user_id, artifact_id, settings=None: f"https://store.invalid/{user_id}/{artifact_id}",
    )


def _user(session, email="build-worker@example.com"):
    return make_accepted_user(session, email)


def _queued(session, user_id, artifact_id=None, **kwargs) -> BuildORM:
    """A build of one of the user's deployments; the owner is the deployment's."""
    kwargs.setdefault("status", BUILD_STATUS_QUEUED)
    kwargs.setdefault("deployment_id", make_bare_deployment(session, user_id).id)
    build = BuildORM(artifact_id=artifact_id or uuid4().hex, **kwargs)
    session.add(build)
    session.commit()
    session.refresh(build)
    return build


# ---------------------------------------------------------------------------
# Claiming
# ---------------------------------------------------------------------------


def test_a_queued_build_is_claimed_and_gets_a_job(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert result.claimed == [build.id]
    assert build.status == BUILD_STATUS_RUNNING
    assert build.started_at is not None
    assert build.job_id == job_name(build.id)
    assert cluster.created[0]["metadata"]["name"] == job_name(build.id)


def test_the_oldest_queued_build_is_claimed_first(db_session, cluster, settings):
    user = _user(db_session)
    base = datetime(2026, 8, 14, 9, 0, tzinfo=UTC)
    older = _queued(db_session, user.id, created_at=base)
    _queued(db_session, user.id, created_at=base + timedelta(minutes=5))

    result = run_pass(db_session, client=cluster, settings=settings)

    assert result.claimed == [older.id]


def test_no_claim_while_at_the_in_flight_limit(db_session, cluster, settings):
    user = _user(db_session)
    first = _queued(db_session, user.id)
    assert run_pass(db_session, client=cluster, settings=settings).claimed == [first.id]
    second = _queued(db_session, user.id)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(second)
    assert result.claimed == []
    assert second.status == BUILD_STATUS_QUEUED


def test_a_queued_build_is_claimed_once_capacity_frees(db_session, cluster, settings):
    user = _user(db_session)
    first = _queued(db_session, user.id)
    second = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(first)
    cluster.complete(first.id)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(first)
    db_session.refresh(second)
    assert first.status == BUILD_STATUS_SUCCEEDED
    # Advancing runs before claiming, so the freed slot is reused in the *same*
    # pass rather than a whole interval later.
    assert result.claimed == [second.id]
    assert second.status == BUILD_STATUS_RUNNING


def test_the_in_flight_limit_is_honored_above_one(db_session, cluster, settings):
    user = _user(db_session)
    for _ in range(5):
        _queued(db_session, user.id)
    settings.build_max_in_flight = 3

    result = run_pass(db_session, client=cluster, settings=settings)

    assert len(result.claimed) == 3
    running = db_session.exec(select(BuildORM).where(BuildORM.status == BUILD_STATUS_RUNNING)).all()
    assert len(running) == 3


def test_a_claim_is_atomic_under_concurrency(db_session, cluster, settings):
    """Two claims must never hand out the same build.

    Driven directly at the claim rather than through a thread pool: what
    matters here is that the statement selects and updates in one shot, which
    repeated calls expose. Genuine concurrency against the claim is covered by
    the parallel-worker test in test_jobs_service.py.
    """
    user = _user(db_session)
    builds = {_queued(db_session, user.id).id for _ in range(4)}
    now = datetime.now(UTC)

    claimed = []
    while True:
        build = build_worker._claim_next_build(db_session, now=now)
        if build is None:
            break
        claimed.append(build.id)

    assert len(claimed) == len(set(claimed)) == 4
    assert set(claimed) == builds


def test_the_job_is_created_after_the_status_transition(db_session, cluster, settings):
    """If the Job were created first, a crash in between would leave a Job with
    no build row pointing at it."""
    user = _user(db_session)
    build = _queued(db_session, user.id)
    seen: list[str] = []

    original = cluster.create_job

    def _spy(manifest):
        db_session.refresh(build)
        seen.append(build.status)
        return original(manifest)

    cluster.create_job = _spy
    run_pass(db_session, client=cluster, settings=settings)

    assert seen == [BUILD_STATUS_RUNNING]


def test_a_failure_to_create_the_job_leaves_a_recoverable_null(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    cluster.create_error = RuntimeError("apiserver unavailable")

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_RUNNING
    assert build.job_id is None


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------


def test_success_adopts_the_reported_image(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.complete(build.id, image=IMAGE)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert result.succeeded == [build.id]
    assert build.status == BUILD_STATUS_SUCCEEDED
    assert build.image == IMAGE
    assert build.finished_at is not None


def test_an_unsuccessful_job_fails_the_build(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.fail(build.id)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert result.failed == [build.id]
    assert build.status == BUILD_STATUS_FAILED
    assert build.image is None


def test_a_failed_egress_gate_fails_the_build_and_says_so_in_its_log(
    db_session, cluster, settings
):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.fail_gate(build.id, message="egress-gate: 10.43.0.1:443 still reachable")

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert result.failed == [build.id]
    assert build.status == BUILD_STATUS_FAILED
    assert bytes(build.log) == build_worker.GATE_FAILURE_LOG_LINE
    assert b"10.43" not in bytes(build.log)


def test_the_gate_failure_line_follows_existing_output_on_its_own_line(
    db_session, cluster, settings
):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"partial"
    cluster.fail_gate(build.id)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert bytes(build.log) == b"partial\n" + build_worker.GATE_FAILURE_LOG_LINE


def test_an_ordinary_failure_adds_no_gate_line(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"npm ERR!\n"
    cluster.fail(build.id)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert bytes(build.log) == b"npm ERR!\n"


BUILDKIT_EVICTION = 'Usage of EmptyDir volume "buildkit" exceeds the limit "6Gi". '


def test_an_evicted_build_fails_and_says_why_in_its_log(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"#14 Collecting torch"
    cluster.evict(build.id, message=BUILDKIT_EVICTION)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert result.failed == [build.id]
    assert build.status == BUILD_STATUS_FAILED
    assert bytes(build.log) == b"#14 Collecting torch\n" + build_worker.eviction_log_line(
        BUILDKIT_EVICTION
    )


def test_an_oom_killed_build_fails_and_says_why_in_its_log(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"#22 [6/8] Compiling methods..."
    cluster.oom_kill(build.id)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert result.failed == [build.id]
    assert build.status == BUILD_STATUS_FAILED
    assert bytes(build.log) == (
        b"#22 [6/8] Compiling methods...\n" + build_worker.OOM_LOG_LINE
    )
    assert build_jobs.MEMORY_LIMIT.encode() in build_worker.OOM_LOG_LINE


def test_a_build_that_fails_by_itself_is_not_called_out_of_memory(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"npm ERR!\n"
    cluster.fail(build.id)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert bytes(build.log) == b"npm ERR!\n"


def test_a_gate_failure_explains_the_build_even_if_the_pod_was_also_evicted(
    db_session, cluster, settings
):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.fail_gate(build.id)
    cluster.evictions[str(build.id)] = BUILDKIT_EVICTION

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert bytes(build.log) == build_worker.GATE_FAILURE_LOG_LINE


@pytest.mark.parametrize(
    ("message", "says"),
    [
        (BUILDKIT_EVICTION, b"more than 6Gi of image layers and build cache"),
        ('Usage of EmptyDir volume "work" exceeds the limit "2Gi". ', b"working copy of the project past 2Gi"),
        ("Pod ephemeral local storage usage exceeds the total limit of containers 8Gi. ", b"more than 8Gi of disk space"),
        ('Container build exceeded its local ephemeral storage limit "8Gi". ', b"more than 8Gi of disk space"),
        (
            "The node was low on resource: ephemeral-storage. Threshold quantity: 2544205452,"
            " available: 2434404Ki. Container app was using 1820208Ki, request is 0, has larger"
            " consumption of ephemeral-storage. ",
            b"This is a platform problem, not your code",
        ),
        ("Pod was rejected: The node had condition: [DiskPressure]. ", b"This is a platform problem, not your code"),
        ("Evicted", b"stopped by the platform before it finished"),
    ],
    ids=["buildkit", "work", "pod-limit", "container-limit", "node-low", "node-condition", "unknown"],
)
def test_the_eviction_line_names_the_limit_and_nothing_internal(message, says):
    line = build_worker.eviction_log_line(message)

    assert says in line
    assert line.startswith(b"freepod: ") and line.endswith(b"\n") and line.count(b"\n") == 1
    for internal in (b"Threshold", b"2544205452", b"Container app", b"DiskPressure", b"EmptyDir"):
        assert internal not in line


def test_success_reporting_no_image_fails_the_build(db_session, cluster, settings):
    """There is nothing a deployment could run, so it is not a usable build."""
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.complete(build.id, image=None)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert build.image is None


def test_a_success_reporting_an_error_payload_fails_the_build(db_session, cluster, settings):
    """The builder writes {"error": ...} on failure; it must not read as success."""
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.jobs[job_name(build.id)]["status"] = {"succeeded": 1}
    cluster.termination[str(build.id)] = json.dumps({"error": "stack detection failed"})

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED


def test_a_missing_job_fails_the_build(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.jobs.clear()

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED


def test_a_null_job_id_fails_the_build_and_deletes_any_orphan(db_session, cluster, settings):
    """The worker died between claiming and recording the Job. The Job may
    exist under its deterministic name, so it is deleted rather than left to
    consume the node."""
    user = _user(db_session)
    build = _queued(db_session, user.id, status=BUILD_STATUS_RUNNING, started_at=datetime.now(UTC))

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert job_name(build.id) in cluster.deleted


USAGE = {
    "cpu_seconds": 41.2,
    "memory_byte_seconds": 71_000_000_000,
    "memory_peak_bytes": 812_000_000,
    "started_at": "2026-09-25T22:45:41.250Z",
    "finished_at": "2026-09-25T22:46:56.000Z",
}


def _running(db_session, cluster, settings) -> BuildORM:
    build = _queued(db_session, _user(db_session).id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    return build


def _assert_measured(build: BuildORM) -> None:
    assert is_measured(build)
    assert build.usage_cpu_seconds == 41.2
    assert build.usage_memory_byte_seconds == 71_000_000_000
    assert build.usage_memory_peak_bytes == 812_000_000
    assert build.usage_started_at == datetime(2026, 9, 25, 22, 45, 41, 250_000)
    assert build.usage_finished_at == datetime(2026, 9, 25, 22, 46, 56)
    assert build.usage_recorded_at is None


def test_a_succeeded_build_stores_its_usage(db_session, cluster, settings):
    build = _running(db_session, cluster, settings)
    cluster.complete(build.id, usage=USAGE)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_SUCCEEDED
    _assert_measured(build)


def test_a_failed_build_that_reported_stores_its_usage(db_session, cluster, settings):
    build = _running(db_session, cluster, settings)
    cluster.fail(build.id, usage=USAGE)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    _assert_measured(build)


def test_a_failed_build_that_did_not_report_is_marked_for_estimating(
    db_session, cluster, settings
):
    """An OOM or deadline kill leaves no termination message."""
    build = _running(db_session, cluster, settings)
    cluster.fail(build.id, error=None)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert not is_measured(build)
    assert build.usage_cpu_seconds is None and build.usage_started_at is None


def test_a_build_from_a_builder_that_does_not_report_is_marked_for_estimating(
    db_session, cluster, settings
):
    build = _running(db_session, cluster, settings)
    cluster.complete(build.id)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_SUCCEEDED
    assert not is_measured(build)


def test_a_build_whose_job_vanished_is_marked_for_estimating(db_session, cluster, settings):
    build = _running(db_session, cluster, settings)
    cluster.jobs.clear()

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert not is_measured(build)


def test_a_build_that_never_got_a_job_is_never_recorded(db_session, cluster, settings):
    build = _queued(
        db_session, _user(db_session).id, status=BUILD_STATUS_RUNNING, started_at=datetime.now(UTC)
    )

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert build.job_id is None and not is_measured(build)


def test_a_finished_builds_usage_reaches_the_ledger_once_settled(
    db_session, cluster, settings, seeded_catalog
):
    start = datetime(2026, 9, 25, 14, 8, tzinfo=UTC)
    build = _queued(db_session, _user(db_session).id)
    run_pass(db_session, client=cluster, settings=settings, now=start)
    cluster.complete(
        build.id,
        usage={**USAGE, "started_at": "2026-09-25T14:08:01Z", "finished_at": "2026-09-25T14:10:01Z"},
    )
    run_pass(db_session, client=cluster, settings=settings, now=start + timedelta(minutes=2))

    unsettled = run_pass(
        db_session, client=cluster, settings=settings, now=start + timedelta(minutes=55)
    )
    settled = run_pass(
        db_session, client=cluster, settings=settings, now=start + timedelta(minutes=57)
    )

    db_session.refresh(build)
    assert (unsettled.usage_recorded, settled.usage_recorded) == (0, 1)
    assert build.usage_recorded_at is not None
    subject = db_session.exec(
        select(UsageSubjectORM).where(UsageSubjectORM.ref == str(build.id))
    ).one()
    samples = db_session.exec(
        select(UsageSampleORM).where(UsageSampleORM.subject_id == subject.id)
    ).all()
    assert {s.window_start for s in samples} == {datetime(2026, 9, 25, 14)}
    assert len(samples) == 9


@pytest.mark.parametrize(
    "usage",
    [
        {**USAGE, "cpu_seconds": -1},
        {**USAGE, "cpu_seconds": "41"},
        {**USAGE, "memory_byte_seconds": True},
        {**USAGE, "started_at": "2026-09-25T22:45:41"},
        {**USAGE, "finished_at": "not a time"},
        {**USAGE, "started_at": USAGE["finished_at"], "finished_at": USAGE["started_at"]},
        {k: v for k, v in USAGE.items() if k != "memory_peak_bytes"},
        [],
    ],
    ids=["negative", "string", "bool", "naive-time", "bad-time", "reversed", "missing", "list"],
)
def test_a_malformed_usage_report_is_not_believed(usage):
    message = json.dumps({"image": IMAGE, "usage": usage})

    assert build_jobs.parse_usage_from_termination_message(message) is None
    assert build_jobs.parse_image_from_termination_message(message) == IMAGE


def test_a_finished_job_is_adopted_after_a_worker_restart(db_session, cluster, settings):
    """The whole point of visiting every running build on every pass: a build
    that succeeded while no worker was alive must not be failed."""
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.complete(build.id)

    # A "new" worker: nothing carried over but the database and the cluster.
    fresh_result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_SUCCEEDED
    assert build.image == IMAGE
    assert fresh_result.failed == []


def test_a_still_running_job_is_left_alone(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)

    result = run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_RUNNING
    assert result.advanced == 1
    assert cluster.deleted == []


# ---------------------------------------------------------------------------
# Deadline backstop
# ---------------------------------------------------------------------------


def test_an_over_deadline_job_is_deleted_and_failed(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    later = datetime.now(UTC) + timedelta(
        seconds=settings.build_deadline_seconds + settings.build_deadline_grace_seconds + 60
    )

    run_pass(db_session, client=cluster, settings=settings, now=later)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert build.job_id in cluster.deleted


def test_a_build_inside_the_grace_period_is_not_touched(db_session, cluster, settings):
    """Kubernetes owns the deadline; the worker only acts if it failed to."""
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    just_past = datetime.now(UTC) + timedelta(seconds=settings.build_deadline_seconds + 5)

    run_pass(db_session, client=cluster, settings=settings, now=just_past)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_RUNNING
    assert cluster.deleted == []


# ---------------------------------------------------------------------------
# Log mirroring
# ---------------------------------------------------------------------------


def test_the_log_is_mirrored_across_passes(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)

    for chunk in (b"step 1\n", b"step 1\nstep 2\n", b"step 1\nstep 2\nstep 3\n"):
        cluster.logs[str(build.id)] = chunk
        run_pass(db_session, client=cluster, settings=settings)
        db_session.refresh(build)
        assert bytes(build.log) == chunk


def test_a_shorter_read_never_shortens_the_stored_log(db_session, cluster, settings):
    """A container runtime may rotate output away; clients have already read
    the longer version at offsets that must stay meaningful."""
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"a full and complete log\n"
    run_pass(db_session, client=cluster, settings=settings)

    cluster.logs[str(build.id)] = b"rotated\n"
    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert bytes(build.log) == b"a full and complete log\n"


def test_an_empty_read_does_not_clear_the_log(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"output\n"
    run_pass(db_session, client=cluster, settings=settings)

    cluster.logs[str(build.id)] = None  # pod gone, nothing to read
    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert bytes(build.log) == b"output\n"


def test_the_log_is_truncated_at_the_cap_with_a_marker(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    settings.build_log_max_bytes = 200
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"x" * 5000

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    stored = bytes(build.log)
    assert len(stored) <= 200
    assert b"truncated" in stored


def test_the_log_is_captured_before_the_outcome_is_recorded(db_session, cluster, settings):
    """A failed build's log is what explains the failure, so it must be stored
    even on the pass that fails the build."""
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    cluster.logs[str(build.id)] = b"ERROR: stack detection failed\n"
    cluster.fail(build.id)

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert b"stack detection failed" in bytes(build.log)


def test_hostile_log_bytes_survive_the_round_trip(db_session, cluster, settings):
    user = _user(db_session)
    build = _queued(db_session, user.id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    hostile = b"compiling\x00\xff\xfe raw \x80 bytes\n"
    cluster.logs[str(build.id)] = hostile

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert bytes(build.log) == hostile


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_truncate_keeps_the_total_within_the_cap():
    out = truncate_log(b"y" * 10_000, cap=500)

    assert len(out) == 500
    assert out.endswith(b"\n") or b"truncated" in out


def test_truncate_leaves_a_short_log_untouched():
    assert truncate_log(b"short", cap=500) == b"short"


@pytest.mark.parametrize(
    "stored,fresh,expected",
    [
        (b"", b"new", b"new"),
        (b"abc", b"abcdef", b"abcdef"),
        (b"abcdef", b"abc", b"abcdef"),  # shorter read discarded
        (b"abc", None, b"abc"),
        (b"abc", b"", b"abc"),
    ],
)
def test_merge_log_never_goes_backwards(stored, fresh, expected):
    assert merge_log(stored, fresh, cap=1000) == expected


# ---------------------------------------------------------------------------
# The Job manifest
# ---------------------------------------------------------------------------


def test_the_job_manifest_carries_the_security_posture(settings):
    build_id = uuid4()
    manifest = build_job_manifest(
        build_id=build_id, user_id=7, artifact_url="https://x/y", settings=settings
    )
    spec = manifest["spec"]
    pod = spec["template"]["spec"]

    assert manifest["metadata"]["name"] == f"build-{build_id}"
    assert manifest["metadata"]["labels"][BUILD_ID_LABEL] == str(build_id)
    assert spec["backoffLimit"] == 0
    assert spec["activeDeadlineSeconds"] == settings.build_deadline_seconds
    assert spec["ttlSecondsAfterFinished"] > 0
    assert pod["restartPolicy"] == "Never"
    assert pod["automountServiceAccountToken"] is False
    assert pod["serviceAccountName"] == "caelus-builder"
    assert pod["securityContext"]["runAsUser"] == 1000
    assert pod["securityContext"]["seccompProfile"]["type"] == "Unconfined"
    assert pod["securityContext"]["appArmorProfile"]["type"] == "Unconfined"


def test_without_a_runtime_class_the_build_runs_on_the_default_runtime(settings):
    pod = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
    )["spec"]["template"]["spec"]

    assert "runtimeClassName" not in pod
    assert all(v["name"] != "tmp" for v in pod["volumes"])


def test_a_sandboxed_build_keeps_the_default_profiles_and_a_disk_backed_tmp(settings):
    """gVisor handles BuildKit's user namespace itself, and would otherwise keep /tmp in memory."""
    pod = build_job_manifest(
        build_id=uuid4(),
        user_id=7,
        artifact_url="https://x/y",
        settings=settings.model_copy(update={"build_runtime_class": "gvisor"}),
    )["spec"]["template"]["spec"]

    assert pod["runtimeClassName"] == "gvisor"
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    assert pod["securityContext"]["appArmorProfile"]["type"] == "RuntimeDefault"
    assert pod["securityContext"]["runAsUser"] == 1000
    assert {"name": "tmp", "emptyDir": {}} in pod["volumes"]
    (build,) = [c for c in pod["containers"] if c["name"] == "build"]
    assert {"name": "tmp", "mountPath": "/tmp"} in build["volumeMounts"]


def test_a_sandboxed_build_also_reserves_the_sandbox(settings):
    """The sandbox is part of the build's requests and limits, so the build is billed for it."""

    def resources(**update: str) -> dict:
        pod = build_job_manifest(
            build_id=uuid4(),
            user_id=7,
            artifact_url="https://x/y",
            settings=settings.model_copy(update=update),
        )["spec"]["template"]["spec"]
        (build,) = [c for c in pod["containers"] if c["name"] == "build"]
        return build["resources"]

    plain, sandboxed = resources(), resources(build_runtime_class="gvisor")

    assert (plain["requests"]["cpu"], plain["requests"]["memory"]) == ("500m", "1Gi")
    assert (sandboxed["requests"]["cpu"], sandboxed["requests"]["memory"]) == ("510m", "1104Mi")
    assert (sandboxed["limits"]["cpu"], sandboxed["limits"]["memory"]) == ("6010m", "8272Mi")
    assert sandboxed["limits"]["ephemeral-storage"] == plain["limits"]["ephemeral-storage"]


def test_the_job_manifest_runs_the_egress_gate_first(settings):
    manifest = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
    )
    pod = manifest["spec"]["template"]["spec"]

    assert pod["initContainers"] == [
        egress_gate.gate_container(
            image=settings.egress_gate_image,
            deadline_seconds=settings.egress_gate_deadline_seconds,
        )
    ]
    assert [c["name"] for c in pod["containers"]] == ["build"]


def test_the_job_manifest_bounds_its_resources(settings):
    manifest = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
    )
    pod = manifest["spec"]["template"]["spec"]
    limits = pod["containers"][0]["resources"]["limits"]

    assert limits["cpu"] and limits["memory"] and limits["ephemeral-storage"]
    for volume in pod["volumes"]:
        assert volume["emptyDir"]["sizeLimit"], f"{volume['name']} is unbounded"


def test_the_job_manifest_prefers_the_configured_node_pool_without_requiring_it(settings):
    """Tolerating the pool's taint and preferring it moves builds there; a
    preference rather than a requirement lets them run elsewhere while it is down."""
    pod = build_job_manifest(
        build_id=uuid4(),
        user_id=7,
        artifact_url="https://x/y",
        settings=settings.model_copy(update={"build_node_pool": "tenant"}),
    )["spec"]["template"]["spec"]

    assert pod["tolerations"] == [
        {"key": NODE_POOL_LABEL, "operator": "Equal", "value": "tenant", "effect": "NoSchedule"}
    ]
    node_affinity = pod["affinity"]["nodeAffinity"]
    assert "requiredDuringSchedulingIgnoredDuringExecution" not in node_affinity
    (preferred,) = node_affinity["preferredDuringSchedulingIgnoredDuringExecution"]
    assert preferred["preference"]["matchExpressions"] == [
        {"key": NODE_POOL_LABEL, "operator": "In", "values": ["tenant"]}
    ]
    assert "nodeSelector" not in pod


def test_without_a_node_pool_the_job_manifest_schedules_like_any_pod(settings):
    pod = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y",
        settings=settings.model_copy(update={"build_node_pool": ""}),
    )["spec"]["template"]["spec"]

    assert "tolerations" not in pod
    assert "affinity" not in pod


def _env(manifest) -> dict[str, str]:
    return {e["name"]: e["value"] for e in manifest["spec"]["template"]["spec"]["containers"][0]["env"]}


def test_the_job_manifest_carries_only_expiring_credentials(settings):
    """The artifact URL and the build's capability; no database URL, no
    registry key, nothing long-lived."""
    manifest = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://store/one-object", settings=settings
    )
    env = _env(manifest)

    assert env["CAELUS_ARTIFACT_URL"] == "https://store/one-object"
    assert env["CAELUS_USER_ID"] == "7"
    assert env["CAELUS_REGISTRY"] == settings.registry_host
    assert env["CAELUS_REGISTRY_TOKEN"]
    assert "CAELUS_CACHE_SCOPE" not in env
    blob = json.dumps(manifest).lower()
    for forbidden in ("database_url", "postgres", "secret_access_key", "s3_access", "private key"):
        assert forbidden not in blob, f"{forbidden} leaked into the build Job"


def _capability(manifest, settings, key) -> dict:
    return jwt.decode(
        _env(manifest)["CAELUS_REGISTRY_TOKEN"], key.public_key(), algorithms=["ES256"],
        audience=settings.registry_host, issuer=settings.registry_token_issuer,
    )


def test_the_build_capability_names_exactly_five_repositories(settings, signing_key):
    build_id = uuid4()
    manifest = build_job_manifest(
        build_id=build_id, user_id=7, artifact_url="https://x/y", settings=settings
    )
    claims = _capability(manifest, settings, signing_key)

    assert claims["access"] == [
        {"type": "repository", "name": "u/7", "actions": ["pull", "push"]},
        {"type": "repository", "name": "railwayapp/railpack-frontend", "actions": ["pull"]},
        {"type": "repository", "name": "railwayapp/railpack-builder", "actions": ["pull"]},
        {"type": "repository", "name": "railwayapp/railpack-runtime", "actions": ["pull"]},
        {"type": "repository", "name": "docker/dockerfile", "actions": ["pull"]},
    ]
    assert claims["sub"] == f"build:{build_id}"


def test_the_build_capability_holds_no_pattern_delete_or_catalog(settings, signing_key):
    manifest = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
    )
    for entry in _capability(manifest, settings, signing_key)["access"]:
        assert entry["type"] == "repository"
        assert "*" not in entry["name"] and not entry["name"].endswith("/")
        assert set(entry["actions"]) <= {"pull", "push"}


def test_the_build_capability_outlives_the_deadline_by_the_margin(settings, signing_key):
    manifest = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
    )
    claims = _capability(manifest, settings, signing_key)

    assert claims["exp"] - claims["iat"] == settings.build_deadline_seconds + CAPABILITY_MARGIN_SECONDS


def test_the_capability_names_the_repositories_the_builder_uses(settings, signing_key):
    """build.py derives the push target on its own; the two sides must agree
    or every push is refused."""
    from tests.test_builder_script import build

    manifest = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
    )
    names = {e["name"] for e in _capability(manifest, settings, signing_key)["access"]}

    assert build.image_repository("7") in names
    assert not any(name.startswith("cache/") for name in names)
    assert build.FRONTEND_IMAGE.split("/", 1)[1].split("@")[0] in MIRRORED_REPOSITORIES
    assert build.DOCKERFILE_FRONTEND_REPO in MIRRORED_REPOSITORIES


def test_a_job_is_refused_when_the_registry_is_not_configured(settings):
    settings.registry_signing_private_key = ""

    with pytest.raises(RegistryKeyException):
        build_job_manifest(
            build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
        )


def test_the_job_uses_the_configured_builder_image(settings):
    manifest = build_job_manifest(
        build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
    )

    assert manifest["spec"]["template"]["spec"]["containers"][0]["image"] == settings.builder_image


def test_a_job_is_refused_when_no_builder_image_is_configured(settings):
    """The setting defaults to empty so that alembic, the tests and the local
    CLI can construct settings at all. Building is the one path that cannot,
    and it should say so rather than submit a Job with an empty image."""
    settings.builder_image = ""

    with pytest.raises(ValueError, match="CAELUS_BUILDER_IMAGE"):
        build_job_manifest(
            build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
        )


@pytest.mark.parametrize(
    "message,expected",
    [
        (json.dumps({"image": IMAGE}), IMAGE),
        (json.dumps({"error": "nope"}), None),
        (json.dumps({"image": ""}), None),
        (json.dumps({"image": 42}), None),
        (json.dumps(["not", "an", "object"]), None),
        ("not json at all", None),
        ("", None),
        (None, None),
    ],
)
def test_termination_message_parsing(message, expected):
    assert build_jobs.parse_image_from_termination_message(message) == expected


# ---------------------------------------------------------------------------
# kubectl client
# ---------------------------------------------------------------------------


def _kubectl(monkeypatch, *, stdout: str | bytes, returncode: int = 0) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return build_jobs.subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr="")

    monkeypatch.setattr(build_jobs.subprocess, "run", run)
    return calls


def _pod(init_statuses: list[dict]) -> str:
    return json.dumps({"items": [{"status": {"initContainerStatuses": init_statuses}}]})


def test_the_gate_failure_is_read_from_its_init_status(monkeypatch):
    _kubectl(monkeypatch, stdout=_pod([{
        "name": egress_gate.CONTAINER_NAME,
        "state": {"terminated": {"exitCode": 1, "reason": "Error", "message": "still reachable\n"}},
    }]))
    assert build_jobs.KubectlBuildJobClient(namespace="b").read_gate_failure("x") == "still reachable"


@pytest.mark.parametrize(
    "statuses",
    [
        [{"name": egress_gate.CONTAINER_NAME, "state": {"terminated": {"exitCode": 0}}}],
        [{"name": egress_gate.CONTAINER_NAME, "state": {"running": {}}}],
        [{"name": "other", "state": {"terminated": {"exitCode": 1, "message": "x"}}}],
        [],
    ],
    ids=["passed", "running", "not-the-gate", "none"],
)
def test_no_gate_failure_unless_the_gate_exited_non_zero(monkeypatch, statuses):
    _kubectl(monkeypatch, stdout=_pod(statuses))
    assert build_jobs.KubectlBuildJobClient(namespace="b").read_gate_failure("x") is None


def test_the_eviction_is_read_from_the_pod_status(monkeypatch):
    _kubectl(monkeypatch, stdout=json.dumps({"items": [{"status": {
        "phase": "Failed", "reason": "Evicted", "message": BUILDKIT_EVICTION,
    }}]}))
    assert build_jobs.KubectlBuildJobClient(namespace="b").read_eviction("x") == BUILDKIT_EVICTION.strip()


@pytest.mark.parametrize(
    "status",
    [{"phase": "Failed"}, {"phase": "Failed", "reason": "DeadlineExceeded", "message": "x"}, {}],
    ids=["no-reason", "other-reason", "empty"],
)
def test_no_eviction_unless_the_pod_says_evicted(monkeypatch, status):
    _kubectl(monkeypatch, stdout=json.dumps({"items": [{"status": status}]}))
    assert build_jobs.KubectlBuildJobClient(namespace="b").read_eviction("x") is None


@pytest.mark.parametrize(
    ("container", "terminated", "killed"),
    [
        ("build", {"reason": "OOMKilled", "exitCode": 137}, True),
        ("build", {"reason": "Error", "exitCode": 137}, False),
        ("build", None, False),
        ("other", {"reason": "OOMKilled", "exitCode": 137}, False),
    ],
)
def test_an_oom_kill_is_read_from_the_build_container(monkeypatch, container, terminated, killed):
    state = {"terminated": terminated} if terminated else {"running": {}}
    _kubectl(monkeypatch, stdout=json.dumps({"items": [{"status": {
        "phase": "Failed", "containerStatuses": [{"name": container, "state": state}],
    }}]}))
    assert build_jobs.KubectlBuildJobClient(namespace="b").read_oom_kill("x") is killed


def test_the_build_log_is_read_from_the_build_container_only(monkeypatch):
    calls = _kubectl(monkeypatch, stdout=b"out")
    build_jobs.KubectlBuildJobClient(namespace="b").read_log("x")
    cmd = calls[0]
    assert cmd[cmd.index("-c") + 1] == "build"


def _node(name: str, created: str, *, ready: bool = True, unschedulable: bool = False) -> dict:
    return {
        "metadata": {"name": name, "creationTimestamp": created},
        "spec": {"unschedulable": True} if unschedulable else {},
        "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "False"}]},
    }


def test_the_pool_node_is_the_oldest_ready_schedulable_one(monkeypatch):
    calls = _kubectl(monkeypatch, stdout=json.dumps({"items": [
        _node("old-cordoned", "2026-01-01T00:00:00Z", unschedulable=True),
        _node("old-not-ready", "2026-02-01T00:00:00Z", ready=False),
        _node("newer", "2026-04-01T00:00:00Z"),
        _node("older", "2026-03-01T00:00:00Z"),
    ]}))

    assert build_jobs.KubectlBuildJobClient(namespace="b").build_pool_node("tenant") == "older"
    assert calls[0][:5] == ["kubectl", "get", "nodes", "-l", f"{NODE_POOL_LABEL}=tenant"]


def test_no_pool_node_when_none_is_ready(monkeypatch):
    _kubectl(monkeypatch, stdout=json.dumps({"items": [_node("n", "2026-01-01T00:00:00Z", ready=False)]}))
    assert build_jobs.KubectlBuildJobClient(namespace="b").build_pool_node("tenant") is None


def test_a_failed_list_is_an_error_not_an_empty_pool(monkeypatch):
    _kubectl(monkeypatch, stdout="", returncode=1)
    with pytest.raises(RuntimeError):
        build_jobs.KubectlBuildJobClient(namespace="b").list_cache_pvcs()


def test_cache_volumes_and_seed_jobs_are_listed_by_label_with_their_deletion_state(monkeypatch):
    calls = _kubectl(monkeypatch, stdout=json.dumps({"items": [
        {"metadata": {"name": "a"}},
        {"metadata": {"name": "b", "deletionTimestamp": "2026-12-10T00:00:00Z"}},
    ]}))
    client = build_jobs.KubectlBuildJobClient(namespace="b")

    assert client.list_cache_pvcs() == [
        build_jobs.ClusterObject("a", False), build_jobs.ClusterObject("b", True)
    ]
    client.list_seed_jobs()
    assert calls[0][2:7] == ["pvc", "-n", "b", "-l", build_jobs.CACHE_SLOT_LABEL]
    assert calls[1][2:7] == ["jobs", "-n", "b", "-l", "app.kubernetes.io/component=build-seed"]


def test_a_pool_volume_is_deleted_without_waiting(monkeypatch):
    calls = _kubectl(monkeypatch, stdout="")
    build_jobs.KubectlBuildJobClient(namespace="b").delete_pvc("buildkit-cache-0-g2")
    assert calls[0][:6] == ["kubectl", "delete", "pvc", "buildkit-cache-0-g2", "-n", "b"]
    assert "--wait=false" in calls[0]


def test_only_this_environments_settled_released_pool_volumes_are_reported(monkeypatch):
    def pv(name, sc, ns, claim, phase, at="2026-12-10T11:00:00Z"):
        status = {"phase": phase}
        if at:
            status["lastPhaseTransitionTime"] = at
        return {
            "metadata": {"name": name},
            "spec": {"storageClassName": sc, "claimRef": {"namespace": ns, "name": claim}},
            "status": status,
        }

    _kubectl(monkeypatch, stdout=json.dumps({"items": [
        pv("mine", "local-path", "b", "buildkit-cache-0-g2", "Released"),
        pv("failed", "local-path", "b", "buildkit-cache-1-g3", "Failed"),
        pv("untimed", "local-path", "b", "buildkit-cache-1-g4", "Released", at=None),
        pv("being-removed", "local-path", "b", "buildkit-cache-1-g5", "Released", at="2026-12-10T11:55:00Z"),
        pv("bound", "local-path", "b", "buildkit-cache-0-g4", "Bound"),
        pv("other-env", "local-path", "b-dev", "buildkit-cache-0-g2", "Released"),
        pv("other-claim", "local-path", "b", "data-postgres-0", "Released"),
        pv("other-class", "ceph", "b", "buildkit-cache-0-g2", "Released"),
    ]}))

    assert build_jobs.KubectlBuildJobClient(namespace="b").list_released_cache_pvs(
        "local-path", released_before=datetime(2026, 12, 10, 11, 50, tzinfo=UTC)
    ) == ["mine", "failed", "untimed"]


def test_ensuring_a_volume_creates_it_only_when_absent(monkeypatch):
    created: list[list[str]] = []
    monkeypatch.setattr(build_jobs, "run_command", lambda cmd, **k: created.append(cmd))
    manifest = {"metadata": {"name": "buildkit-cache-0-g2"}}
    client = build_jobs.KubectlBuildJobClient(namespace="b")

    _kubectl(monkeypatch, stdout="", returncode=1)
    client.ensure_pvc(manifest)
    assert len(created) == 1

    _kubectl(monkeypatch, stdout=json.dumps({"metadata": {"name": "buildkit-cache-0-g2"}}))
    client.ensure_pvc(manifest)
    assert len(created) == 1

    _kubectl(monkeypatch, stdout=json.dumps(
        {"metadata": {"name": "buildkit-cache-0-g2", "deletionTimestamp": "2026-12-10T00:00:00Z"}}
    ))
    with pytest.raises(build_jobs.PvcTerminating):
        client.ensure_pvc(manifest)
