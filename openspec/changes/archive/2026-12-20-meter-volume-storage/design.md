## Context

See `proposal.md` for the motivation and the specs for the requirements. These facts
shape the approach. They were measured on 2026-12-19, read-only, against prod
Prometheus, the cluster and the storage cluster.

- **Kubelet reports only mounted volumes.** All 62 mounted volumes have
  `kubelet_volume_stats_used_bytes`, and none of the 56 unmounted ones do. 36 of the
  unmounted ones are tenant volumes on Ceph, belonging to stopped deployments and idle
  App Studios. 31 of those have no reading anywhere in Prometheus's 10-day retention.
- **Every tenant volume is an RBD image** provisioned by ceph-csi into one pool per
  environment: `freepod` (StorageClass `ceph-freepod`) and `freepod-dev`
  (`ceph-freepod-dev`), both defined in `tf/deps/main.tf`. Both StorageClasses set
  `imageFeatures: layering,exclusive-lock,object-map,fast-diff` and mount with
  `discard`.
- **ceph-csi writes the claim onto each image** as image metadata:
  `csi.storage.k8s.io/pv/name`, `csi.storage.k8s.io/pvc/name` and
  `csi.storage.k8s.io/pvc/namespace`.
- **`rbd du` is cheap with fast-diff:** 0.63 s for the whole prod pool and 0.25 s for
  dev.
- **Ceph's allocated bytes are somewhat above the filesystem's used bytes.** Across 47
  tenant volumes with both readings, Ceph reports 23.1 GiB and the filesystem 15.8 GiB.
  The difference is ext4's journal and metadata, and Ceph's 4 MiB object granularity.
  An empty 1 GiB volume allocates 0.03–0.07 GiB, and an empty 10 GiB volume about
  0.13 GiB. `discard` returns deleted files' blocks to Ceph.
- **The manager's prometheus module has no per-image size,** only I/O counters
  (`ceph_rbd_read_bytes`, `ceph_rbd_write_ops`, …) and `ceph_rbd_image_metadata`
  without a size.
- **The dashboard's image listing has what is needed.** Tentacle's
  `GET /api/block/image?pool_name=<pool>&offset=0&limit=-1` (API version 2.0) returns
  every image of the pool in one response, `limit=-1` meaning all. For each image it
  returns `name`, `size` and `disk_usage`, and its metadata.
  - `disk_usage` is computed with `diff_iterate(…, whole_object=True)` over the head
    image when fast-diff is enabled, which is what `rbd du` reports. It is `null`
    otherwise.
  - `total_disk_usage` adds the image's snapshots.
- **The dashboard API is served by the active manager only.** Standbys answer with a
  redirect to it by default (`standby_behaviour=redirect`). Tokens come from
  `POST /api/auth` and last 8 hours by default (`jwt_token_ttl=28800`). The dashboard
  serves a self-signed certificate unless given one.
- **Nothing scopes a dashboard user to one pool.** Roles grant scopes (such as
  `rbd-image`) and permissions (read, create, update, delete) cluster-wide.
- **The shared `daemons` image is static Go on `scratch`** (`CGO_ENABLED=0`), currently
  72 MB for five daemons.

## Goals / Non-Goals

**Goals:**
- One measurement for every tenant volume, mounted or not, from the system that stores
  it.
- The usage source has the same shape as the database and bucket sources, so the
  sampler's window, gap and failure handling apply unchanged.
- No change to the `daemons` image's base, and no Ceph key in the cluster beyond
  ceph-csi's.

**Non-Goals:**
- Installing the dashboard, its users and its certificate. That is done in Ansible, and
  this change assumes it.
- Measuring filesystem bytes, the figure a tenant sees in `df`. Allocated bytes are
  what Freepod stores and pays for.
- Volume snapshots. `disk_usage` leaves out an image's own snapshots, and no
  snapshot images exist in either pool today.
- Changing or removing `pv_byte_hours`.

## Decisions

### D1: Read Ceph through its dashboard API

The exporter reads allocated bytes from the dashboard's image listing (Context).

*Alternative considered:* kubelet's volume statistics, with each unmounted volume's
last recorded value carried forward from the ledger. It would read the filesystem
figure tenants see, with no new dependency. Rejected:
- "Repeat the last value" would be a new concept in the ledger.
- The volume inventory would need kube-state-metrics joined in.
- 31 unmounted volumes have no last value to carry. They would go uncharged until
  remounted, or need a one-off backfill.

