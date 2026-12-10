# Design

## Context

See proposal.md for the motivation and the measurements.

- The build worker (`api/app/build_worker.py`) is one process with one loop. Today
  `_claim_next_build` claims a queued build with `FOR UPDATE SKIP LOCKED`, marks it
  `running` and commits. `_start_build` then creates the Job and records its name. A
  `running` build with no Job name is recoverable as a failure. The in-flight limit is
  `build_max_in_flight`. Jobs have `backoffLimit: 0` and `ttlSecondsAfterFinished: 3600`.
- The build pod runs rootless BuildKit through `buildctl-daemonless.sh` under gVisor. Its
  state lives at `/home/user/.local/share/buildkit`, on an emptyDir with `sizeLimit` 6Gi.
  That limit is the per-build disk bound today: a build that exceeds it is evicted, and
  nothing else is. The daemon runs with `--oci-worker-no-process-sandbox`, so a RUN step
  can reach the daemon's state. Whatever is on the state volume is readable by the
  tenant's own build code. That is why a volume must never pass between owners.
- Railpack's frontend, builder and runtime images are the same for every Railpack build.
  Node, Python and static plans all resolve `railpack-builder` and `railpack-runtime` at
  the same tag. Unpacking them is ~50 s of every build today.
- `local-path` volumes are host directories. The provisioner enforces no quota, and a
  PVC doesn't count toward a pod's ephemeral-storage limit.
- With `WaitForFirstConsumer`, a PVC carrying `volume.kubernetes.io/selected-node` is
  provisioned without a pod. Measured: Bound in ~3 s. A pod on a pre-provisioned PVC is
  Ready in 0.7 s; on a not-yet-provisioned one, 4.8 s.
- Kubernetes holds a PVC's deletion (`pvc-protection`) while any pod that mounts it
  exists, including the `Succeeded` pod of a finished Job. Measured: a deleted PVC
  stayed `Terminating` until the finished build pods that mounted it were deleted.
  Build Jobs live for an hour after finishing (`ttlSecondsAfterFinished`).
- `BuildCreate` is `extra="forbid"`. Deployment rows are never hard-deleted.

## Goals / Non-Goals

**Goals:**
- The database is the single source of truth. Every cluster object is named from it,
  created idempotently, and deleted only by a sweep that compares the cluster against it.
- No distributed transaction, no cleanup step that has to run "after" anything, and no
  state a crash can leave ambiguous.
- No change to the build worker's existing recovery semantics for builds.

**Non-Goals:**
- A hard size cap per volume. local-path can't enforce one, and GC bounds each volume
  between builds. The storage class is a setting, so a class that enforces quotas can
  replace local-path later without a design change.
- Ceph RBD for the pool now. It was measured at +5 s attach and +4 s per build.
- Seeding language runtimes or dependencies. Those are project-specific.
- Spreading the pool over several nodes. All pool volumes live on one build-pool node
  (see D7 and Risks).

## Decisions

### D1. One row per slot; names drawn from a per-slot high-water mark

New table `build_cache_volume`:

| column | meaning |
|---|---|
| `slot` (PK) | 0 … pool size − 1 |
| `next_generation` | the next unused generation number for this slot |
| `generation` | the current volume, PVC `buildkit-cache-{slot}-g{generation}` |
| `spare_generation` | the spare volume |
| `owner_id` (null) | owner whose state the current volume holds; null means no tenant state |
| `deployment_id` (null) | deployment of the last build on the current volume |
| `last_used_at` | LRU key |
| `clean` | the current volume may be reused (D3) |
| `retired` | the slot is at or above the pool size and has been reset (D4) |
| `spare_state` | `pending` · `seeding` · `seeded` · `failed` |
| `spare_builder` | builder image the spare was seeded by |
| `spare_attempted_at` | when the spare's seed was last started |

**Every new name, current or spare, is `next_generation`, which is then incremented.**
That is the only way a generation is minted, so a PVC name is never reused for different
content. Replacing a volume always means a fresh number. The old name falls out of the
keep-set, and the sweep removes it. "Fresh" below always means "drawn from
`next_generation`".

