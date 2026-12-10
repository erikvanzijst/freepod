"""The build cache volume pool: leasing, clean marking, the sweep and seeds.

Against the real database, since the lease's safety rests on row locks and a
partial unique index, and the faked cluster from ``test_build_worker``.
"""

from __future__ import annotations

import logging
import random
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.build_worker import PoolNode, _claim_next_build, run_pass
from app.models import BuildORM, DeploymentORM
from app.models.build_cache import (
    SPARE_FAILED,
    SPARE_PENDING,
    SPARE_SEEDED,
    SPARE_SEEDING,
    BuildCacheVolumeORM,
)
from app.services import build_cache, build_jobs
from app.services.build_constants import (
    BUILD_STATUS_FAILED,
    BUILD_STATUS_QUEUED,
    BUILD_STATUS_RUNNING,
    BUILD_STATUS_SUCCEEDED,
)
from app.services.build_jobs import BUILD_ID_LABEL, cache_pvc_name, job_name, seed_job_name
from tests.conftest import db_session, make_accepted_user, make_bare_deployment  # noqa: F401
from tests.test_build_worker import (  # noqa: F401
    IMAGE,
    FakeCluster,
    _no_presigning,
    _queued,
    cluster,
    settings,
    signing_key,
)

T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def pool(settings):
    def _pool(size: int):
        return settings.model_copy(update={"build_cache_volumes": size})

    return _pool


def _deployment(session, email: str | None = None) -> DeploymentORM:
    user = make_accepted_user(session, email or f"{uuid4().hex[:8]}@example.com")
    return make_bare_deployment(session, user.id)


def _sibling(session, deployment: DeploymentORM) -> DeploymentORM:
    return make_bare_deployment(session, deployment.user_id)


def _start(session, deployment, settings, *, no_cache=False, now=T0) -> BuildORM:
    build = BuildORM(
        deployment_id=deployment.id,
        artifact_id=uuid4().hex,
        status=BUILD_STATUS_RUNNING,
        started_at=now,
        no_cache=no_cache,
    )
    session.add(build)
    session.flush()
    build_cache.lease(session, build, owner_id=deployment.user_id, settings=settings, now=now)
    session.commit()
    session.refresh(build)
    return build


def _end(session, build: BuildORM, *, clean: bool = True) -> None:
    build.transition_to(BUILD_STATUS_SUCCEEDED, image=IMAGE)
    if clean:
        build_cache.mark_clean(session, build)
    session.add(build)
    session.commit()


def _row(session, slot: int = 0) -> BuildCacheVolumeORM:
    session.expire_all()
    return session.exec(select(BuildCacheVolumeORM).where(BuildCacheVolumeORM.slot == slot)).one()


def _seed(session, slot: int = 0, builder: str | None = None) -> None:
    row = _row(session, slot)
    row.spare_state = SPARE_SEEDED
    row.spare_builder = builder
    session.add(row)
    session.commit()


def _pvc(build: BuildORM) -> str:
    return cache_pvc_name(build.cache_slot, build.cache_generation)


# ---------------------------------------------------------------------------
# Leasing
# ---------------------------------------------------------------------------


def test_a_pool_of_zero_leases_nothing(db_session, pool):
    build = _start(db_session, _deployment(db_session), pool(0))

    assert build.cache_slot is None
    assert db_session.exec(select(BuildCacheVolumeORM)).all() == []


def test_the_first_lease_skips_the_unseeded_spare_for_a_fresh_name(db_session, pool):
    build = _start(db_session, _deployment(db_session), pool(1))

    row = _row(db_session)
    assert (build.cache_slot, build.cache_generation) == (0, 2)
    assert (row.generation, row.spare_generation, row.next_generation) == (2, 1, 3)
    assert row.clean is False and row.spare_state == SPARE_PENDING


def test_a_deployments_own_volume_is_preferred_over_unused_and_older_ones(db_session, pool):
    settings = pool(3)
    other, mine = _deployment(db_session), _deployment(db_session)
    _end(db_session, _start(db_session, other, settings, now=T0))
    first = _start(db_session, mine, settings, now=T0 + timedelta(minutes=1))
    _end(db_session, first)

    again = _start(db_session, mine, settings, now=T0 + timedelta(minutes=2))

    assert (again.cache_slot, again.cache_generation) == (first.cache_slot, first.cache_generation)


def test_a_volume_without_tenant_state_comes_before_the_least_recently_used(db_session, pool):
    settings = pool(2)
    used = _start(db_session, _deployment(db_session), settings)
    _end(db_session, used)

    fresh = _start(db_session, _deployment(db_session), settings, now=T0 + timedelta(hours=1))

    assert fresh.cache_slot != used.cache_slot