*Alternative considered:* `rbd du` and `rbd image-meta` from the Ceph CLI in the
exporter's image. Rejected: `rbd` links 36 shared libraries (about 42 MB) plus 13 MB of
Ceph's own. That would roughly double the `daemons` image for every daemon and bring
their CVEs into each one's Trivy sweep. Debian trixie's `ceph-common` is also 18.2.7,
against the cluster's 20.2.5. `go-ceph` needs cgo and the same libraries.

*Alternative considered:* a timer on a storage node writing for its node exporter.
Rejected: it would put product metering into the Ansible repo.

### D2: A separate daemon in the shared image, one per environment

`daemons/volume-exporter/`, a new module in the `daemons` image.
- It runs as one Deployment per environment, in that environment's `caelus` namespace,
  from `tf/app/caelus/volume-exporter.tf`.
- Prometheus scrapes it through an annotated Service, like the bucket exporter.
- The scrape's `namespace` label (`caelus` or `caelus-dev`) is what scopes the usage
  source to its environment.

*Alternative considered:* a second collector in `bucket-exporter`. Rejected:
- That daemon is Garage-shaped throughout: Loki activity, rate-limited reads one bucket
  at a time, a Garage token, and Terraform in `tf/app/garage`.
- Merging would combine two sets of credentials and configuration, and tie Garage and
  Ceph failures together.
- A separate binary costs a few MB in the shared image and 5–16 MiB of memory.

### D3: Talking to the dashboard

**Configuration (environment variables):**

| Variable | Meaning |
|---|---|
| `CEPH_DASHBOARD_URLS` | every manager's dashboard address, comma-separated |
| `CEPH_DASHBOARD_USER`, `CEPH_DASHBOARD_PASSWORD` | the environment's dashboard user (role `volume-reader`) |
| `CEPH_DASHBOARD_CERTIFICATES` | PEM, one or more certificates the exporter accepts |
| `CEPH_POOL` | the pool to list |
| `REFRESH_INTERVAL` | default `5m` |
| `REQUEST_TIMEOUT` | default `2m`, for the listing |
| `LISTEN_ADDR` | default `:9100` |

**Each refresh:**
1. Pick a manager: the last one that answered first, then the others in order.
2. If it holds no token, `POST /api/auth` with
   `Accept: application/vnd.ceph.api.v1.0+json` to get one.
3. `GET /api/block/image?pool_name=<pool>&offset=0&limit=-1` with
   `Accept: application/vnd.ceph.api.v2.0+json`.
4. On `401`, log in again once and retry.
5. A redirect, a connection error, a TLS failure or a 5xx moves on to the next manager.
6. The refresh fails if no manager answers.

**Redirects are never followed.** A standby's redirect names the active manager by
hostname, which the cluster may not resolve. A followed `POST /api/auth` would also
turn into a `GET`. The exporter finds the active manager by trying each address.

**The certificate is pinned.** TLS succeeds only if the leaf certificate presented
equals one of `CEPH_DASHBOARD_CERTIFICATES` byte for byte. There is no chain or
hostname check. That supports the dashboard's self-signed certificate reached by IP,
and still fails closed. Credentials are only sent after the handshake.

**Parsing:** the response is an array of `{pool_name, value: [image…]}`. An image is
claimed when its metadata carries all three ceph-csi keys. Its size is `disk_usage`.
A claimed image with `disk_usage: null` counts as unmeasured. A test pins the parser
against a recorded Tentacle response.

*Alternative considered:* setting `standby_behaviour=error` on the cluster so standbys
answer with an error. It isn't needed, since a redirect already means "not this one".
It would also be another Ansible setting this change depends on.

### D4: What the exporter publishes

| Series | Meaning |
|---|---|
| `caelus_volume_bytes{pv, claim, claim_namespace}` | allocated bytes at the last successful listing |
| `caelus_volume_exporter_volumes` | claimed volumes known; published only once a listing has succeeded since start |
| `caelus_volume_exporter_unmeasured_volumes` | claimed volumes with no `disk_usage` |
| `caelus_volume_exporter_unclaimed_images` | images in the pool without claim metadata |
| `caelus_volume_exporter_last_success_timestamp_seconds` | last successful listing |
| `caelus_volume_exporter_refresh_errors_total` | failed refreshes |

- **No `namespace` label of its own.** The scrape adds the exporter's namespace, which
  scopes the environment. The claim's namespace is `claim_namespace`.
