# Tasks

## 1. Registry cache out of the builder and the capability

- [x] 1.1 `products/custom/builder/build.py`: remove `--import-cache`/`--export-cache` and `cache_image_ref` from `_publish_args` and both frontend paths; keep the per-owner `cache-key` build-arg with its comment rewritten for per-owner volumes. Verify: `api/tests/test_builder_script.py` asserts no `--import-cache`/`--export-cache` in either frontend's argv and still asserts the `cache-key`.
- [x] 1.2 `api/app/services/build_jobs.py`: `build_access` grants only the owner's image repository plus mirrored pulls. Verify: a test asserts no `cache/` repository in the minted capability's access.
- [x] 1.3 Builder README and `tf/app/namespace.tf` builds-namespace comment: describe state as persisted per owner on pool volumes (no "per-build pod lifetime" claim). Verify: reading both files; no mention of a registry layer cache remains (`grep -rn "cache/" products/custom/builder api/app` is empty).

## 2. Data model

- [x] 2.1 `BuildCacheVolumeORM` (`api/app/models/build_cache.py`) with the D1 columns (including `next_generation` and `retired`); `BuildORM` gains `cache_slot`, `cache_generation`, `no_cache`; Alembic migration with the partial unique index on `build(cache_slot) WHERE status = 'running'` and an index on `build(cache_slot, cache_generation)`. Verify: migration upgrade/downgrade test in the style of `test_migration_build_usage.py`, plus a test that two `running` builds on one slot violate the index.
- [x] 2.2 Settings in `api/app/config.py`: `build_cache_volumes` (0), `build_cache_storage_class` (`local-path`), `build_cache_max_used`/`_reserved`/`_min_free`, `build_seed_deadline_seconds` (600). Verify: config test for defaults and env overrides.

## 3. Leasing