def test_the_least_recently_used_volume_is_reclaimed_with_a_new_name(db_session, pool):
    settings = pool(2)
    older = _start(db_session, _deployment(db_session), settings, now=T0)
    _end(db_session, older)
    newer = _start(db_session, _deployment(db_session), settings, now=T0 + timedelta(minutes=1))
    _end(db_session, newer)

    third = _start(db_session, _deployment(db_session), settings, now=T0 + timedelta(minutes=2))

    assert third.cache_slot == older.cache_slot
    assert third.cache_generation != older.cache_generation


def test_two_projects_of_one_owner_do_not_evict_each_other(db_session, pool):
    settings = pool(3)
    stranger = _start(db_session, _deployment(db_session), settings, now=T0)
    _end(db_session, stranger)
    first = _deployment(db_session)
    second = _sibling(db_session, first)

    seen: dict = {}
    for minute in range(1, 7):
        deployment = first if minute % 2 else second
        build = _start(db_session, deployment, settings, now=T0 + timedelta(minutes=minute))
        _end(db_session, build)
        seen.setdefault(deployment.id, set()).add((build.cache_slot, build.cache_generation))

    assert len(seen[first.id]) == len(seen[second.id]) == 1
    assert seen[first.id] != seen[second.id]


def test_a_volume_passes_between_one_owners_deployments_as_it_is(db_session, pool):
    settings = pool(1)
    first = _deployment(db_session)
    built = _start(db_session, first, settings)
    _end(db_session, built)

    sibling = _start(db_session, _sibling(db_session, first), settings)

    assert _pvc(sibling) == _pvc(built)


def test_another_owners_volume_is_replaced(db_session, pool):
    settings = pool(1)
    theirs = _start(db_session, _deployment(db_session), settings)
    _end(db_session, theirs)

    mine = _start(db_session, _deployment(db_session), settings)

    assert mine.cache_slot == theirs.cache_slot
    assert _pvc(mine) != _pvc(theirs)
    assert _row(db_session).owner_id == db_session.get(DeploymentORM, mine.deployment_id).user_id


def test_a_dirty_volume_is_replaced_even_for_its_own_deployment(db_session, pool):
    settings = pool(1)
    deployment = _deployment(db_session)
    first = _start(db_session, deployment, settings)
    _end(db_session, first, clean=False)

    again = _start(db_session, deployment, settings)

    assert _pvc(again) != _pvc(first)


def test_a_seeded_spare_becomes_current_and_a_new_spare_is_named(db_session, pool):
    settings = pool(1)
    first = _start(db_session, _deployment(db_session), settings)
    _end(db_session, first)
    _seed(db_session)
    spare = _row(db_session).spare_generation

    second = _start(db_session, _deployment(db_session), settings)

    row = _row(db_session)
    assert second.cache_generation == spare
    assert row.spare_generation not in (0, 1, 2, spare)
    assert row.spare_state == SPARE_PENDING


def test_an_unseeded_spare_is_left_alone(db_session, pool):
    settings = pool(1)
    first = _start(db_session, _deployment(db_session), settings)
    _end(db_session, first)
    row = _row(db_session)
    row.spare_state = SPARE_SEEDING
    db_session.add(row)
    db_session.commit()

    second = _start(db_session, _deployment(db_session), settings)

    row = _row(db_session)
    assert second.cache_generation not in (first.cache_generation, row.spare_generation)
    assert (row.spare_generation, row.spare_state) == (1, SPARE_SEEDING)


def test_the_reviewed_name_collision_cannot_happen(db_session, pool):
    """A builds while the spare is unseeded, the spare seeds, B takes it. The
    next spare must not be A's volume's name."""
    settings = pool(1)
    a = _start(db_session, _deployment(db_session), settings)
    _end(db_session, a)
    _seed(db_session)

    b = _start(db_session, _deployment(db_session), settings)
    _end(db_session, b)
    row = _row(db_session)

    assert row.spare_generation != a.cache_generation
    _seed(db_session)
    c = _start(db_session, _deployment(db_session), settings)
    assert _pvc(c) not in (_pvc(a), _pvc(b))


def test_no_cache_replaces_the_owners_own_volume(db_session, pool):
    settings = pool(1)
    deployment = _deployment(db_session)
    first = _start(db_session, deployment, settings)
    _end(db_session, first)

    clean = _start(db_session, deployment, settings, no_cache=True)
    _end(db_session, clean)
    later = _start(db_session, deployment, settings)

    assert _pvc(clean) != _pvc(first)
    assert _pvc(later) == _pvc(clean)


