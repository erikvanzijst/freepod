# Tasks

Tests for a group belong to that group. The full API suite is plain `uv run --no-sync pytest` in `api/`.

## 1. Tables and settings

- [x] 1.1 Add `DeploymentStorageORM`, `StorageKind`, `ProductORM.disk_claim` and the migration of design D4. Verify that `test_schema_drift.py` passes, and with a migration test: sizes and last emails are copied with 90 as 80, database limits below 1 GiB are raised and others kept, both kinds exist and can't be unsubscribed from, and downgrading works
- [x] 1.2 Add the settings and `allowed()` of D2. Verify with tests: the defaults, a default or free limit above its maximum refuses to start, and an account with and without a payment method while free limits are set and not set

## 2. The catalog

- [x] 2.1 Add `disk_claim` to `ProductBlock`, the reconciler and `document_from_product`, and regenerate `catalog.schema.json`. Verify with the tests in `test_catalog_format.py` and `test_catalog_reconcile.py`: set, changed, removed, an invalid name, and no new template
- [x] 2.2 Put the names of D3 in the 13 catalog files, and add the test that renders each chart with a 7 GiB limit. Verify that it fails for a wrong name and for a limit used elsewhere, and passes for all, Custom included
- [x] 2.3 Record the limits at create for each kind that the app has. Verify with tests: a catalog app, a Custom app, a product without `disk_claim`, and free limits
- [x] 2.4 Put the storage contract, `disk_claim` and the other chart contracts in the `onboard-product` skill
- [x] 2.5 Drop `PHOTOPRISM_FILES_QUOTA` in a new PhotoPrism chart version (D3). Verify on dev with an app of test data that raising the limit doesn't restart it, and see what PhotoPrism tells the user when its disk is full

## 3. Measuring

- [x] 3.1 Add `percent_full` and `notice` (D5). Verify with a unit test per row of the table in D5, and one that goes up, down and around 70, 80 and 100
- [x] 3.2 Add `storage.record`, and use it and `percent_full` in `evaluate_quota_state` instead of the old columns and emails. Verify the scenarios of `database-quota-enforcement`, that a reconcile sends nothing and the next tick then does, and that `GET …/database` returns the same fields as before
- [x] 3.3 Add `storage_tick` (D6) to `db_worker`. Verify with tests against a fake Prometheus: a disk, a bucket, a stopped app that keeps its size, another environment's volumes, a deleted app, one app that fails, Prometheus failing or not configured, no bucket namespace, and a query count that doesn't depend on the number of apps

## 4. Emails

- [x] 4.1 Queue both emails of D9. Verify subject, text and button for each kind, with a limit that can and can't be raised, without a hostname, and with Markdown characters in the name
- [x] 4.2 Render each email with the notifier's own templates and look at the result

## 5. Changing limits

- [x] 5.1 Add `set_storage_limits` (D7) and `AuditAction.STORAGE_LIMITS_CHANGED`. Verify every scenario of `deployment-storage-limits`, that a refused change leaves nothing behind, two changes at once, and recording a limit that equals the default
- [x] 5.2 Add the route, listed in `test_route_scopes.py`. Verify with API tests: owner, administrator, someone else (403), an unknown app (404), each code of D7, maintenance, an open job, and an unknown field
- [x] 5.3 Add `storage` to `DeploymentRead` (D8). Verify its contents per kind, never measured, above the maximum, and with a query count that the list needs the same number of queries for one app and for many
- [x] 5.4 Add `caelus set-storage-limits`. Verify with CLI tests that it prints what the API returns, and can go beyond the maximum
- [x] 5.5 Test that a reconcile after the change passes the new size to Helm, sets the bucket's quota and lifts a database's read-only, and that no release is created or changed for a `ready` app and one is for a failed app

## 6. Screens

- [x] 6.1 Move `formatBytes` to `utils/`, without a trailing ".0". Verify with tests, including "8.1 of 10 GB" and "300 MB of 1 GB"
- [x] 6.2 Build `StorageGauges` and the notice next to the status (D10). Verify with tests: below 80%, 81%, full, several kinds, never measured, no storage, can't be raised, and which rows start expanded
- [x] 6.3 Build `StorageLimitsDialog`. Verify with tests: each check, only the changed field sent, a stopped app, the row after saving, and each refusal
- [x] 6.4 Offer the dialog in the database details, and change the Stop dialog's text. Verify with tests
- [x] 6.5 Run `npm test`, `npm run lint` and `npm run build` in `ui/`, and look at every new part in the browser, wide and at phone width

## 7. Docs

- [x] 7.1 Update the pages and `AGENTS.md` (D11). Verify that the docs build, the links resolve, including the one in the database email, and nothing mentions 1000 MiB or 90% anymore

## 8. The whole

- [x] 8.1 Run the full API suite and verify it is green
- [x] 8.2 Roll out to dev and go through steps 1 to 5 of the migration plan. Verify that every app's limit is at least today's default and matches its disk, and that no app restarted because of its limit alone
- [x] 8.3 On dev, go through it as a user: fill a disk, a database and a bucket of test apps to 80% and then completely, get each email once, follow its link, raise the limit, and save something again. Compare the gauges with `df` in the pod. Give the test bucket a 1 GiB limit first: dev's buckets share a volume of 10 GiB
- [x] 8.4 On dev, raise the limit of an app that runs under gVisor, of a stopped one that then starts, and of one that failed because its disk was full

## Workflow follow-up

- Roll out to prod as in the design's migration plan, after the pull request is merged and the owner agrees.
