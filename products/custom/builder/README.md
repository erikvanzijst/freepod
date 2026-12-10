# builder

The image that turns a tenant's uploaded project archive into a container
image. One instance runs per build, as a Kubernetes Job in that environment's
builds namespace (`caelus-builds` in prod, `caelus-builds-dev` in dev), and it
is the only place in the platform where **tenant-supplied code executes**: a
project's dependency install hooks and build commands run inside it.

Everything about its shape follows from that.

## What it does

```
presigned artifact URL
        │
        ▼
  stream + extract (filtered, bounded, never staged on disk)
        │
        ├── Dockerfile at the project root?  ──yes──►  dockerfile.v0, pinned frontend
        │                                                     │
        └── no ──►  railpack prepare  ──►  railpack-plan.json  │
                                                    │         │
                                                    ▼         ▼
                          ephemeral rootless buildkitd  ←──  buildctl build
                          state: emptyDir, or the owner's pool volume
        │
        ▼
  push {registry}/u/{user_id}:{build_id}   →   digest from --metadata-file
        │
        ▼
  read the pushed config back, warn if it cannot serve
        │
        ▼
  /dev/termination-log:  {"image": "{user_id}@{digest}", "usage": {…}}
```

## Which builder runs

A regular file named `Dockerfile` at the **project root** hands the build to
that Dockerfile. Anything else is detected by Railpack, exactly as before. The
first line of every build's log says which of the two ran.

There is no opt-out and no fallback. A project that ships a Dockerfile has
already said how it wants to be built, and a Dockerfile that fails to build
fails the build rather than quietly falling back to detection — a project that
builds one way today and another tomorrow is indistinguishable from a platform
fault.

Consequences worth knowing before enabling anything:

- **Railpack configuration stops applying.** `railpack.json` and `Procfile` are
  input to a builder that did not run. A project passing build variables that
  way must move them into its Dockerfile, since build arguments are not passed
  through yet.
- **The `$PORT` contract does not move.** The chart still assigns the port and
  the image must bind `0.0.0.0:$PORT`. A Dockerfile that hardcodes a port
  builds fine and serves nothing, which is what the post-push warning is for.
- **Base images come from wherever the Dockerfile names them.** Only ghcr.io is
  mirrored; a Docker Hub base image is pulled unauthenticated, subject to that
  registry's rate limits, on the critical path of the build.
- **`# syntax=` directives are overridden**, see below.
- **No entitlements are granted**, so `RUN --security=insecure` and
  `network=host` fail with BuildKit's own error.

## The Dockerfile frontend is ours, not the project's

Every Dockerfile build passes `build-arg:BUILDKIT_SYNTAX` naming a
digest-pinned frontend, which overrides any `# syntax=` directive in the file.

This is a security boundary rather than a preference. Whatever interprets a
Dockerfile is a *client of the build daemon*, not a build step: it emits its
own LLB, names its own cache imports, and sits on the daemon's image-resolution
path. A `RUN` instruction has none of that reach, so "the tenant runs their own
code either way" is true and beside the point — the two run with materially
different authority.

The image is addressed at the environment's registry (`DOCKERFILE_FRONTEND_REPO` and
`DOCKERFILE_FRONTEND_DIGEST` in `build.py`), copied there by
`scripts/mirror-railpack-images.sh`. Not through a `docker.io` mirror entry in
the daemon config: that would route *every* Docker Hub pull in every tenant
Dockerfile through the environment's registry, and exactly one image needs to come
from it. Unlike the Railpack images there is no fall-through — a Dockerfile
build fails outright until the mirror holds it.

The cost is that the pinned frontend's syntax level is the one tenants get.
Newer features fail with BuildKit's own error, and the remedy is a pin bump.

The container holds **no database, Kubernetes, or long-lived registry
credential**. It receives two credentials, both expiring and both scoped to this
build: a presigned URL that grants read on exactly one object, and a registry
capability naming exactly the owner's image repository and the mirrored base
images, which it writes into BuildKit's Docker config as
`registrytoken`
([registry-authorization](../../../openspec/specs/registry-authorization/spec.md)).
It reports its result through the
pod's termination message, so it needs no write access beyond that one
repository — a `DATABASE_URL` here would be a Postgres connection handed to
every tenant, no subversion of this script required.