def test_no_cache_keeps_a_volume_that_holds_no_tenant_state(db_session, pool):
    settings = pool(1)
    first = _start(db_session, _deployment(db_session), settings)
    _end(db_session, first)
    row = _row(db_session)
    row.owner_id, row.deployment_id, row.clean = None, None, True
    db_session.add(row)
    db_session.commit()

    build = _start(db_session, _deployment(db_session), settings, no_cache=True)

    assert _pvc(build) == _pvc(first)


def test_with_every_volume_busy_a_build_gets_none(db_session, pool):
    settings = pool(1)
    busy = _start(db_session, _deployment(db_session), settings)

    other = _start(db_session, _deployment(db_session), settings)

    assert busy.cache_slot == 0
    assert other.cache_slot is None


def test_the_database_refuses_two_running_builds_on_one_slot(db_session, pool):
    deployment = _deployment(db_session)
    for _ in range(2):
        db_session.add(
            BuildORM(
                deployment_id=deployment.id, artifact_id=uuid4().hex,
                status=BUILD_STATUS_RUNNING, cache_slot=0, cache_generation=2,
            )
        )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_a_late_finish_of_an_old_lease_changes_nothing(db_session, pool):
    settings = pool(1)
    old = _start(db_session, _deployment(db_session), settings)
    row = _row(db_session)
    row.generation = row.mint()
    db_session.add(row)
    db_session.commit()

    _end(db_session, old)

    assert _row(db_session).clean is False


# ---------------------------------------------------------------------------
# The worker
# ---------------------------------------------------------------------------


def _buildkit_volume(manifest: dict) -> dict:
    return next(
        v for v in manifest["spec"]["template"]["spec"]["volumes"] if v["name"] == "buildkit"
    )


def _env(manifest: dict) -> dict:
    return {e["name"]: e["value"] for e in manifest["spec"]["template"]["spec"]["containers"][0]["env"]}


def test_the_volume_is_ensured_before_the_job_that_mounts_it(db_session, cluster, pool):
    build = _queued(db_session, make_accepted_user(db_session, "w@example.com").id)

    run_pass(db_session, client=cluster, settings=pool(1))

    db_session.refresh(build)
    pvc = _pvc(build)
    assert cluster.events == [("pvc", pvc), ("job", job_name(build.id))]
    assert cluster.pvcs[pvc]["manifest"]["metadata"]["annotations"] == {
        "volume.kubernetes.io/selected-node": "build-node-1"
    }
    manifest = cluster.created[0]
    assert _buildkit_volume(manifest) == {
        "name": "buildkit", "persistentVolumeClaim": {"claimName": pvc}
    }
    assert _env(manifest)["CAELUS_BUILDKIT_GC"] == "1"


def test_an_existing_volume_is_not_created_again(db_session, cluster, pool):
    deployment = _deployment(db_session)
    first = _queued(db_session, deployment.user_id, deployment_id=deployment.id)
    run_pass(db_session, client=cluster, settings=pool(1))
    cluster.complete(first.id)
    run_pass(db_session, client=cluster, settings=pool(1))

    second = _queued(db_session, deployment.user_id, deployment_id=deployment.id)
    run_pass(db_session, client=cluster, settings=pool(1))

    db_session.refresh(first)
    db_session.refresh(second)
    assert _pvc(first) == _pvc(second)
    assert [e for e in cluster.events if e[0] == "pvc"] == [("pvc", _pvc(first))]


def test_without_a_pool_node_builds_run_on_an_empty_dir(db_session, cluster, pool):
    cluster.node = None
    build = _queued(db_session, make_accepted_user(db_session, "w@example.com").id)

    run_pass(db_session, client=cluster, settings=pool(1))

    db_session.refresh(build)
    assert build.cache_slot is None
    assert "emptyDir" in _buildkit_volume(cluster.created[0])
    assert cluster.pvcs == {}


def test_a_disabled_pool_never_looks_up_the_node(db_session, cluster, pool):
    _queued(db_session, make_accepted_user(db_session, "w@example.com").id)

    run_pass(db_session, client=cluster, settings=pool(0))

    assert cluster.node_lookups == 0
    assert "emptyDir" in _buildkit_volume(cluster.created[0])


def test_a_volume_that_cannot_be_ensured_fails_the_build_and_dirties_the_slot(
    db_session, cluster, pool
):
    build = _queued(db_session, make_accepted_user(db_session, "w@example.com").id)
    cluster.pvc_error = RuntimeError("the API server said no")

    run_pass(db_session, client=cluster, settings=pool(1))
    db_session.refresh(build)
    assert (build.status, build.job_id) == (BUILD_STATUS_RUNNING, None)
    assert cluster.created == []

    run_pass(db_session, client=cluster, settings=pool(1))
    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert _row(db_session).clean is False


