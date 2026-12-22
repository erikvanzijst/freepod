# Design

## Context

See `proposal.md` for the motivation. This replaces decisions D1 and D3 of
[meter-volume-storage](../archive/2026-12-20-meter-volume-storage/design.md), which chose
the dashboard to keep Ceph's libraries out of the shared image. The dashboard's side
effect wasn't known then.

Facts that shape the approach, checked on 2026-12-22:

- **Why the dashboard can evict a client.** It opens images with `rbd.Image(ioctx, name)`,
  which is read-write, then calls `diff_iterate(whole_object=True)`. For a read-write
  opener that doesn't own the lock, `librbd` first tries to acquire it
  (`librbd/api/DiffIterate.cc`). When the owner's watch has expired (30 s by default),
  acquiring means breaking the lock, and that blocklists the owner
  (`rbd_blocklist_on_break_lock`, on by default). A read-only opener skips this. `rbd du`
  opens read-only.
- **It was reproduced** in a throwaway pool, with a paused process holding the lock. A
  read-only `rbd du` left the lock alone. One dashboard listing removed the lock and
  blocklisted the process, and its next writes failed.
- **`go-ceph` v0.43.0** supports Tentacle, the cluster's release. It has
  `OpenImageReadOnly`, `DiffIterate`, `ListMetadata`, `GetFeatures` and `GetSize`.
- **Matching libraries exist for our build image.** Proxmox's Ceph repository for Debian
  trixie carries `librbd` 20.2.5, the cluster's exact version, and keeps older versions.
  Debian itself has 18.2.7, and Ceph's own site has no trixie build.
- **Packaging was tried with a prototype.** A `go-ceph` program and the 38 libraries it
  links take 50 MB on `scratch`. It starts there with a read-only root filesystem and no
  capabilities, and gives up on an unreachable monitor after the configured time.
- **Ceph's `rbd-read-only` monitor profile allows blocklisting.** Every monitor profile
  whose name starts with `rbd` grants `osd blocklist add` (`mon/MonCap.cc`).

## Goals / Non-Goals

**Goals:**
- Measuring can't affect a volume's users, both because of how images are opened and
  because the login isn't allowed to.
- One image and one program, with no helper process or second container.

**Non-Goals:**
- Changing what is measured, published or billed.
- Stopping other clients from blocklisting. ceph-csi needs that to move a volume off a
  dead node.
- Fixing the node shutdown hang. That belongs to the node configuration in Ansible.

## Decisions

### D1: `librbd` through `go-ceph`, in the existing image

The exporter links `librbd` and stays one program in the `daemons` image.

*Alternatives considered:*
- **A second container running `rbd du`** keeps the image unchanged. It adds an image, a
  file handed between containers, and more to understand.
- **The `rbd` program in the image, run by the exporter.** It needs the same libraries
  plus the program, and its output has to be parsed.
- **A separate image for the exporter** keeps the libraries away from the other daemons.
  It is one more image to build, version and publish.
- **Turning off `rbd_blocklist_on_break_lock` for the managers** leaves the dashboard
  taking locks from clients that may still be writing.

### D2: How a refresh works

Each refresh connects, reads the pool and disconnects:

1. Connect as the environment's login. Nothing is read from a configuration file.
2. List the pool's image names.
3. For each image, open it read-only and read its metadata.
   - Without the three ceph-csi keys, count it as unclaimed.
   - Without the `fast-diff` feature, count it as unmeasured.
   - Otherwise, add up the lengths that `DiffIterate` reports as existing, over the
     whole head image with `WholeObject` on. This is what `rbd du` and the dashboard
     compute.
4. An image that no longer exists when opened is skipped. Any other error fails the
   refresh.

Connecting each time costs little every 5 minutes. It also means that no broken
connection outlives a refresh, and that Ceph's threads and memory are released.

Images are read one at a time. `rbd du` reads the whole dev pool in 0.3 s, and reading
every image's metadata took 2.2 s with one process per image.

**Time limits.** A call into `librbd` can't be interrupted from Go, and by default it
waits forever for storage that doesn't answer. The exporter sets
`client_mount_timeout`, `rados_mon_op_timeout` and `rados_osd_op_timeout`, and checks the
refresh's own deadline between images.

| Variable | Meaning |
|---|---|
| `CEPH_MONITORS` | every monitor's address, comma-separated |
| `CEPH_USER`, `CEPH_KEY` | the environment's login |
| `CEPH_POOL` | the pool to read |
| `REFRESH_INTERVAL` | default `5m` |
| `REQUEST_TIMEOUT` | default `2m`, for one refresh |
| `LISTEN_ADDR` | default `:9100` |

The reading sits behind a small interface, so refresh rules are tested without a
cluster. `state.go` and `metrics.go` don't change.

