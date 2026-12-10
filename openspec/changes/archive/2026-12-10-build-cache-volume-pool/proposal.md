# Proposal

## Why

Every build starts from an empty BuildKit state, because that state lives in a per-build
emptyDir. Under the gVisor sandbox that is ruinous: unpacking Railpack's builder image
(~1.5 GB, ~38k files) takes ~50 s on every build, cached or not. Exporting the per-owner
registry layer cache adds ~30 s for each layer that changed, because the overlay differ
fails under gVisor and BuildKit falls back to walking the whole lower tree. A one-file
static site takes 93–163 s to deploy, and almost none of that is the tenant's own work.

The registry cache doesn't rescue it. A cache hit is only a result: BuildKit still has to
unpack the parent chain to checksum COPY sources, so the cache saved 3–7 s on a static site
and cost 30–60 s to export. Measured on the same sandbox, BuildKit state kept on a volume
between builds brought the same build to 9 s changed and 2 s unchanged.

## What Changes

- Builds keep their BuildKit state on a **pool of node-local volumes** instead of an
  emptyDir. A build is given the volume its deployment last used if that volume is free,
  otherwise an unused volume, otherwise the least recently used one.
- A volume **never passes between owners**. When the volume chosen last held another
  owner's state, the build gets a freshly provisioned volume in that slot instead, and
  the old one is deleted outside the sandbox.
- Fresh volumes are **pre-provisioned and pre-seeded**: each slot keeps a spare that a
  platform-run seed build has filled with Railpack's frontend, builder and runtime images.
  These are public images only, never tenant code. Even a deployment's first build skips
  the base-image unpack.
- Leasing is **crash-safe without a cross-system transaction**: the database records the
  decision, every cluster operation is idempotent and named from database state, a
  volume is trusted only after a build on it ended cleanly, and a periodic sweep is the
  only thing that deletes volumes.
- BuildKit garbage collection bounds each volume's size between builds. The pool uses
  node-local storage, which enforces no quota.
- A deleted deployment's volume is reclaimed, so its sources don't outlive it on the node.
- **BREAKING (platform-internal)**: the per-owner registry layer cache is removed. Builds
  no longer import or export `cache/<owner>`, and the build capability no longer names a
  cache repository. Existing cache repositories are deleted.
- `freepod deploy --no-cache` builds on a fresh volume, as an escape hatch for a cache the
  owner's own builds left in a bad state.
- A pool size of `0` keeps today's emptyDir behavior. It's both the rollout switch and the
  fallback.

## Capabilities

### New Capabilities
- `build-cache-volumes`: the pool of persistent BuildKit state volumes: how a build is
  assigned one, the per-owner isolation rule, pre-seeded spares, crash safety and cleanup,
  size bounds, and reclamation on deployment deletion.

### Modified Capabilities
- `registry-authorization`: the build capability no longer grants the owner's cache
  repository.
- `tenant-image-registry`: there is no longer a layer-cache repository per owner.
- `build-api`: build creation accepts an optional request to build without the volume
  cache.
- `cli-build-submission`: the client can ask for a build without the volume cache
  (`freepod deploy --no-cache`).

## Impact

- **API / build worker** (`api/app/build_worker.py`, `api/app/services/build_jobs.py`, new
  `api/app/services/build_cache.py`, new model and Alembic migration): volume leasing,
  seeding Jobs, sweep, the PVC-backed manifest, a `no_cache` build field.
- **Builder** (`products/custom/builder/build.py`, its image): drop `--import-cache` and
  `--export-cache`, add a GC policy, add a seed mode. This is a new builder image version.
- **Registry capability minting** (`build_capability`): drop the cache repository from the
  grant.
- **CLI** (`cli/`): `--no-cache` on `freepod deploy`. This is a new client version, and the
  API accepts its absence.
- **Terraform** (`tf/app`): pool size and storage class settings; the builds-namespace
  security rationale is rewritten for per-owner persistence.
- **Docs**: the developer docs gain `--no-cache`; the builder README and `tf` READMEs
  describe the pool.