def test_a_volume_removed_by_hand_is_replaced_rather_than_failing_the_build(
    db_session, cluster, pool
):
    owner = make_accepted_user(db_session, "w@example.com").id
    first = _queued(db_session, owner)
    run_pass(db_session, client=cluster, settings=pool(1))
    cluster.complete(first.id)
    run_pass(db_session, client=cluster, settings=pool(1))
    db_session.refresh(first)
    current = _pvc(first)
    cluster.pvcs[current]["deleting"] = True

    second = _queued(db_session, owner, deployment_id=first.deployment_id)
    run_pass(db_session, client=cluster, settings=pool(1))

    db_session.refresh(second)
    assert second.status == BUILD_STATUS_RUNNING and second.job_id is not None
    assert second.cache_generation != first.cache_generation
    assert _row(db_session).generation == second.cache_generation
    assert _buildkit_volume(cluster.created[-1])["persistentVolumeClaim"]["claimName"] == _pvc(second)


@pytest.mark.parametrize("ending", ["succeeded", "failed"])
def test_a_finished_pool_build_releases_its_volume(db_session, cluster, pool, ending):
    build = _queued(db_session, make_accepted_user(db_session, "w@example.com").id)
    run_pass(db_session, client=cluster, settings=pool(1))
    if ending == "succeeded":
        cluster.complete(build.id)
    else:
        cluster.fail(build.id, error="push refused")

    run_pass(db_session, client=cluster, settings=pool(1))

    db_session.refresh(build)
    assert build.status == ending
    assert build.job_id in cluster.deleted


def test_an_emptydir_build_keeps_its_job_for_adoption(db_session, cluster, pool):
    build = _queued(db_session, make_accepted_user(db_session, "w@example.com").id)
    run_pass(db_session, client=cluster, settings=pool(0))
    cluster.complete(build.id)

    run_pass(db_session, client=cluster, settings=pool(0))

    db_session.refresh(build)
    assert build.status == "succeeded"
    assert cluster.deleted == []


def test_a_crash_after_the_lease_leaves_a_failed_build_and_a_dirty_slot(db_session, cluster, pool):
    settings = pool(1)
    build = _queued(db_session, make_accepted_user(db_session, "w@example.com").id)
    claimed = _claim_next_build(
        db_session, now=T0, settings=settings, pool_node=PoolNode(cluster, settings)
    )
    assert claimed.cache_slot == 0

    run_pass(db_session, client=cluster, settings=settings)

    db_session.refresh(build)
    assert build.status == BUILD_STATUS_FAILED
    assert _row(db_session).clean is False


def _ran(db_session, cluster, settings) -> BuildORM:
    build = _queued(db_session, make_accepted_user(db_session, f"{uuid4().hex[:6]}@e.com").id)
    run_pass(db_session, client=cluster, settings=settings)
    db_session.refresh(build)
    return build


@pytest.mark.parametrize(
    "ending, clean",
    [
        ("success", True),
        ("project-failure", True),
        ("push-error", True),
        ("no-message", False),
        ("eviction", False),
        ("gate", False),
        ("missing-job", False),
        ("deadline", False),
    ],
)
def test_only_a_container_reported_ending_leaves_the_volume_clean(
    db_session, cluster, pool, ending, clean
):
    settings = pool(1)
    build = _ran(db_session, cluster, settings)
    now = None
    if ending == "success":
        cluster.complete(build.id)
    elif ending == "project-failure":
        cluster.fail(build.id, error="npm install failed with exit status 1")
    elif ending == "push-error":
        cluster.fail(build.id, error="Building and pushing image failed with exit status 1")
    elif ending == "no-message":
        cluster.fail(build.id, error=None)
    elif ending == "eviction":
        cluster.evict(build.id, message="The node was low on resource: ephemeral-storage.")
    elif ending == "gate":
        cluster.fail_gate(build.id)
    elif ending == "missing-job":
        cluster.jobs.clear()
    elif ending == "deadline":
        now = datetime.now(UTC) + timedelta(
            seconds=settings.build_deadline_seconds + settings.build_deadline_grace_seconds + 60
        )

    run_pass(db_session, client=cluster, settings=settings, now=now)

    db_session.refresh(build)
    assert build.status in (BUILD_STATUS_SUCCEEDED, BUILD_STATUS_FAILED)
    assert _row(db_session).clean is clean