- [x] 3.1 `api/app/services/build_cache.py`: `lease(session, build, settings)` implementing D2 steps 2–6 (row creation, un-retiring, free-slot selection order, reuse-vs-advance, spare consumption), with every new name drawn from `next_generation`; pure database work in the caller's transaction. Verify: unit tests covering own-deployment preference, no-tenant-state before LRU, LRU among used, the two-projects-one-owner case, other-owner advance, dirty advance, seeded vs unseeded spare, `no_cache` on owned and on unowned-clean volumes, all slots busy → no lease, pool size 0 → no lease; and a property-style test that drives random sequences of leases, finishes, seeds, deletions and pool resizes and asserts no PVC name is ever assigned to two different owners or reused after leaving the keep-set (the reviewer's A→seed→B→C trace as a fixed case).
- [x] 3.2 Restructure `_claim_next_build` so claim, lease and `running` commit once (today it commits the claim by itself); `_start_build`, after commit, ensure the PVC (labels, `selected-node` from the build pool's node, storage class) before creating the Job; no build-pool node → no lease. Verify: worker tests with the fake client: PVC ensured before the Job, ensure is a no-op when it exists, a crash after commit and before the PVC leaves a `running` build without a Job that fails as today with its slot dirty.
- [x] 3.3 `build_job_manifest(cache_pvc=...)`: PVC instead of emptyDir for the BuildKit state, `CAELUS_BUILDKIT_GC=1` and the GC sizes in env; unchanged manifest when `cache_pvc` is None. Verify: manifest tests for both shapes.
- [x] 3.4 `KubectlBuildJobClient`: `ensure_pvc`, `list_cache_pvcs` (by label, with deletion state), `delete_pvc` (`--wait=false`), `list_released_cache_pvs` (`claimRef.namespace` = own builds namespace, claim name prefix `buildkit-cache-`), plus the fake client's equivalents. Verify: client tests against recorded kubectl argv, as the existing client tests do.

## 4. Clean marking

- [x] 4.1 `_finish` sets `clean = true` on the slot only when the outcome came from the container's termination message (any message, including `error`), guarded by `generation = build.cache_generation`. Verify: worker tests: success → clean; project failure and push error with a termination message → clean; deadline, eviction, egress-gate failure, missing Job and absent message → dirty; a late finish against an advanced slot changes nothing.

## 5. Sweep

- [x] 5.1 `sweep(session, client, settings)` with D4's database step (deleted-deployment reclamation including sibling reuse, one-time `retired` reset of slots ≥ pool size with fresh current and spare names, builder-mismatch spare replacement), then list → keep-set → delete, skipping deleting objects; log a warning per filtered `Released`/`Failed` cache PV. Verify: tests for each database rule; keep-set includes current and spare; listed-before-read race (a lease committed between list and read deletes nothing in use); shrinking the pool deletes the removed slots' PVCs and retiring is idempotent across passes; regrowing gives the slot unprovisioned names; at pool size 0 the sweep still runs and deletes every pool PVC; already-deleting PVCs are not re-deleted.
- [x] 5.2 `run_pass` runs the sweep every 60 s (monotonic timer), never letting a sweep error break the build loop. Verify: worker test that a raising sweep is logged and the pass continues.

## 6. Seeds

- [x] 6.1 `build.py` seed mode (`CAELUS_SEED=1`): no artifact, build an embedded static site through the Railpack frontend without `--output`, resolve the Dockerfile frontend, prune to the GC policy. Embed the seed site in the builder image. Verify: builder-script tests for the seed argv (no `--output`, no push, no artifact env read).
- [x] 6.2 `build.py` GC: `write_buildkitd_config` adds the `[worker.oci]` GC policy to the existing `buildkitd.toml` when `CAELUS_BUILDKIT_GC=1`, and a best-effort `buildctl prune --keep-storage/--keep-storage-min/--free-storage` (MB) with a 60 s timeout runs after every pooled build, before writing the termination message. Verify: tests for the generated config (mirror config intact), the prune argv, and that a failing or timing-out prune still reports the build's own outcome.
- [x] 6.3 `seed_access()` and `seed_capability()` (mirrored repositories, `pull` only, seed deadline + margin); `seed_job_manifest(slot, generation)` labeled `app.kubernetes.io/component=build-seed` plus the slot label and **no** `caelus.dev/build-id`, with the egress gate, low CPU request, `CAELUS_SEED=1`. Verify: tests that the seed capability names no owner repository and no push, that the manifest carries no artifact URL and no build-id label.
- [x] 6.4 Seed scheduling in the sweep (D5), only at pool size > 0: start only when no build is queued or running and none is seeding; a `failed` spare older than 1 h first gets a fresh `spare_generation`; mark `seeding` and commit, then ensure the PVC and Job; finished Job → `seeded` with `spare_builder` / `failed`; Job absent within 5 min of `spare_attempted_at` → ensure it, absent later → `failed`. Verify: tests for idle gating, one-at-a-time, crash between commit and Job creation repaired on the next pass, a retry using a new PVC and Job name, failure backoff, no seeding at pool size 0, and a consumed or replaced seeding spare getting its Job and PVC swept.
- [x] 6.5 Bump the builder `VERSION`; publish the image under the new tag (never overwriting an existing one); point `tf/app/variables.tf` `builder_image` at it. Verify: `docker pull` of the new tag succeeds.

## 7. `--no-cache`

- [x] 7.1 API: `BuildCreate.no_cache: bool = False`, stored on the build and returned in `BuildRead`. Verify: `test_builds.py` cases for default false, explicit true, and extra fields still rejected.
- [x] 7.2 CLI: `freepod deploy --no-cache`, passed into build creation; usage error together with `--no-build`; client version bump. Verify: `cli/tests/test_deploy.py` cases for both, and that the request body omits `no_cache` when the flag is absent.
- [x] 7.3 Docs: `ui/docs/developers/cli-reference.md` and `deployments-and-releases.md` document `--no-cache` and what the build cache keeps between builds. Verify: the docs site builds.

## 8. Terraform

- [x] 8.1 `tf/app` variables and configmap entries for the pool size (default 0), storage class and GC sizes (the worker's ClusterRole in `tf/app/caelus/rbac-api.tf` is a wildcard and already covers PVCs, PVs and nodes). Verify: `terraform validate` and a dev `terraform plan` that only adds the config keys.

## 9. Integration on dev

- [x] 9.1 Full `api/` pytest green (`-n 8`) and CLI tests green before any push.
- [x] 9.2 Dev with a small pool: deploy a one-page static site first-time (seeded spare), unchanged and content-change, and record the timings; build a second project by the same owner alternately and confirm neither evicts the other; measure prune time; confirm buildkitd under gVisor reads the volume filesystem's real free space (statfs through the gofer) by filling the disk to just above `minFreeSpace` and seeing GC react.
- [x] 9.3 Dev fault checks: kill the worker after the lease commit, delete a pool PVC by hand, delete a deployment with a warm volume, shrink the pool to 1 and back, set it to 0 and confirm every pool PVC is deleted; after each, `kubectl get pvc -l caelus.dev/build-cache-slot` converges to exactly current + spare per slot within two sweeps.
- [x] 9.4 Confirm a build on a pool volume cannot read another owner's state: a dev build by a second user on a slot last held by the first gets a new generation (PVC name changes) and an empty `/home/user/.local/share/buildkit` apart from seed content.

## Workflow follow-up

- Enable on prod after dev runs clean.
- Remove the `cache` repositories from both environments' registry storage; the daily GC reclaims the blobs.
- Release the CLI with `--no-cache` only after the API is live on prod (`BuildCreate` forbids unknown fields).
- Suggest a Freepod News post on faster builds once prod is enabled.
- Archive the change and sync specs.
