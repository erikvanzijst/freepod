## Why

A deployment's persistent volumes are the last storage it consumes without a price.
Database and object storage are priced by bytes used. Volumes are recorded only as
OpenCost's `pv_byte_hours`, which is the claim's provisioned size, has no rate, and is
recorded only while a pod mounts the volume. Tenant volumes hold about 4% of what they
provision. A stopped deployment's volumes are charged nothing, although its
database and bucket keep accruing. Catalog apps keep their bundled databases on
volumes, so a stopped catalog app costs nothing at all.

Kubelet's volume statistics can't close the gap, because kubelet reports only volumes
a running pod has mounted. Of the 36 unmounted tenant volumes on Ceph (prod and dev),
31 have no reading in Prometheus's 10-day retention. Ceph, the storage behind every tenant volume, knows
each volume's allocated bytes whether or not it is mounted. Its manager dashboard
publishes those bytes over a REST API, together with the claim each volume belongs to.

**Prerequisite, outside this change:** `ceph-mgr-dashboard` runs on the storage
cluster's managers, with one dashboard user per environment that can only read RBD
images. The k3s servers reach it over HTTPS. Ansible installs it separately
(`playbooks/ceph-dashboard.yml`), and it has been live since 2026-12-19.

## What Changes

- **A volume size exporter** (`daemons/volume-exporter/`), one per environment:
  - It lists its environment's Ceph pool through the dashboard's REST API at a fixed
    interval (default 5 min), one call per refresh.
  - It publishes each volume's allocated bytes, labeled with its PersistentVolume and
    claim, whether or not any pod mounts it.
  - It is a pure-Go HTTP client in the shared `daemons` image, which stays static on
    `scratch`.
- **A fourth usage source.** The usage worker reads each volume's average size per
  closed window from Prometheus and records it as byte-hours against a `pv` subject.
  The deployment is the one whose namespace holds the claim, confirmed against the
  platform's records.
  - Platform volumes are not recorded.
  - A deleted deployment's volumes stop accruing at deletion.
  - A stopped deployment's volumes keep accruing.
- **A new catalogued quantity, `volume_byte_hours`,** priced at €0.10 per GiB-month
  (€0.000137 per GiB-hour) from 2026-12-01. That rate pays for 3× replicated NVMe on
  rented dedicated servers at about half full.
- **`pv_byte_hours` stays as it is.** OpenCost keeps recording the provisioned size on
  container subjects, unpriced.
- **The UI's "By resource" breakdown shows "Disk"** alongside CPU, Memory, Database and
  Object storage.

## Capabilities

### New Capabilities
- `volume-size-exporter`: how each environment's volume sizes are read from Ceph and
  published. Covers which volumes, how often, the liveness signal, behavior when the
  dashboard fails, and the exporter's credentials.
- `volume-storage-usage`: how a volume's size becomes ledger samples. Covers which
  volumes, over which windows, attributed to whom, stopped and deleted deployments, and
  how the usage is priced and shown.

### Modified Capabilities
- `usage-ledger-data-model`: a subject may be a persistent volume, attributed through
  its claim's namespace; volume storage records consumption without an allowance.

## Impact

- **New code:** `daemons/volume-exporter/` (Go);
  `api/app/services/usage/volumes.py` (source).
- **Changed code:**
  - `api/app/services/usage/sampler.py`: the source joins the defaults.
  - `api/app/config.py`: one setting.
  - `ui/src/components/usage/usageBreakdowns.ts`: one label.
  - `daemons/VERSION`, `daemons/README.md`, `go.work`.
- **Migration:** catalog row and rate. Purely additive.
- **Terraform:**
  - `tf/app/caelus/`: the exporter's Deployment, Service and Secret, plus the usage
    worker's namespace setting.
  - `tf/app`: an image variable pinned to a `daemons` version, and the dashboard's
    addresses, certificate and per-environment credentials from
    `secrets.auto.tfvars`.
- **Load:** one pool listing per environment every 5 minutes on the active Ceph
  manager. On 2026-12-19 a listing took 3.3 s for the prod pool (67 images) and 1.5 s for dev. One
  series per volume in Prometheus, and one hourly ledger row per tenant volume.
- **Docs:** `AGENTS.md`'s usage paragraph, and `ui/docs` where usage and pricing are
  described.
- **Out of scope:**
  - installing and configuring `ceph-mgr-dashboard` and its users (Ansible);
  - volumes not on Ceph: the legacy `local-path` volumes await cleanup;
  - volume snapshots and backups;
  - recording platform volumes as overhead;
  - a plan allowance for volume storage.