def test_a_raising_sweep_does_not_break_the_pass(db_session, cluster, pool, caplog):
    def _boom():
        raise RuntimeError("apiserver unavailable")

    cluster.list_cache_pvcs = _boom
    build = _queued(db_session, make_accepted_user(db_session, "w@example.com").id)

    with caplog.at_level(logging.ERROR):
        result = run_pass(db_session, client=cluster, settings=pool(1), sweep=True)

    assert result.claimed == [build.id]
    assert "Build cache sweep failed" in caplog.text


# ---------------------------------------------------------------------------
# The sweep
# ---------------------------------------------------------------------------


def _sweep(db_session, cluster, settings, now=T0):
    return build_cache.sweep(db_session, cluster, settings, now=now)


def _provision(cluster, *names: str) -> None:
    for name in names:
        cluster.pvcs[name] = {"manifest": {}, "deleting": False}


def _delete(db_session, deployment, status="deleted") -> None:
    deployment = db_session.get(DeploymentORM, deployment.id)
    deployment.status = status
    db_session.add(deployment)
    db_session.commit()


def _quiet(cluster) -> None:
    """Keep seeds out of a sweep test that is about something else."""
    cluster.node = None


@pytest.mark.parametrize("status", ["deleting", "deleted"])
def test_a_deleted_deployments_volume_is_reclaimed(db_session, cluster, pool, status):
    settings = pool(1)
    _quiet(cluster)
    deployment = _deployment(db_session)
    build = _start(db_session, deployment, settings)
    _end(db_session, build)
    _provision(cluster, _pvc(build))
    _delete(db_session, deployment, status)

    result = _sweep(db_session, cluster, settings)

    row = _row(db_session)
    assert result.reclaimed == [0]
    assert (row.owner_id, row.deployment_id, row.clean) == (None, None, False)
    assert row.generation != build.cache_generation
    assert cluster.deleted_pvcs == [_pvc(build)]


def test_a_reclaimed_slot_takes_its_seeded_spare_as_clean(db_session, cluster, pool):
    settings = pool(1)
    _quiet(cluster)
    deployment = _deployment(db_session)
    _end(db_session, _start(db_session, deployment, settings))
    _seed(db_session, builder=settings.builder_image)
    spare = _row(db_session).spare_generation
    _delete(db_session, deployment)

    _sweep(db_session, cluster, settings)

    row = _row(db_session)
    assert (row.generation, row.clean, row.owner_id) == (spare, True, None)
    assert row.spare_state == SPARE_PENDING


def test_a_siblings_reuse_does_not_keep_a_deleted_deployments_state(db_session, cluster, pool):
    settings = pool(1)
    _quiet(cluster)
    first = _deployment(db_session)
    built = _start(db_session, first, settings)
    _end(db_session, built)
    _end(db_session, _start(db_session, _sibling(db_session, first), settings))
    _delete(db_session, first)

    _sweep(db_session, cluster, settings)

    assert _row(db_session).generation != built.cache_generation


def test_a_busy_slot_is_reclaimed_only_once_free(db_session, cluster, pool):
    settings = pool(1)
    _quiet(cluster)
    first = _deployment(db_session)
    _end(db_session, _start(db_session, first, settings))
    running = _start(db_session, _sibling(db_session, first), settings)
    _delete(db_session, first)

    assert _sweep(db_session, cluster, settings).reclaimed == []
    _end(db_session, running)
    assert _sweep(db_session, cluster, settings).reclaimed == [0]


def test_the_keep_set_is_each_slots_current_and_spare(db_session, cluster, pool):
    settings = pool(1)
    _quiet(cluster)
    build = _start(db_session, _deployment(db_session), settings)
    row = _row(db_session)
    current, spare = _pvc(build), cache_pvc_name(0, row.spare_generation)
    _provision(cluster, current, spare, "buildkit-cache-0-g0", "buildkit-cache-7-g1")

    _sweep(db_session, cluster, settings)

    assert set(cluster.pvcs) == {current, spare}


def test_a_volume_already_being_deleted_is_left_alone(db_session, cluster, pool):
    settings = pool(1)
    _quiet(cluster)
    cluster.pvcs["buildkit-cache-0-g0"] = {"manifest": {}, "deleting": True}

    _sweep(db_session, cluster, settings)

    assert cluster.deleted_pvcs == []