## Environment contract

The build worker sets all of these on the Job.

| Variable                     | Required | Meaning                                                                                                                    |
|------------------------------|----------|----------------------------------------------------------------------------------------------------------------------------|
| `CAELUS_ARTIFACT_URL`        | yes      | Presigned GET for the project archive. Expiring, single-object.                                                            |
| `CAELUS_USER_ID`             | yes      | The build's owner. Becomes the repository name and the frontend cache key.                                                 |
| `CAELUS_BUILD_ID`            | yes      | The build's id. Becomes the anchor tag, removed nightly once [retention](../../../openspec/specs/tenant-image-retention/spec.md) no longer keeps the image. |
| `CAELUS_REGISTRY`            | yes      | The environment's registry host, e.g. `cr.freepod.eu`. The worker sets it from `registry_host`.                            |
| `CAELUS_REGISTRY_TOKEN`      | yes      | The build's registry capability, minted by the worker and expiring shortly after the build's deadline. Never logged.       |
| `CAELUS_WORKDIR`             | no       | Working tree. Default `/home/user/work`; the Job mounts an emptyDir here.                                                  |
| `CAELUS_ARTIFACT_MAX_BYTES`  | no       | Ceiling on the *compressed* stream. The worker sets it from the API's upload cap (`artifact_max_bytes`); default 100 MiB.  |
| `CAELUS_EXTRACTED_MAX_BYTES` | no       | Ceiling on the *extracted* tree. Default 800 MiB. This is the bound that matters: a 741-byte archive can expand to 500 KB. |
| `CAELUS_ARCHIVE_MAX_ENTRIES` | no       | Archive entry ceiling. Default 100,000.                                                                                    |
| `CAELUS_TERMINATION_LOG`     | no       | Default `/dev/termination-log`.                                                                                            |
| `CAELUS_BUILDKIT_GC`         | no       | `1` when BuildKit's state is a pool volume: adds a GC policy to the daemon config and prunes to it after the build.        |
| `CAELUS_BUILDKIT_RESERVED`, `CAELUS_BUILDKIT_MAX_USED`, `CAELUS_BUILDKIT_MIN_FREE` | no | The GC policy's sizes in bytes. |
| `CAELUS_SEED`                | no       | `1` runs seed mode: no artifact, owner or build id; needs only the registry and its capability.                            |

## BuildKit state: per build, or per owner on a pool volume