- **`pv` identifies the volume.** The PersistentVolume name is unique per volume, and
  a re-created claim gets a new one. The RBD image name isn't published: nothing reads
  it.
- **Liveness is withheld until the first success.** Otherwise a restart during a
  dashboard outage would publish a count with no sizes, and the source would record
  usable windows with nothing in them.
- **The last good listing stays published,** for the same reason as the bucket
  exporter. The sampler can never get past an unmeasured window, and while a volume is
  unmounted its size can't change at all.
- **No restart seeding from Prometheus.** One successful listing restores every volume.

### D5: The usage source

`VolumeSizeSource` in `api/app/services/usage/volumes.py`, shaped like
`BucketSizeSource`:

- **Liveness:**
  `count(count_over_time(caelus_volume_exporter_volumes{namespace="<ns>"}[<w>s]))`.
- **Values:** each volume's average over all its samples in the window:
  `sum by (pv, claim_namespace) (sum_over_time(caelus_volume_bytes{namespace="<ns>"}[<w>s]))`
  divided by the matching `count_over_time`.
  - Summing across series and dividing by the total count joins series split by an
    exporter restart, whose `instance` label changes.
  - Volumes averaging 0 are dropped.
- **Confirmation:** one statement per chunk of 1000.

  ```sql
  SELECT u.pv, u.claim_namespace, d.id, u.size_bytes
  FROM unnest(CAST(:pvs AS text[]), CAST(:namespaces AS text[]),
              CAST(:sizes AS numeric[])) AS u(pv, claim_namespace, size_bytes)
  JOIN deployment d ON d.namespace = u.claim_namespace
  WHERE d.deleted_at IS NULL OR d.deleted_at >= :window_end
  ```

  - The deletion cutoff and the attribution are one join. `deployment.namespace` is
    indexed.
  - Platform namespaces match no deployment and drop out, which is what keeps Garage's
    data, the registry, monitoring and the tenant database cluster's volume off tenant
    bills.
  - A volume matches at most one deployment: `uq_deployment_namespace` keeps a
    namespace with its deployment for good, deleted rows included.
- **Power state is not consulted.** That is how stopped deployments keep accruing.
- **Subject:** `kind=pv` (the existing `SubjectKind.PV`, unused until now),
  `ref` = the PersistentVolume name, `namespace` = the claim's namespace,
  `deployment_id` from the join.
- **One setting:** `usage_volume_namespace` (`CAELUS_USAGE_VOLUME_NAMESPACE`), set by
  `tf/app` to the namespace the exporter runs in. Empty disables the source, as with
  databases and buckets.
- **Position metric:** `volume_byte_hours`, which only this source writes.
  `test_position_metrics_are_exclusive_to_their_source` gains the source.

### D6: Ledger, rate and UI

One migration:
- adds the catalog row `volume_byte_hours` (storage, byte_hours, delta, usage);
- adds its rate, `0.000137` per 2³⁰ bytes from 2026-12-01.

The rate is €0.10 / 730 h = €0.00013699/GiB-h, rounded to €0.000137: €0.10001 per
GiB-month. Checked against the price floor rule:
- 3× replicated NVMe on rented dedicated servers costs about €0.05 per usable GB-month
  at 85% fill.
- At the rule's 50% utilization that is about €0.085/GB, or €0.091/GiB, below the rate.
- Hetzner Volumes, for comparison, charge €0.0572/GB-month for provisioned size.

The effective date is the first of the month the rate was set, the same as the RAM
rate. No volume samples exist before rollout, so it only fixes how the month is
labeled.

`METRIC_LABELS` gains `volume_byte_hours: 'Disk'` after Object storage, which fixes its
palette slot.

`pv_byte_hours` is left alone: still recorded by the container source, still a
container position metric, still unpriced.

### D7: Terraform and secrets

- `tf/app/variables.tf`:
  - `volume_exporter_image`, pinned to the `daemons` version that ships the exporter.
  - `ceph_dashboard_urls` (list) and `ceph_dashboard_certificates` (PEM).
  - `ceph_dashboard_credentials`, sensitive, a map of `{ user, password }` keyed by
    workspace (`default`, `prod`), with the same validation as
    `app_auth_client_secrets`.
  - All values come from `secrets.auto.tfvars`, which is gitignored, so no address
    reaches the repository.