def test_shrinking_retires_a_slot_once_and_deletes_its_volumes(db_session, cluster, pool):
    _quiet(cluster)
    builds = [_start(db_session, _deployment(db_session), pool(2)) for _ in range(2)]
    for build in builds:
        _end(db_session, build)
    _provision(cluster, *(_pvc(b) for b in builds))
    old = _row(db_session, 1)
    old_names = {cache_pvc_name(1, old.generation), cache_pvc_name(1, old.spare_generation)}

    first = _sweep(db_session, cluster, pool(1))
    retired = _row(db_session, 1)
    second = _sweep(db_session, cluster, pool(1))

    assert first.retired == [1] and second.retired == []
    assert _row(db_session, 1).next_generation == retired.next_generation
    assert retired.retired and retired.owner_id is None and retired.spare_state == SPARE_PENDING
    assert _pvc(builds[1]) in cluster.deleted_pvcs
    assert _pvc(builds[0]) in cluster.pvcs

    regrown = _start(db_session, _deployment(db_session), pool(2), now=T0 + timedelta(hours=1))
    regrown = _start(db_session, _deployment(db_session), pool(2), now=T0 + timedelta(hours=2))
    assert _row(db_session, 1).retired is False
    assert not {cache_pvc_name(1, _row(db_session, 1).generation)} & old_names


def test_at_pool_size_zero_the_sweep_deletes_every_pool_volume(db_session, cluster, pool):
    _quiet(cluster)
    build = _start(db_session, _deployment(db_session), pool(1))
    _end(db_session, build)
    _provision(cluster, _pvc(build), cache_pvc_name(0, _row(db_session).spare_generation))

    _sweep(db_session, cluster, pool(0))

    assert cluster.pvcs == {}
    assert _row(db_session).retired is True


def test_a_spare_seeded_by_another_builder_is_replaced(db_session, cluster, pool):
    settings = pool(1)
    _quiet(cluster)
    _start(db_session, _deployment(db_session), settings)
    _seed(db_session, builder="registry.invalid/caelus/builder:old")
    stale = cache_pvc_name(0, _row(db_session).spare_generation)
    _provision(cluster, stale)

    result = _sweep(db_session, cluster, settings)

    row = _row(db_session)
    assert result.respared == [0]
    assert row.spare_state == SPARE_PENDING
    assert stale in cluster.deleted_pvcs


def test_a_lease_between_list_and_read_deletes_nothing_in_use(db_session, cluster, pool):
    settings = pool(1)
    _quiet(cluster)
    first = _start(db_session, _deployment(db_session), settings)
    _end(db_session, first)
    _seed(db_session, builder=settings.builder_image)
    spare = cache_pvc_name(0, _row(db_session).spare_generation)
    _provision(cluster, _pvc(first), spare)
    taken: list[BuildORM] = []
    list_jobs = cluster.list_seed_jobs

    def _lease_in_between():
        taken.append(_start(db_session, _deployment(db_session), settings))
        return list_jobs()

    cluster.list_seed_jobs = _lease_in_between

    _sweep(db_session, cluster, settings)

    assert _pvc(taken[0]) == spare
    assert spare in cluster.pvcs
    assert cluster.deleted_pvcs == [_pvc(first)]


def test_a_released_pool_volume_is_reported(db_session, cluster, pool, caplog):
    _quiet(cluster)
    cluster.released = ["pvc-1234"]

    with caplog.at_level(logging.WARNING):
        _sweep(db_session, cluster, pool(1))

    assert "pvc-1234" in caplog.text
    assert cluster.released_before == T0 - build_cache.RELEASED_GRACE


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------


def _seed_jobs(cluster) -> list[str]:
    return [o.name for o in cluster.list_seed_jobs()]


def _finish_seed(cluster, name: str, *, ok: bool = True) -> None:
    cluster.jobs[name]["status"] = {"succeeded": 1} if ok else {"failed": 1}


def test_an_idle_pool_starts_one_seed_on_a_spare(db_session, cluster, pool):
    settings = pool(2)

    result = _sweep(db_session, cluster, settings)

    name = seed_job_name(0, 1)
    assert result.seeds_started == [name]
    assert _seed_jobs(cluster) == [name]
    assert cache_pvc_name(0, 1) in cluster.pvcs
    row = _row(db_session)
    assert (row.spare_state, row.spare_builder) == (SPARE_SEEDING, settings.builder_image)

    manifest = cluster.created[0]
    labels = manifest["spec"]["template"]["metadata"]["labels"]
    assert BUILD_ID_LABEL not in labels
    assert labels["app.kubernetes.io/component"] == "build-seed"
    assert _env(manifest)["CAELUS_SEED"] == "1"
    assert "CAELUS_ARTIFACT_URL" not in _env(manifest)

    assert _sweep(db_session, cluster, settings).seeds_started == []