### D3: The login

One per environment, created by Ansible:

```
mon 'allow r'
osd 'profile rbd-read-only pool=<pool>'
```

`mon 'allow r'` replaces the usual `profile rbd-read-only`, which would allow
blocklisting. Task 1.1 proves that these rights are enough, and that writes,
blocklisting and the other pool are refused.

The key is a new secret in the platform's namespace. It is weaker than the ceph-csi keys
already in the cluster, which can write.

### D4: The image

- **Only the exporter is built with cgo.** The others keep `CGO_ENABLED=0`.
- **The final stage stays `scratch`.** It gains the libraries the exporter links, as
  listed by `ldd`, with the dynamic loader.
- **Package records are copied for the scan:** `/etc/debian_version`, `os-release`, and
  one file per package in `/var/lib/dpkg/status.d/`, for each package that owns a copied
  library. In the prototype, Trivy reported nothing for the libraries without these
  files and listed them with their vulnerabilities once they were added.
- **Ceph's packages are installed by a plain step in two Dockerfiles:**
  `daemons/Dockerfile`, which decides what ships, and `.devcontainer/Dockerfile`, which
  compiles the tests locally and in CI. Each adds Proxmox's repository, checks its signing
  key against a recorded checksum, and installs an exact version. The version is written
  in both, like the Go version already is, with a comment in each naming the other. A dev
  container that lags behind affects only local tests, never the published image.
- **Each daemon still pins its own image version,** so only the exporter moves. The
  others, `app-auth` included, get the larger image whenever they are next repointed.

*Alternative considered:* a `debian:trixie-slim` base with the packages installed. It is
178 MB against 75 MB in the prototype, and puts a shell and a package manager in the
image that serves public sign-ins.

### D5: Remembering the library at a Ceph upgrade

The reminder goes where someone upgrading Ceph will be reading:

- **Ansible repository:** `howto/ceph-upgrade.md`, linked from its README. No such
  procedure exists yet. It covers the order of the upgrade, and ends with moving the
  exporter's library.
- **This repository:** the comments at the two pins, and "Upgrading Ceph" in
  `daemons/volume-exporter/README.md`, with the steps: change both pins, check that
  `go-ceph` supports the release, bump `daemons/VERSION`, repoint `volume_exporter_image`.
  `daemons/README.md` links to it.

Ceph clients and clusters of neighboring releases work together, so the library can
follow after the cluster. It should not be forgotten for several releases.

### D6: Where it runs

One replica, on any node labeled `caelus.dev/node-pool=system`, tolerating those nodes'
`caelus.dev/staging` taint. They are lightly loaded, reach every monitor, and there are
three of them. The exporter keeps nothing on disk, so Kubernetes can start it on any.

- **A drained node** hands it over at once. **A failed node** takes about six minutes with
  Kubernetes' defaults, which stay: the sampler averages the readings of a whole hour.
- **Two copies can overlap** when a node is cut off but still running. Both only read, and
  the sampler averages over all samples.

## Risks / Trade-offs

- **[The nightly scan reports more]** Issues in Ceph's libraries, OpenSSL and glibc now
  appear for the shared image. → They are real for the exporter only: no other daemon
  loads them. Rebuilding the image picks up Debian's fixes.
- **[A library loaded at run time isn't in `ldd`'s list]** → The exporter runs from the
  final image against the real cluster before it is deployed (task 3.1).
- **[A crash in C code ends the process]** → Kubernetes restarts it, and one refresh
  restores every size. The sampler sees a gap of minutes.
- **[A read hangs in spite of the time limits]** → Sizes stay published but stop
  updating, and `caelus_volume_exporter_last_success_timestamp_seconds` shows it.
- **[More memory]** 55 MB resident, against a 64 MiB limit before. → The request becomes
  64 MiB and the limit 128 MiB, with `MALLOC_ARENA_MAX=2`. A soak of 380 refreshes held
  steady; the largest peak seen on the prod pool, without that setting, was 60 MB.
- **[The dev container and CI depend on Proxmox's repository]** → The published image
  doesn't. An outage there blocks builds, not the platform.
- **[Until prod switches, the dashboard can still evict a node]** → Accepted, since
  volume usage must keep being recorded. It takes a node being out of contact for over
  30 seconds during a listing.

## Migration Plan

1. Create the logins, and run the lock test in a throwaway pool.
2. Publish the new image version. Nothing changes until a pin moves.
3. Compare old and new sizes on dev, then apply dev.
4. Apply prod the same way. A restart leaves a gap of seconds, and the sampler averages
   over the hour.
5. After a day of clean refreshes on both, remove the dashboard and its settings.

**Rollback:** before step 5, revert the Terraform change and apply. The dashboard, its
users and the old image version are all still there.