The `build` table gains `cache_slot`, `cache_generation` (both nullable) and `no_cache`
(bool, default false). A partial unique index on `build(cache_slot) WHERE status =
'running'` lets the database itself enforce one build per slot.

*Alternatives considered:*
- A free-standing lease table with release steps. Rejected: a lease derived from
  `build.status = 'running'` can't be leaked. The build's own terminal transition
  releases it, and the existing deadline backstop bounds how long a build stays
  `running`.
- Deriving the spare's number from the current one (`generation + 1`). Rejected: once a
  build skips an unseeded spare, the arithmetic collides with a name that already holds
  a tenant's state.

### D2. Claim and lease commit together

`_claim_next_build` is restructured so that the claim and the lease are one
transaction, committed once:

1. Claim the queued build (`FOR UPDATE SKIP LOCKED`), as today.
2. If the pool size is 0, or no build-pool node exists (D7), skip to step 7 with no slot.
   Otherwise lock every slot row below the pool size (`FOR UPDATE`). Missing rows are
   created first with `INSERT … ON CONFLICT DO NOTHING`, as:
   - `next_generation = 2`, `generation = 0`, `spare_generation = 1`;
   - `owner_id = null`, `clean = false`, `retired = false`, `spare_state = 'pending'`.

   Generation 0 is never provisioned. `clean = false` makes the first lease advance to
   the spare.

   A locked row that is `retired` (the pool grew back over it) gets `retired = false`.
   The sweep has already given it two fresh, unprovisioned names.
3. Free slots are those with no `running` build on them.
4. Choose a slot, in this order:
   1. the free slot whose `deployment_id` is the build's deployment;
   2. else a free slot with `owner_id IS NULL`, which holds no tenant state;
   3. else the free slot with the oldest `last_used_at`;
   4. if none is free, no slot. The build runs on the emptyDir, as today.
5. **Reuse** the current volume iff it is `clean`, and either `owner_id IS NULL` or
   (`owner_id` is the build's owner and the build isn't `no_cache`). Otherwise
   **advance**:
   - if `spare_state = 'seeded'`: `generation := spare_generation`, and the slot gets a
     fresh spare (`pending`);
   - otherwise: `generation := fresh`, and the existing spare is left as it is (it may
     still be seeding).
6. On the slot, set `owner_id`, `deployment_id`, `last_used_at = now`, `clean = false`.
   On the build, set `cache_slot` and `cache_generation`.
7. Mark the build `running`. Commit.

After the commit, and idempotent:
1. ensure the PVC exists (create it if absent; a PVC with that name is by construction
   the right one, because names are never reused);
2. create the Job mounting it;
3. record the Job's name.

Setting `clean = false` at lease time is the crash-safety pivot. Only a clean finish
sets it back (D3), so any ending the worker didn't observe properly leaves the slot
dirty, and the next lease advances.

*Alternative considered:* preferring the owner's other deployment's volume over the
oldest. Rejected: that evicts the owner's own warm project, and with seeded spares the
oldest volume gives nearly the same head start.

### D3. Only a container-reported outcome marks a volume clean

In `_finish`, when the outcome comes from the build container's termination message,
set `clean = true` on the slot row `WHERE slot = build.cache_slot AND generation =
build.cache_generation`. The generation guard makes a late finish of an old lease a
no-op.

This holds for **any** termination message, including an `error` from a failed push or
another infrastructure step. The container exited by itself, so buildkitd shut down
cleanly (`buildctl-daemonless.sh` traps EXIT and waits for it), and whatever the state
holds is the same owner's own work. If an owner's state is bad in a way that keeps
breaking their builds, `--no-cache` is the escape hatch.

Every other ending leaves `clean = false`:
- eviction, the deadline, a missing Job, or no termination message;
- an egress-gate failure. The volume is untouched then, so this needlessly loses a warm
  cache, but it's harmless.