BuildKit runs inside this pod, one daemon per build. Its state (content store,
snapshots, and the Railpack frontend's mount caches) lives either on an
emptyDir that dies with the pod, or on a volume from the build cache pool that
only ever holds one owner's state
([build-cache-volumes](../../../openspec/specs/build-cache-volumes/spec.md)).
Nothing is cached in the registry.

`build-arg:cache-key` scopes the frontend's mount cache ids to the owner, the
same boundary the volume draws.

On a pool volume the daemon config carries a GC policy, and `build.py` runs
`buildctl prune` to it after every build, before reporting, since the
one-command daemon never lives long enough for its own periodic GC. The prune
is capped at 60 s and never fails the build.

**Seed mode** (`CAELUS_SEED=1`) fills a fresh pool volume before any tenant
uses it: it builds the static site under `seed/site` through the Railpack
frontend and the Dockerfile under `seed/dockerfile` through the pinned
Dockerfile frontend, pushes nothing, and prunes. Its capability reads the
mirrored repositories and nothing else.

## Untrusted input handling

The archive is tenant-supplied and is treated as hostile regardless of the
sandbox around it. Extraction runs through Python's `tarfile` **`data` filter**
— the standard library's purpose-built answer for untrusted archives — plus
explicit bounds applied *before* each member is written:

| Attack                                              | Outcome                                  |
|-----------------------------------------------------|------------------------------------------|
| `../escape.txt`, `../../escape.txt`                 | rejected                                 |
| absolute path `/tmp/escape.txt`                     | rejected                                 |
| symlink or hardlink pointing outside the tree       | rejected                                 |
| entry-count bomb                                    | rejected at `CAELUS_ARCHIVE_MAX_ENTRIES` |
| decompression bomb, single or spread across members | rejected at `CAELUS_EXTRACTED_MAX_BYTES` |

The absolute-path rejection is ours rather than the filter's: `data` *rewrites*
an absolute path to a relative one instead of refusing it, which is safe but
would surface much later as an unexplained "no project detected". The size and
entry bounds are checked before extracting each member, so the member that
would breach a limit is never written at all.

## Build output

What this container emits is plain text with no terminal control sequences.
Two of its lines are worth knowing: the first names the builder that ran, and
after the push the builder reads the image's config back from the registry and
warns — never fails — about the two shapes that deploy green and serve nothing.

An image whose declared ports exclude the platform's is warned about; declaring
*no* ports is not, because no Railpack-built image emits `EXPOSE` and a warning
that fires on nearly every build teaches people to skip the one that matters.
An image with neither an entrypoint nor a command is warned about too: it has
nothing to run and will exit immediately.

**Tenant build output is a different matter and is deliberately not
sanitized.** BuildKit runs the tenant's build steps in containers of its own,
with the environment coming from the build plan, so nothing set on this
container reaches them — a real build shows `dpkg` emitting bare CR progress
redraws (`Reading database ... 5%\r10%\r…`). A tenant can print arbitrary
bytes, and the platform stores them faithfully rather than rewriting them,
which is why the `build.log` column is `bytea`. Rendering is the reader's
choice; a client that wants a tidy transcript can collapse CR runs itself.

## The termination message

The result goes to `/dev/termination-log` as one JSON object: `{"image": …}` on
success, `{"error": …}` on failure, and on either, when it could be measured, the
run's resource usage:

```json
{"image": "5@sha256:…",
 "usage": {"cpu_seconds": 41.2, "memory_byte_seconds": 71000000000,
           "memory_peak_bytes": 812000000,
           "started_at": "2026-09-25T22:45:41.000Z",
           "finished_at": "2026-09-25T22:46:56.000Z"}}
```

The container is its own cgroup v2 root, so the usage covers every process the
build ran, BuildKit's included. `cpu_seconds` is `cpu.stat usage_usec`;
`memory_byte_seconds` is working set (`memory.current` minus `inactive_file`)
sampled every 2 s and integrated over the run; `memory_peak_bytes` is
`memory.peak`. The build worker stores these on the build and records them in
the usage ledger.

`usage` is left out when any of it could not be read, and is necessarily absent
when the container was killed before it could write anything; the worker then
estimates the build at its resource requests. The error text is capped so the
message stays under Kubernetes' 4 KiB limit.

## Pulls from ghcr.io go through the environment's registry

Before a build runs a line of the tenant's own code it pulls the Railpack
frontend, builder and runtime images. A build on an emptyDir, or on a pool
volume nothing has seeded, fetches and unpacks all of them.

The ephemeral daemon is therefore configured with the environment's registry as
a **mirror for ghcr.io** (`buildkitd_config` in `build.py`, written at startup
and passed as `--config` through `BUILDKITD_FLAGS`).
`scripts/mirror-railpack-images.sh dev|prod` copies the images in. It works from
inside the cluster, because that is the only place the registry can be reached,
and authenticates with a short-lived token from `caelus registry-token` in that
environment's build worker: no build's capability can write these repositories.

A mirror is a per-repository substitution, not a host alias: BuildKit asks the
mirror for the *same* path, so `ghcr.io/railwayapp/foo` is looked for at
`{registry}/railwayapp/foo`. That is where the script puts them.

## The pinned versions must move together

`railpack` (Dockerfile `ARG RAILPACK_VERSION`), the frontend image
(`FRONTEND_IMAGE` in `build.py`) and the mirror script's pins are a
**version-matched set**. The build plan `railpack prepare` emits is a contract
between the binary and the frontend, so bumping one without the other hands a
plan to a frontend that cannot read it; a mirror of the wrong release's images
is simply never consulted. Tests in `api/tests/test_builder_script.py` fail if
the script drifts from the other two.

Currently both are v0.43.0:

```
railpack                     0.43.0
ghcr.io/railwayapp/railpack-frontend@sha256:355ef61fae6f2551103cd8b10c710cb07167dd353d561f15c69b8d7ac1c676cc
```

The Dockerfile frontend is **not** part of that set — it understands no
railpack plan and moves on its own cadence — but it is pinned the same way, and
the same test file fails if `build.py` and the mirror script disagree about its
digest.

To bump: pick the new railpack release, update `RAILPACK_VERSION` and
`RAILPACK_SHA256` from that release's `checksums.txt`, then resolve the
matching frontend digest and update `FRONTEND_IMAGE`:

```bash
TOKEN=$(curl -s "https://ghcr.io/token?scope=repository%3Arailwayapp%2Frailpack-frontend%3Apull" | jq -r .token)
curl -sI -H "Authorization: Bearer $TOKEN" \
  -H "Accept: application/vnd.oci.image.index.v1+json" \
  "https://ghcr.io/v2/railwayapp/railpack-frontend/manifests/v<NEW_VERSION>" |
  grep -i docker-content-digest
```

Pinning by digest here is about that coupling, not supply chain — a digest is
content-addressed, and the project already consumes public images by tag
elsewhere.

`MISE_TAG` in the mirror script is the third pin, and unlike the other two it
is chosen by Railpack rather than by us, so it is recorded nowhere else in this
repo. After a bump, run one build and read the images out of its log:

```bash
kubectl logs -n caelus-builds <build pod> | grep -o 'docker-image://[^ ]*' | sort -u
```

Then update `MISE_TAG` and re-run the mirror script. Until you do, builds fall
back to ghcr.io and are merely slow.

## Build and publish

**amd64 only.** The cluster node is amd64 and multi-arch is an explicit
non-goal, so the Dockerfile fails the build on any other architecture rather
than producing an image whose `railpack` binary cannot exec.

The image is published to ghcr.io alongside the platform's own images, on an
immutable version tag taken from `VERSION` in this directory. Bump that file,
then:

```bash
./scripts/build-images.sh --builder
```

An already-published version is refused rather than overwritten: a build Job
names this image by tag, so re-pushing one would change what executes tenant
code without any version having moved. CI runs the same command with
`--skip-if-published` on every merge, so a push lands exactly when `VERSION`
names a version GHCR does not already hold.

A first push creates the package at GHCR's default visibility, which is
private, and nothing configures an `imagePullSecret` — see
[`tf/app/README.md`](../../../tf/app/README.md).

Then point the platform to it through `builder_image` in Terraform, and mirror
the Railpack base images if this is a new registry or a new Railpack version:

```bash
./scripts/mirror-railpack-images.sh dev
./scripts/mirror-railpack-images.sh prod
```

## Runtime and node prerequisites

Builds run where `build_runtime_class` in Terraform says.

- **In the gVisor sandbox** (`gvisor`): the sandbox handles BuildKit's user
  namespace and mounts itself, so the Job keeps the default seccomp and AppArmor
  profiles, its namespace is Pod Security `baseline`, and the node needs nothing
  beyond the runtime (see [Sandboxed runtime](../../../tf/deps/README.md#sandboxed-runtime)).
  `/tmp` is an `emptyDir`, because the sandbox would otherwise serve it from
  memory. The usage meter reads the sandbox's emulated cgroup v1 counters, which
  count the build's processes and not the sandbox, and takes the largest sampled
  working set as the peak, since that tree keeps none.
- **On the default runtime** (empty): the Job needs both `seccompProfile:
  Unconfined` and `appArmorProfile: Unconfined`, which cover the *container*
  profile blocking `mount`/`unshare`, and its namespace is `privileged`. One
  node-level setting is also required and **is not captured by Terraform**; a
  rebuilt node without it fails every such build:
  `/etc/sysctl.d/99-buildkit-userns.conf` with
  `kernel.apparmor_restrict_unprivileged_userns=0`. Ubuntu 24.04 ships this at
  `1`, which transitions any unconfined process calling `userns_create` into a
  restrictive AppArmor profile that then denies `CAP_SYS_ADMIN` in the new
  namespace. Setting the pod to `appArmorProfile: Unconfined` does **not**
  help: the transition fires *from* the unconfined profile.
