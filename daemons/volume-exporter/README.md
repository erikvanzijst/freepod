# volume-exporter: persistent volume sizes from Ceph

Lists one environment's Ceph pool through the Ceph dashboard's REST API, one call
every `REFRESH_INTERVAL`, and publishes each claimed volume's allocated bytes on
`:9100/metrics` for the usage sampler to read from Prometheus. It publishes a
volume whether or not anything mounts it, so stopped deployments' volumes are
measured too. Runs in the environment's `caelus` namespace
(`tf/app/caelus/volume-exporter.tf`), as a dashboard user whose role reads RBD
images and nothing else.

Spec: [volume-size-exporter](../../openspec/specs/volume-size-exporter/spec.md),
[volume-storage-usage](../../openspec/specs/volume-storage-usage/spec.md) ·
Rationale: [meter-volume-storage](../../openspec/changes/archive/2026-12-20-meter-volume-storage/design.md)

## How it reads the pool

- It logs in with `POST /api/auth` and keeps the token. On a `401` it logs in
  again, once.
- It lists the pool with `GET /api/block/image?pool_name=<pool>&offset=0&limit=-1`,
  API version 2.0.
- A volume's size is the image's `disk_usage`: what `rbd du` reports for the image
  itself, leaving out its snapshots.
- An image counts only when its metadata names its PersistentVolume, claim and
  namespace, as ceph-csi writes them.
- Only the active manager answers. A standby redirects, and the exporter takes that
  as "not this one" without following it. It tries the manager that last answered
  first, then the others.
- The dashboard's certificate is pinned. The leaf it presents must equal one of
  `CEPH_DASHBOARD_CERTIFICATES`, byte for byte. There's no chain or hostname check,
  and credentials are sent only after that check.
- If the dashboard refuses the credentials, the refresh stops there. Each refusal
  counts toward the dashboard's lockout of the user.

## Metrics

| Series | Meaning |
|---|---|
| `caelus_volume_bytes{pv, claim, claim_namespace}` | allocated bytes at the last successful listing |
| `caelus_volume_exporter_volumes` | claimed volumes, measured or not |
| `caelus_volume_exporter_unmeasured_volumes` | claimed volumes without `disk_usage` (no fast-diff) |
| `caelus_volume_exporter_unclaimed_images` | images without claim metadata, not published |
| `caelus_volume_exporter_last_success_timestamp_seconds` | the last successful listing |
| `caelus_volume_exporter_refresh_errors_total` | refreshes in which no manager listed the pool |

- Each refresh logs one line to stdout: on success, the volumes found, their
  total used and claimed bytes, and the share in use; otherwise the error.
- Before the first successful listing, only the error counter is published. A
  restart during an outage then looks like no measurement, not like an empty pool.
- After a failed refresh, the last listing stays published.

## Configuration

Environment variables; see `config.go`.

| Variable | Default |
|---|---|
| `CEPH_DASHBOARD_URLS` | required; every manager's `https://host:8443`, comma-separated |
| `CEPH_DASHBOARD_USER`, `CEPH_DASHBOARD_PASSWORD` | required |
| `CEPH_DASHBOARD_CERTIFICATES` | required; one or more PEM certificates |
| `CEPH_POOL` | required |
| `REFRESH_INTERVAL` | `5m` |
| `REQUEST_TIMEOUT` | `2m`, per manager, for logging in and listing |
| `LISTEN_ADDR` | `:9100` |

## Running and testing

```sh
cd daemons/volume-exporter && GOWORK=off go vet ./... && GOWORK=off go test ./...
```

`testdata/` holds a Ceph 20.2.5 (Tentacle) dashboard's login response and three
images of its image listing, recorded on dev and anonymized.

To run it against the dashboard, from a machine that reaches the managers:

```sh
CEPH_DASHBOARD_URLS=https://<mgr-1>:8443,https://<mgr-2>:8443,https://<mgr-3>:8443 \
CEPH_DASHBOARD_USER=freepod-dev-volume-exporter CEPH_DASHBOARD_PASSWORD=… \
CEPH_DASHBOARD_CERTIFICATES="$(cat dashboard.pem)" CEPH_POOL=freepod-dev go run .
curl -s localhost:9100/metrics
```

On a storage host, `ceph config-key get mgr/dashboard/crt` prints the
certificate.