In those cases buildkitd may have died mid-write, or its pod may still be terminating.
A fresh generation sidesteps both: the old PVC's deletion waits for the old pod, and the
new build never mounts it.

Once a pool build's outcome is recorded from a complete or failed Job, the worker deletes
that Job. The outcome, log and usage are in the database by then, and the finished pod
would otherwise hold its volume against deletion for the Job's whole TTL. A pod that is
still terminating keeps the volume until it stops. Builds on an emptyDir keep their Jobs
for the TTL as before.

A slot's current PVC that is already being deleted when a build starts (removed by hand)
can't be mounted. The worker moves that build to the slot's next volume, the seeded spare
if there is one, rather than failing it. A current PVC that no longer exists at all is
created again, empty.

### D4. The sweep is the only deleter, and keeps running at pool size 0

Every pool PVC and seed Job is labeled `caelus.dev/build-cache-slot=<slot>` and
`app.kubernetes.io/managed-by=caelus`. The sweep runs in the build worker every 60 s,
**whatever the pool size**. Size 0 stops leasing and seeding, not the sweep. That is what
makes rollback clean up after itself.

1. **Database step** (one transaction, slot rows locked):
   - **Deleted deployments.** For a free slot whose current volume a build of a
     `deleting` or `deleted` deployment ran on (matching `build.cache_slot` and
     `cache_generation`), advance the slot with `owner_id = null` and
     `deployment_id = null`:
     - if the spare is seeded, it becomes current with `clean = true`, and the slot gets
       a fresh spare;
     - otherwise the current volume becomes fresh with `clean = false`, so the next lease
       takes the spare once it is seeded.
   - **Retired slots.** For each slot at or above the pool size that isn't yet `retired`:
     - fresh `generation` and fresh `spare_generation`;
     - `owner_id = null`, `deployment_id = null`, `clean = false`;
     - `spare_state = 'pending'`, `retired = true`.

     The `retired` flag makes this idempotent: it happens once per shrink, not every 60 s.
     When the pool grows back, leasing clears `retired`, and the slot starts from two
     unprovisioned names.
   - **Stale spares.** A `seeded` spare whose `spare_builder` isn't the current
     `builder_image` gets a fresh `spare_generation` and goes back to `pending`.
2. **List** the labeled PVCs and seed Jobs in the builds namespace.
3. **Read** the keep-set. For each non-retired slot below the pool size:
   - its `generation` and `spare_generation` PVCs;
   - while its spare is `seeding`, its seed Job.
4. **Delete** every listed object not in the keep-set and not already deleting, with
   `--wait=false`.

Listing before reading makes the race safe. Names are strictly monotonic (D1), so a
lease committing in between can only make current a name that was already in the
keep-set (the spare), or one whose PVC didn't exist when the list was taken. Neither is
deleted.

The sweep also logs a warning for any PV of the build cache storage class whose
`claimRef.namespace` is this environment's builds namespace and whose claim name starts
with `buildkit-cache-`, and which has been in `Released` or `Failed` for 10 minutes
(by its `lastPhaseTransitionTime`; a PV without one is reported at once). A freshly
released PV is still being cleaned by the provisioner. One that stays means the
provisioner failed to remove a directory, the one leak the database can't see. Other
local-path PVs and the other environment's pool are not this sweep's concern.

### D5. Seeds

**What a seed is.** A Job running the current builder image with `CAELUS_SEED=1`, on
the slot's spare PVC. In seed mode, `build.py` downloads no artifact and reads no tenant
input. It:
- builds a fixed static site embedded in the builder image through the Railpack
  frontend, with no `--output`, so the results stay in the state and nothing is pushed;
- resolves the pinned Dockerfile frontend;
- prunes the state to the GC policy.

**Its authorization and pod.**
- Its capability gives read-only access to the mirrored repositories, per the new
  registry-authorization requirement.
- Its pod is labeled `app.kubernetes.io/component=build-seed` and the slot label, and
  **not** `caelus.dev/build-id`, so the build read helpers that select by that label
  never see it.
