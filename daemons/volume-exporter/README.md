# volume-exporter: persistent volume sizes from Ceph

Reads one environment's Ceph pool every `REFRESH_INTERVAL`, and publishes each
claimed volume's allocated bytes on `:9100/metrics` for the usage sampler to read
from Prometheus. It publishes a volume whether or not anything mounts it, so
stopped deployments' volumes are measured too. Runs in the environment's `caelus`
namespace (`tf/app/caelus/volume-exporter.tf`).

Spec: [volume-size-exporter](../../openspec/specs/volume-size-exporter/spec.md),
[volume-storage-usage](../../openspec/specs/volume-storage-usage/spec.md) ·
Rationale: [volume-exporter-librbd](../../openspec/changes/archive/2026-12-28-volume-exporter-librbd/design.md),
[meter-volume-storage](../../openspec/changes/archive/2026-12-20-meter-volume-storage/design.md)

## How it reads the pool

- It calls Ceph's `librbd` through [go-ceph](https://github.com/ceph/go-ceph), on a
  connection that lasts one refresh.
- **It opens every image read-only, and must.** Measuring through a read-write
  handle takes the image's lock. If the lock's owner has lost contact, Ceph
  blocklists it, and its node loses every volume it has mounted from the pool. The
  Ceph dashboard's API measures that way, so don't go back to it.
- Its login can only read its own pool: `mon 'allow r'` and
  `osd 'profile rbd-read-only pool=<pool>'`. The monitors' own `rbd-read-only`
  profile would also allow blocklisting.
- A volume's size is what `rbd du` reports for the image itself, leaving out its
  snapshots.
- An image counts only when its metadata names its PersistentVolume, claim and
  namespace, as ceph-csi writes them.
- An image deleted during a refresh is skipped. Any other error fails the refresh.

## Metrics

| Series | Meaning |
|---|---|
| `caelus_volume_bytes{pv, claim, claim_namespace}` | allocated bytes at the last successful listing |
| `caelus_volume_exporter_volumes` | claimed volumes, measured or not |
| `caelus_volume_exporter_unmeasured_volumes` | claimed volumes that can't be measured (no fast-diff) |
| `caelus_volume_exporter_unclaimed_images` | images without claim metadata, not published |
| `caelus_volume_exporter_last_success_timestamp_seconds` | the last successful listing |
| `caelus_volume_exporter_refresh_errors_total` | refreshes that failed to read the whole pool |

- Each refresh logs one line to stdout: on success, the volumes found, their
  total used and claimed bytes, and the share in use; otherwise the error.
- Before the first successful listing, only the error counter is published. A
  restart during an outage then looks like no measurement, not like an empty pool.
- After a failed refresh, the last listing stays published.

## Configuration

Environment variables; see `config.go`.

| Variable | Default |
|---|---|
| `CEPH_MONITORS` | required; every monitor's address, comma-separated |
| `CEPH_USER`, `CEPH_KEY` | required; the login, without `client.`, and its key |
| `CEPH_POOL` | required |
| `REFRESH_INTERVAL` | `5m` |
| `REQUEST_TIMEOUT` | `2m`, for one refresh; one unanswered call gives up after a quarter of it |
| `LISTEN_ADDR` | `:9100` |

## Running and testing

It compiles against `librbd-dev` and `librados-dev`, which the dev container has.

```sh
cd daemons/volume-exporter && GOWORK=off go vet ./... && GOWORK=off go test ./...
```

To run it against a pool, from a machine that reaches the monitors and OSDs:

```sh
CEPH_MONITORS=<mon-1>,<mon-2>,<mon-3> CEPH_POOL=freepod-dev \
CEPH_USER=freepod-dev-volume-exporter CEPH_KEY=… GOWORK=off go run .
curl -s localhost:9100/metrics
```

On a storage host, `ceph auth print-key client.<user>` prints the key.

## Upgrading Ceph

The image carries Ceph's client libraries at the storage cluster's version. Clients
and clusters of neighboring releases work together, so this follows after the
cluster's upgrade:

1. For a new major release, check that go-ceph
   [supports it](https://github.com/ceph/go-ceph#supported-ceph-versions), update it
   in `go.mod`, and change the repository's name (`ceph-tentacle`) in both files below.
2. Set `CEPH_VERSION` in `daemons/Dockerfile` and `.devcontainer/Dockerfile` to the
   cluster's version (`dpkg -s librbd1` on a storage host). Rebuild the dev container.
3. Bump `daemons/VERSION`, and point `volume_exporter_image` in
   `tf/app/variables.tf` at it.