def test_a_waiting_build_holds_seeds_back(db_session, cluster, pool):
    _queued(db_session, make_accepted_user(db_session, "w@example.com").id)

    assert _sweep(db_session, cluster, pool(1)).seeds_started == []


def test_a_disabled_pool_seeds_nothing(db_session, cluster, pool):
    assert _sweep(db_session, cluster, pool(0)).seeds_started == []
    assert cluster.created == []


def test_a_finished_seed_marks_the_spare_and_the_next_one_starts(db_session, cluster, pool):
    settings = pool(2)
    _sweep(db_session, cluster, settings)
    _finish_seed(cluster, seed_job_name(0, 1))

    result = _sweep(db_session, cluster, settings)

    assert _row(db_session, 0).spare_state == SPARE_SEEDED
    assert result.seeds_started == [seed_job_name(1, 1)]


def test_a_failed_seed_is_retried_after_an_hour_on_new_names(db_session, cluster, pool):
    settings = pool(1)
    _sweep(db_session, cluster, settings, now=T0)
    _finish_seed(cluster, seed_job_name(0, 1), ok=False)
    _sweep(db_session, cluster, settings, now=T0 + timedelta(minutes=1))
    assert _row(db_session).spare_state == SPARE_FAILED

    assert _sweep(db_session, cluster, settings, now=T0 + timedelta(minutes=30)).seeds_started == []
    result = _sweep(db_session, cluster, settings, now=T0 + timedelta(hours=2))

    row = _row(db_session)
    assert row.spare_generation != 1
    assert result.seeds_started == [seed_job_name(0, row.spare_generation)]
    assert seed_job_name(0, 1) in cluster.deleted


def test_a_seed_whose_job_never_got_created_is_repaired_then_given_up(db_session, cluster, pool):
    settings = pool(1)
    _start(db_session, _deployment(db_session), settings)
    row = _row(db_session)
    row.spare_state, row.spare_attempted_at = SPARE_SEEDING, T0.replace(tzinfo=None)
    db_session.add(row)
    db_session.commit()
    db_session.exec(select(BuildORM)).one().transition_to(BUILD_STATUS_FAILED)
    db_session.commit()

    _sweep(db_session, cluster, settings, now=T0 + timedelta(minutes=1))
    assert _seed_jobs(cluster) == [seed_job_name(0, 1)]

    cluster.jobs.clear()
    _sweep(db_session, cluster, settings, now=T0 + timedelta(minutes=10))
    assert _row(db_session).spare_state == SPARE_FAILED


def test_a_seeding_spare_of_a_retired_slot_loses_its_job_and_volume(db_session, cluster, pool):
    _sweep(db_session, cluster, pool(1))
    seeding = seed_job_name(0, 1)
    assert seeding in cluster.jobs

    _sweep(db_session, cluster, pool(0))

    assert seeding in cluster.deleted
    assert cache_pvc_name(0, 1) in cluster.deleted_pvcs


# ---------------------------------------------------------------------------
# No name ever reaches two owners
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(4))
def test_random_histories_never_share_a_volume_between_owners(db_session, cluster, settings, seed):
    rnd = random.Random(seed)
    owners = [_deployment(db_session) for _ in range(3)]
    deployments = owners + [_sibling(db_session, d) for d in owners]
    named_owner: dict[str, set[int]] = {}
    seeded_names: set[str] = set()
    running: list[BuildORM] = []
    size = 2
    now = T0

    def keep() -> set[str]:
        current = {r.slot: r for r in db_session.exec(select(BuildCacheVolumeORM)).all()}
        return {
            cache_pvc_name(r.slot, g)
            for r in current.values()
            if r.slot < size and not r.retired
            for g in (r.generation, r.spare_generation)
        }

    for _ in range(120):
        now += timedelta(minutes=1)
        op = rnd.choice(["build", "build", "finish", "finish", "sweep", "seed", "delete", "resize"])
        current_settings = settings.model_copy(update={"build_cache_volumes": size})
        if op == "build":
            deployment = rnd.choice(deployments)
            if db_session.get(DeploymentORM, deployment.id).status != "ready":
                continue
            build = _start(
                db_session, deployment, current_settings,
                no_cache=rnd.random() < 0.1, now=now,
            )
            if build.cache_slot is not None:
                name = _pvc(build)
                if name not in cluster.pvcs:
                    _provision(cluster, name)
                named_owner.setdefault(name, set()).add(deployment.user_id)
                assert name not in seeded_names or len(named_owner[name]) == 1
                running.append(build)
        elif op == "finish" and running:
            build = running.pop(rnd.randrange(len(running)))
            _end(db_session, build, clean=rnd.random() < 0.8)
        elif op == "sweep":
            build_cache.sweep(db_session, cluster, current_settings, now=now)
        elif op == "seed":
            for name in _seed_jobs(cluster):
                if not cluster.jobs[name]["status"]:
                    _finish_seed(cluster, name)
                    pvc = cache_pvc_name(*map(int, name.removeprefix("caelus-seed-").split("-g")))
                    assert pvc not in named_owner, "a seed wrote into a tenant's volume"
                    seeded_names.add(pvc)
        elif op == "delete":
            deployment = rnd.choice(deployments)
            _delete(db_session, deployment)
        elif op == "resize":
            size = rnd.choice([0, 1, 2, 3])

        assert not (keep() & set(cluster.deleted_pvcs)), "a deleted volume's name came back"

    assert all(len(o) == 1 for o in named_owner.values())