- The builds NetworkPolicy selects every pod in the namespace, and the egress gate runs
  as for builds.
- The pod requests little CPU and has its own deadline, `build_seed_deadline_seconds`
  (default 600).

**Seed Job name:** `caelus-seed-{slot}-g{spare_generation}`. A retry always takes a
fresh `spare_generation`, so a Job name or PVC is never used for a second attempt. The
retried spare never sees a half-written PVC or a finished Job left over from the
failed attempt.

**Seed scheduling,** done in the sweep after the delete step, only while the pool size
is above 0:
- **Start a seed** only if no build is `queued` or `running` and no spare is `seeding`.
  Pick a non-retired slot whose spare is `pending`. A spare that is `failed` with
  `spare_attempted_at` older than 1 h is first given a fresh `spare_generation` and set
  `pending`.
- **Starting it:** set `seeding` and `spare_attempted_at = now`, commit, then ensure the
  PVC (with `selected-node`) and the Job.
- **A `seeding` spare is advanced on later passes:**
  - Job finished successfully → `seeded`, recording `spare_builder`;
  - Job finished unsuccessfully → `failed`;
  - Job absent within 5 min of `spare_attempted_at` → ensure it. This repairs a crash
    between the commit and the Job's creation;
  - Job absent after that → `failed`. The Job's 1 h TTL is far longer than the 60 s
    sweep, so a finished seed is always observed before it disappears.
- A spare consumed or replaced while seeding drops out of the keep-set, so its Job and
  PVC are swept. pvc-protection holds the PVC until the seed pod stops.

*Alternative considered:* copying a golden volume. Rejected: local-path has no cloning,
a byte copy of BuildKit state still has to be a valid metadata database, and the seed
build is what makes it one.

### D6. The build manifest and the builder

**The Job manifest.** `build_job_manifest` takes an optional `cache_pvc`.
- When set, the BuildKit state mount is that PVC instead of the emptyDir, and the env
  carries `CAELUS_BUILDKIT_GC=1` and the GC sizes.
- The ephemeral-storage limit stays for everything else, and the emptyDir fallback keeps
  its 6Gi `sizeLimit`.

**The builder.** `build.py`:
- drops `--import-cache`/`--export-cache` and the `cache_image_ref` that fed them;
- with `CAELUS_BUILDKIT_GC=1`, has `write_buildkitd_config` add a `[worker.oci]` GC policy
  (`gc = true`, plus `reservedSpace`, `maxUsedSpace` and `minFreeSpace`) to the
  `buildkitd.toml` it already writes for the mirror config. There is no second file;
- after the build, runs `buildctl prune --keep-storage <max> --keep-storage-min
  <reserved> --free-storage <min free>` (in MB, the flags buildctl v0.35 takes). It is
  capped at 60 s, and a failure is ignored. It runs before the termination message is
  written. A daemonless daemon exits right after the build, so its periodic GC can't be
  relied on to run.

**What stays.** The per-owner `cache-key` for Railpack's mount caches stays. It's still
the boundary between owners' mount caches, now on a per-owner volume rather than in the
registry.

**The capability.** `build_access` drops `cache/<owner>`. A new `seed_access()` names
the mirrored repositories with `pull` only.

### D7. Storage class, settings and node placement

**Storage.** Pool PVCs use the storage class `CAELUS_BUILD_CACHE_STORAGE_CLASS`
(default `local-path`), `ReadWriteOnce`. Each environment's pool lives in its own builds
namespace, which is part of every PVC's identity and of the sweep's filter.

**Settings:**
- `CAELUS_BUILD_CACHE_VOLUMES` (int, default 0) is the pool size. The tf default is 0;
  each environment sets its own.
- GC sizes: `…_MAX_USED` (6GB), `…_RESERVED` (2GB), `…_MIN_FREE` (10GB). They apply to
  the filesystem the storage class writes to. `…_MIN_FREE` must sit above the free
  space at which the node's kubelet starts reclaiming that filesystem, so BuildKit gives
  space back before kubelet acts.

