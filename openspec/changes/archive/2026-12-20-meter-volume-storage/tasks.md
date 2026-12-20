# Tasks

## 1. Volume size exporter (`daemons/volume-exporter/`)

- [x] 1.1 Scaffold the module: its own `go.mod`, a `main` package, an entry in
  `go.work` and `.dockerignore`, and configuration from the environment variables in
  design D3, with defaults and validation. Verify with
  `GOWORK=off go vet ./... && GOWORK=off go test ./...` and a config test covering
  required variables and defaults.
- [x] 1.2 Record a Tentacle dashboard image-list response (API 2.0) and an auth
  response into `testdata/`, with names and addresses anonymized. Implement the parser:
  claimed images (all three ceph-csi keys), `disk_usage` as size, `null` as unmeasured,
  and unclaimed images counted. Verify with a parser test against the recorded response.
- [x] 1.3 Implement the dashboard client:
  - log in, and log in again once on `401`;
  - list one pool with `limit=-1`;
  - pin the certificate, with no chain or hostname check;
  - never follow redirects;
  - try the last manager that answered first, then the others.

  Verify with `httptest` TLS tests: a standby that redirects, a manager that is down,
  an unexpected certificate (no credentials sent), an expired token, and every manager
  failing.
- [x] 1.4 Implement state and publishing per design D4:
  - one listing per `REFRESH_INTERVAL`, independent of scrapes;
  - no volume count before the first success;
  - the last good listing kept after failures;
  - volumes missing from a successful listing dropped;
  - the error counter and success timestamp;
  - `/metrics` and `/healthz`.

  Verify with tests covering every scenario of the `volume-size-exporter` spec.
- [x] 1.5 Write `daemons/volume-exporter/README.md` (configuration, running against a
  port-forwarded or reachable dashboard, testing), add it to `daemons/README.md`, and
  bump `daemons/VERSION`. Verify that `scripts/build-images.sh --daemons` builds an
  image containing `/volume-exporter`, still on `scratch`.

## 2. Ledger catalog and rate

- [x] 2.1 Add an Alembic migration, modeled on `9e3b5a7c2d14_object_storage_usage.py`:
  - catalog row `volume_byte_hours` (storage, byte_hours, delta, usage);
  - rate `0.000137` per 2³⁰ bytes from 2026-12-01;
  - a downgrade that removes them.

  Verify that upgrade, downgrade and upgrade succeed against a local database, and
  that a report test prices 1 GiB over 730 h at €0.10001.

## 3. Usage source

- [x] 3.1 Add `usage_volume_namespace` (`CAELUS_USAGE_VOLUME_NAMESPACE`) to
  `api/app/config.py`, commented like `usage_bucket_namespace`. Implement
  `VolumeSizeSource` in `api/app/services/usage/volumes.py` per design D5: liveness,
  restart-proof averages, zero-dropping, the chunked namespace confirmation with the
  deletion cutoff, and `pv` subjects. Verify with `api/tests/test_usage_volumes.py`,
  modeled on `test_usage_buckets.py`, covering every scenario of the
  `volume-storage-usage` spec:
  - a stopped deployment's volumes accrue;
  - platform namespaces are skipped;
  - deletion cutoff and catch-up;
  - another environment's exporter doesn't count;
  - a split series averages correctly;
  - unknown namespaces don't stall the window.
- [x] 3.2 Register the source in `default_sources` when the namespace is set. Add it to
  `test_position_metrics_are_exclusive_to_their_source` and the default-sources tests
  in `api/tests/test_usage_sampler.py`. Verify with
  `uv run --no-sync pytest tests/test_usage_sampler.py tests/test_usage_volumes.py`.
- [x] 3.3 Update `AGENTS.md`'s "Usage is recorded and priced for display" paragraph
  with the fourth source. Verify that the paragraph names the exporter, the series and
  `volumes.py`.

## 4. UI and docs

- [x] 4.1 Add `volume_byte_hours: 'Disk'` to `METRIC_LABELS` in
  `ui/src/components/usage/usageBreakdowns.ts`, after Object storage, and extend its
  unit test if there is one. Verify with `npm run lint`, `npm run build` and the UI
  tests.
- [x] 4.2 Describe disk usage and its rate where `ui/docs` covers usage and pricing
  (`apps/plans-and-billing.md`, and `developers/constraints.md` if it covers volumes).
  Describe the current behavior only: stopped apps keep paying for disk, measured as
  stored bytes, not claim size. Verify with `npm run build` in `ui/docs`.

## 5. Terraform

- [x] 5.1 Add to `tf/app/variables.tf`:
  - `volume_exporter_image`;
  - `ceph_dashboard_urls`;
  - `ceph_dashboard_certificates`;
  - `ceph_dashboard_credentials` (sensitive map keyed by workspace, validated like
    `app_auth_client_secrets`).

  Add `ceph_pool` to `tf/app/locals.tf` and pass all of them into `module "caelus"`.
  Verify with `terraform validate`.
- [x] 5.2 Add `tf/app/caelus/volume-exporter.tf` per design D7: Secret, Deployment and
  annotated Service. Set `CAELUS_USAGE_VOLUME_NAMESPACE = var.namespace` in
  `configmap.tf`. Verify with `terraform validate`, and with `terraform plan` on the
  dev workspace (`default`, checked with `terraform workspace show`) showing only the
  new resources and the ConfigMap key.

## 6. Pre-push checks

- [x] 6.1 Run the full API suite, plain `uv run --no-sync pytest` from `api/`, and the
  daemons and UI checks. Verify that all are green.

## 7. Rollout (after the dashboard is installed through Ansible)

- [x] 7.1 Dev:
  - build images from the branch with an explicit tag, and push `daemons`;
  - set the dashboard values for `default` in `secrets.auto.tfvars`;
  - `terraform apply` on `default` with the image variables pinned;
  - start the source with one 1 h-lookback pass.

  Verify: the exporter's series in Prometheus match `rbd du -p freepod-dev`. After the
  next settled window, every dev tenant volume, stopped deployments' included, has a
  `volume_byte_hours` sample equal to the Prometheus average, no platform volume has
  one, and Settings → Usage shows Disk.
- [x] 7.2 Prod: the same as 7.1 on the `prod` workspace after merge, with the same
  verification against the `freepod` pool, run read-only in the API pod.

## Workflow follow-up

- Archive the change and sync its specs once prod is verified.
- Offer a Freepod News draft about disk pricing.