# ---------------------------------------------------------------------------
# Manifests and the seed capability
# ---------------------------------------------------------------------------


def test_the_seed_capability_only_reads_the_mirrored_repositories(settings, signing_key):
    import jwt

    manifest = build_jobs.seed_job_manifest(slot=0, generation=5, settings=settings)
    claims = jwt.decode(
        _env(manifest)["CAELUS_REGISTRY_TOKEN"], signing_key.public_key(), algorithms=["ES256"],
        audience=settings.registry_host, issuer=settings.registry_token_issuer,
    )

    assert claims["sub"] == "seed:caelus-seed-0-g5"
    assert {e["name"] for e in claims["access"]} == set(build_jobs.MIRRORED_REPOSITORIES)
    assert all(e["actions"] == ["pull"] for e in claims["access"])
    assert claims["exp"] - claims["iat"] == (
        settings.build_seed_deadline_seconds + build_jobs.CAPABILITY_MARGIN_SECONDS
    )


def test_the_seed_job_mounts_its_spare_and_runs_like_a_build(settings):
    manifest = build_jobs.seed_job_manifest(slot=1, generation=4, settings=settings)
    pod = manifest["spec"]["template"]["spec"]

    assert manifest["metadata"]["name"] == "caelus-seed-1-g4"
    assert manifest["metadata"]["labels"][build_jobs.CACHE_SLOT_LABEL] == "1"
    assert manifest["spec"]["activeDeadlineSeconds"] == settings.build_seed_deadline_seconds
    assert _buildkit_volume(manifest) == {
        "name": "buildkit", "persistentVolumeClaim": {"claimName": "buildkit-cache-1-g4"}
    }
    assert pod["initContainers"][0]["name"] == "caelus-egress-gate"
    assert pod["containers"][0]["resources"]["requests"]["cpu"] == build_jobs.SEED_CPU_REQUEST
    env = _env(manifest)
    assert not {"CAELUS_ARTIFACT_URL", "CAELUS_USER_ID", "CAELUS_BUILD_ID"} & set(env)


def test_the_gc_sizes_reach_a_pooled_build(settings):
    sized = settings.model_copy(
        update={"build_cache_max_used": 7, "build_cache_reserved": 3, "build_cache_min_free": 11}
    )
    env = _env(
        build_jobs.build_job_manifest(
            build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=sized,
            cache_pvc="buildkit-cache-0-g2",
        )
    )

    assert (
        env["CAELUS_BUILDKIT_GC"], env["CAELUS_BUILDKIT_MAX_USED"],
        env["CAELUS_BUILDKIT_RESERVED"], env["CAELUS_BUILDKIT_MIN_FREE"],
    ) == ("1", "7", "3", "11")


def test_a_throwaway_build_gets_no_gc_settings(settings):
    env = _env(
        build_jobs.build_job_manifest(
            build_id=uuid4(), user_id=7, artifact_url="https://x/y", settings=settings
        )
    )
    assert "CAELUS_BUILDKIT_GC" not in env


def test_a_pool_volume_is_provisioned_on_the_pool_node(settings):
    manifest = build_jobs.cache_pvc_manifest(slot=2, generation=9, node="n1", settings=settings)

    assert manifest["metadata"]["name"] == "buildkit-cache-2-g9"
    assert manifest["metadata"]["namespace"] == settings.builds_namespace
    assert manifest["metadata"]["labels"][build_jobs.CACHE_SLOT_LABEL] == "2"
    assert manifest["metadata"]["annotations"] == {"volume.kubernetes.io/selected-node": "n1"}
    assert manifest["spec"]["storageClassName"] == settings.build_cache_storage_class
    assert manifest["spec"]["accessModes"] == ["ReadWriteOnce"]