- `tf/app/locals.tf`: `ceph_pool = is_prod_workspace ? "freepod" : "freepod-dev"`,
  beside `storage_class`.
- `tf/app/caelus/volume-exporter.tf`:
  - a Secret with the password and certificates;
  - the Deployment: one replica, `Recreate`, non-root, read-only root filesystem, no
    service account token, requests 5m/16Mi, limit 64Mi. No toleration for the tenant
    taint: the tenant node's VM firewall blocks port 8443;
  - an annotated Service.
- `tf/app/caelus/configmap.tf`: `CAELUS_USAGE_VOLUME_NAMESPACE = var.namespace`.

## Risks / Trade-offs

- **[Either environment's user can read both pools]** The role `volume-reader` has only
  `rbd-image: read`, and dashboard roles can't be limited to one pool. So dev's
  credential can read prod's volume names and sizes, and the cluster's health summary,
  which needs no scope. → It cannot change anything: writes and other scopes return
  403. The users are per environment, so each can be rotated alone. The storage hosts
  have no firewall, so port 8443 is open to the whole LAN, behind the password.
- **[Manager load grows with volumes]** The listing runs `diff_iterate` for every image
  inside the active manager's Python process. `rbd du` does the same work in 0.63 s
  for the prod pool's images. The dashboard's listing took 3.3 s for those 67 images on
  2026-12-19, so expect about 8 minutes per 10,000 volumes. → One listing per environment per 5 minutes. Raise
  `REFRESH_INTERVAL`, or page the listing, well before that.
- **[Allocated bytes exceed what tenants see]** About 1.46× the filesystem figure on
  today's volumes, mostly a fixed ext4 overhead of 0.03–0.13 GiB per volume, which is
  about €0.003–0.013 a month. → Accepted, like the ~8 MB baseline of an empty tenant
  database. `discard` keeps deleted files from being charged.
- **[A dashboard outage bills stale sizes]** → The last-success timestamp and error
  counter make it visible. Sizes of unmounted volumes cannot change anyway.
- **[A whole window without measurement stalls the source]** The sampler never passes
  an unmeasured window. This is the existing behavior for databases and buckets. →
  Exporter restarts take seconds and partial windows are recorded. Prometheus keeps 10
  days to replay from.
- **[The dashboard API changes in a Ceph upgrade]** → The Accept header pins API
  version 2.0. A recorded-response test covers the parser. A failing listing shows as
  refresh errors, not as zeros.
- **[A volume provisioned without claim metadata goes unbilled]** →
  `caelus_volume_exporter_unclaimed_images` makes it visible. Every image in both pools
  carries the metadata today.

## Migration Plan

Prerequisite (Ansible, outside this change; live since 2026-12-19):
`ceph-mgr-dashboard` 20.2.5 is enabled on all three managers, with:
- the role `volume-reader` (`rbd-image: read`), and the users `freepod-volume-exporter`
  (prod) and `freepod-dev-volume-exporter` (dev), whose passwords are in the Ansible
  vault;
- a self-signed certificate, valid until 2036, which the playbook prints;
- port 8443, reachable from the k3s servers.

1. Merge, with `daemons/VERSION` bumped. CI publishes the new `daemons` version.
2. Migration: catalog row and rate. Purely additive.
3. `secrets.auto.tfvars`: dashboard addresses, certificates and passwords.
4. `terraform apply` on dev, with the API and UI images and `volume_exporter_image`
   pinned:
   - the exporter comes up;
   - `CAELUS_USAGE_VOLUME_NAMESPACE` is set;
   - the API and the workers restart for the new ConfigMap key (their `checksum/config`
     annotation). No tenant pod restarts.
5. Verify on dev:
   - `caelus_volume_exporter_volumes` and `caelus_volume_bytes` appear in Prometheus;
   - their values match `rbd du -p freepod-dev`;
   - after the next settled window, every tenant volume, stopped deployments'
     included, has a `volume_byte_hours` sample matching the Prometheus average, and no
     platform volume has one;
   - Settings → Usage shows Disk.
6. Repeat on prod.

A new source records nothing until the sampler's 6 h first-run lookback has passed the
windows before its exporter existed. As with buckets, start each environment with one
pass at a 1 h lookback, or with one seeded window.

**Rollback:**
- Unset `CAELUS_USAGE_VOLUME_NAMESPACE` to disable the source without a deploy.
- Scale the exporter to zero.
- Samples already written stay valid.
- Removing the rate row unprices them without deleting them.