**Node placement.** `selected-node` is the build pool's node: the Ready, schedulable
node labeled `caelus.dev/node-pool=<build_node_pool>`, oldest first. With no such node,
the worker leases nothing and builds run on the emptyDir. The PV's node affinity then
pins every build that mounts it to that node.

### D8. `--no-cache`

- **API:** `BuildCreate` gains `no_cache: bool = False`, and `BuildORM.no_cache` stores
  it.
- **Lease:** a `no_cache` build never reuses a volume that holds tenant state (D2 step
  5). It runs either on a fresh or seeded volume, or on a current volume that holds no
  tenant state.
- **CLI:** `freepod deploy --no-cache`, refused together with `--no-build`.

### D9. Removing the registry cache

The builder image no longer touches the cache. It ships in the same release as the API
whose `builder_image` points at it and whose capability no longer names the cache. After
rollout, the `cache` repositories are removed from each environment's registry storage,
and the daily GC reclaims the blobs. The registry prune never touched `cache/`, and
still doesn't.

`tenant-image-registry` replaces "Repository paths are derived by the platform" with
"Image repository paths are derived by the platform" (REMOVED + ADDED). A MODIFIED
requirement can't drop its "Cache is a separate repository from images" scenario, so
removing that scenario takes the pair.

## Risks / Trade-offs

- **A build that misses its volume is fully cold for its own dependencies.** → Seeded
  spares remove the base-image part, and the pool size is cheap to raise.
- **A pool volume has no size limit while a build runs.** local-path enforces no
  quota, and BuildKit's GC acts between builds, not during one. This is accepted. →
  - The post-build prune shrinks a volume as soon as its build ends, whatever the
    outcome.
  - A build killed outright leaves its slot dirty, and the sweep deletes the volume.
  - The emptyDir fallback keeps its 6Gi bound.
  - The storage class is a setting, so a class that enforces quotas can replace
    local-path without a design change.
- **All pool volumes are on one node.** If the node is down, pool builds can't schedule.
  → They sit Pending until the deadline fails them. The operator sets the pool size to
  0, which sends builds back to the emptyDir right away, and the sweep cleans up once
  the node returns.
- **Prune time and the GC's view of free space are unmeasured under gVisor.** It is
  unknown whether buildkitd's statfs through the gofer reports the volume's filesystem's
  real free space. → Prune is bounded at 60 s and best-effort. Both are checked on dev before
  prod is enabled (task 9.2).
- **A seed and a build briefly overlap when a build arrives mid-seed.** → The seed only
  starts when idle, requests little CPU, and has a 600 s deadline. The build never waits
  for it.
- **A PVC deleted by hand while terminating, then needed under the same name.** →
  Ensure fails, and the build fails as an infrastructure error with its slot dirty. The
  next build advances. Only manual intervention can cause this.
- **A newer CLI sending `no_cache` to an older API gets 422** (`extra="forbid"`). → The
  CLI release that adds the flag ships only after the API is live in prod.

## Migration Plan

1. Merge the release with the builder image bump, API, migration and tf variables. The
   pool size stays 0 everywhere, so builds only lose the registry cache.
2. On dev: enable a small pool. Measure:
   - cold, reclaimed-with-seed and warm builds;
   - prune time, and GC free-space accounting.

   Kill the worker mid-lease and mid-seed to check that the sweep converges.
3. On prod: enable the pool.
4. Remove the `cache` repositories from both registries' storage; GC reclaims them.
5. Release the CLI with `--no-cache` and the docs.

**Rollback:** set the pool size to 0. Builds return to the emptyDir at once, the sweep
retires every slot and deletes every pool volume. The registry cache isn't coming back;
with the pool at 0, builds are as cold as with an empty registry cache.

## Open Questions

- Whether "PV `Released`/`Failed`" should become a Prometheus alert or stay a worker warning in Loki. Either way, the detection lives in the sweep.
- The final GC sizes, after observing real volume sizes on dev and prod.
