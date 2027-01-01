# Design

## Context

See `proposal.md` for why, and `specs/` for what has to be true. This document holds everything else that is needed to build it. What it says about Helm, Kubernetes, file systems and queries was tried on the dev cluster.

What is already there:

- **Limits.** `deployment` has `disk_limit_bytes`, `database_limit_bytes` and `object_limit_bytes`. Every reconcile already applies all three: the disk's as the Helm value `caelus.plan.storageSize`, the database's in `relational_storage.evaluate_quota_state`, and the objects' as the bucket's quota in `object_storage.ensure_object_storage`. Nothing can change them except SQL.
- **Databases.** `db_worker.quota_tick` measures every database each minute, emails the owner, makes the database read-only at 100% and refuses logins at 150%. The last size and email are in `deployment_database`.
- **Sizes elsewhere.** Prometheus has each bucket's size (`caelus_bucket_bytes`, every 5 minutes) and what each mounted volume's file system reports (`kubelet_volume_stats_*`, every minute). The usage sampler already reads Prometheus through `PrometheusClient`.
- **Volumes.** The StorageClass allows growing a volume in use. Most catalog apps have several volumes, and the disk limit sizes one of them: the one with the customer's files. Their bundled databases and caches have a fixed size.
- **Emails, the audit log and credit** work as in part 1 (`openspec/changes/archive/2026-12-31-monthly-bills`).

## Goals / Non-Goals

**Goals:**

- One set of rules for all three kinds: what is full, when to email, what may be set.
- Applying a limit stays the ordinary reconcile. Nothing new touches volumes.
- No app has to be redeployed to get a gauge.

**Non-Goals:**

- Limits on a catalog app's bundled database. Keeping those volumes big enough is our job, and `VolumeFillingUp` alerts us.
- Lowering a limit, of any kind.
- The maximum number of objects in a bucket (1,000,000). `freepod bucket status` shows it.
- Limits in the `freepod` client. `freepod db status` and `freepod bucket status` already show the new ones.
- Anything that mentions a payment method on a page or in an email. Part 3 adds that.

## Decisions

### D1. What people can choose

| Kind | New apps get | Highest | In the API |
|---|---|---|---|
| Disk | 10 GiB | 250 GiB | `disk` |
| Database | 1 GiB | 10 GiB | `database` |
| Object storage | 10 GiB | 100 GiB | `objects` |

People read "GB", as everywhere on the dashboard; the sizes are binary.

The maximums differ because a disk is a volume of its own, while all databases share one volume and all buckets share another. When a shared volume is full, every app on it stops saving. So a maximum for those two must stay well below the room on that volume. They are settings, and can go up when storage is added.

An app **has** a kind of storage when:

- disk: its product has a `disk_claim` (D3) and the deployment a `disk_limit_bytes`;
- database and objects: `relational_storage.is_enabled` and `object_storage.is_enabled`, as now.

### D2. Settings

In `app/config.py`, with these defaults for both environments. Terraform doesn't change.

| Setting | Default |
|---|---|
| `default_disk_limit_bytes`, `default_object_limit_bytes` | 10 GiB, as now |
| `default_database_limit_bytes` | 1 GiB, was 1000 MiB, so that the dialog shows whole numbers |
| `max_disk_limit_bytes`, `max_database_limit_bytes`, `max_object_limit_bytes` | 250, 10 and 100 GiB |
| `free_disk_limit_bytes`, `free_database_limit_bytes`, `free_object_limit_bytes` | none |

A default above its maximum, or a free limit above it, refuses to start. One function decides:

```python
def allowed(user: UserORM, kind: StorageKind, settings: CaelusSettings) -> tuple[int, int]:
    """What a new app gets, and the most its owner can choose."""
    free = settings.free_limit(kind)
    if free is not None and not user.mollie_customer_id:
        return free, free
    return settings.default_limit(kind), settings.max_limit(kind)
```

`user.mollie_customer_id` is how part 1's tables say that an account has a payment method. Nobody has one until part 3, so the free limits stay unset on dev and prod: with them, nobody could raise a limit, and nothing on the page could tell them how.

### D3. Which volume is the disk

The catalog says it, as `disk_claim` in the `product` block, next to `typical_cost_cents`:

| Claim | Products |
|---|---|
| `workspace` | App Studio |
| `uploads` | BookStack |
| `shared` | Discourse |
| `storage` | Docmost |
| `data` | Hermes |
| `library` | Immich |
| `assets` | OpenProject |
| `originals` | PhotoPrism |
| `{release}-data` | Nextcloud, Vaultwarden |
| `{release}-pictrs` | Lemmy |
| `{release}-mattermost-data` | Mattermost |
| `data-{release}-0` | Matrix |

`{release}` is `deployment.name`. Custom has none. Every existing app's claim was found under these names.

It is a column on `product` and not part of the template, so it works for existing apps right away. Validate it in `ProductBlock` as a DNS-1123 name after filling in a release name. A test renders every catalog chart with a disk limit of 7 GiB, which nothing else uses, and checks that exactly the named claim requests it, and that nothing else changes with a limit of 8 GiB. It uses release names like real ones, such as `matrix-ab12cd`: they start with the product's name, and the name of Matrix's claim depends on that.

**PhotoPrism** is the one chart that uses the limit for something else: it passes `PHOTOPRISM_FILES_QUOTA` to the app. That restarts the app for every new limit. It also counts in whole decimal gigabytes, so PhotoPrism refuses uploads at about 96% of its disk, before the email that it is full. A new chart version drops the variable, and the disk is the limit, as for every other app.

Creating an app records a disk limit when its product has a `disk_claim`. That replaces the rule "no object storage". A product outside the catalog has none, so its chart's own default size applies.

*Alternative:* a label on the claim. That takes a new version of every chart and a restart of every app, and reading it back takes another metric. *Alternative:* find the claim by its size. Several apps have two volumes of the same size.

### D4. One table for what is measured

```sql
-- The last measured size of each kind of storage that an app has.
CREATE TABLE deployment_storage (
    deployment_id     uuid      NOT NULL REFERENCES deployment (id) ON DELETE CASCADE,
    kind              text      NOT NULL,   -- 'disk', 'database', 'objects'
    used_bytes        bigint    NOT NULL,
    -- What a disk's file system can hold: a few percent below the limit. NULL for the others.
    usable_bytes      bigint,
    measured_at       timestamp NOT NULL,
    -- What the owner was last emailed about: 80, 100 or nothing yet.
    notified_percent  smallint,
    CONSTRAINT pk_deployment_storage PRIMARY KEY (deployment_id, kind),
    CONSTRAINT ck_deployment_storage_kind CHECK (kind IN ('disk', 'database', 'objects')),
    CONSTRAINT ck_deployment_storage_notified CHECK (notified_percent IN (80, 100))
);

ALTER TABLE product ADD COLUMN disk_claim text;
```

One migration, after `c3e8a5d1f7b4`. It also:

- copies each database's size, time and last email from `deployment_database`, with `warned_threshold` 90 as 80;
- raises every `database_limit_bytes` below 1 GiB to 1 GiB. The next quota tick applies that by itself;
- adds the notification kinds `storage.limit_warning` and `storage.limit_reached`, which can't be unsubscribed from. `database.quota` stays in the table, because sent emails refer to it, but nothing queues it anymore.

`size_bytes`, `measured_at`, `warned_threshold` and `warned_at` in `deployment_database` are no longer used. They stay for now, in the model too, because the old code reads them while the new one rolls out. Part 2B's migration drops them. `quota_state`, `readonly_at` and `blocked_at` stay: they record what was done to the database.

The API's database details keep their fields, now read from the new table, so released clients notice nothing.

### D5. The rules

In a new `app/services/storage.py`:

```python
WARN, FULL, CALM = 80, 100, 70


def percent_full(used: int, limit: int, usable: int | None = None) -> int:
    """How full storage is. A disk holds a little less than its limit."""
    # A disk that is still growing holds much less, which doesn't count.
    room = limit if usable is None else max(usable, limit * 9 // 10)
    return round(100 * used / room)


def notice(percent: int, notified: int | None) -> tuple[int | None, int | None]:
    """What to email about now, and what the owner was then last emailed about."""
    if percent < CALM:
        notified = None
    level = FULL if percent >= FULL else WARN if percent >= WARN else None
    due = level if level and level > (notified or 0) else None
    return due, due or notified
```

**Why a disk needs `usable_bytes`.** ext4 keeps 2.7% of a 10 GiB disk for itself, and 6.5% of 1 GiB. A disk that can't hold another byte has used 97% of its limit, so measured against the limit it would never be full. The 90% in `percent_full` is for the minute or two after raising a limit, when the disk hasn't grown yet. Without it, the row would still say "81% full", and the owner would get the same email again.

| | Percent |
|---|---|
| 10 GiB disk without a byte free, 9.73 GiB used | 100 |
| 1 GiB disk without a byte free, 0.93 GiB used | 100 |
| 8.1 GiB used, limit just raised from 10 to 50 GiB | 18 |

**Why not the size that we bill.** The bill uses what the storage cluster allocated, which also exists for disks that aren't mounted. It is up to twice what the files take on volumes where files come and go, so it would call a half-empty disk full.

`quota_state` uses `percent_full` too, so a database becomes read-only when it shows 100%.

### D6. Measuring

`db_worker` gets `storage_tick`, on the interval of `quota_tick`. It makes two requests, whatever the number of apps:

```promql
max by (__name__, namespace, persistentvolumeclaim)
    ({__name__=~"kubelet_volume_stats_(used|available)_bytes"})
max by (bucket) (caelus_bucket_bytes{namespace="<usage_bucket_namespace>"})
```

- `max by`, because some volumes are scraped twice.
- A disk is the series with the deployment's namespace and its `disk_claim`. `usable_bytes` is used plus available. Prometheus knows the volumes of both environments; those that match no deployment of this one are skipped.
- `object_storage.bucket_name` gives a bucket's name. Without `usage_bucket_namespace`, skip the second request.
- Without `prometheus_base_url`, as in local development, the tick does nothing.
- Load the deployments that aren't deleted, with their products and storage rows, in a fixed number of queries.

For each size, `storage.record` writes the row and queues the email, in one transaction per app:

```python
def record(session, deployment, kind, used, usable=None, *, notify=True) -> int:
    """Keep a measured size and email the owner if it calls for it. Returns the percentage."""
```

`evaluate_quota_state` calls it as well, and passes on its `notify`, which is off during a reconcile. With `notify` off, `notified_percent` doesn't change, or the next tick wouldn't send the email. A tick and a reconcile can write the same row at once, so it is an upsert. Don't lock the deployment for it: one app that is busy would hold up the others. At worst an owner gets an email about a limit raised in that same moment, and the next tick puts the row right.

Read the recorded rows once, and write only what differs or calls for an email: of thousands of apps, almost all are idle. So `measured_at` of a disk or bucket is when it got its size.

What wasn't in the answer isn't touched, so a stopped app keeps its last size. An app that has been stopped since before this change has no size until it runs once.

A bucket rarely shows 100%: Garage refuses the upload that would cross the limit, and smaller ones still fit. The email at 80% has gone out by then.

### D7. Changing limits

`PATCH /api/users/{user_id}/deployments/{deployment_id}/storage-limits`, with the scope and dependencies of `/stop`. The body has `disk_limit_bytes`, `database_limit_bytes` and `object_limit_bytes`, each optional and above zero, and nothing else.

```python
def set_storage_limits(session, *, user_id, deployment_id, actor: UserORM | None,
                       limits: dict[StorageKind, int]) -> DeploymentRead:
    """Change what an app may store, and apply it."""
```

1. Lock the deployment as `power.py` does; make `_locked_deployment` public for this.
2. Refuse under maintenance, and unless the status is `ready` or `error` without `deleted_at` (409, `deployment_not_ready`). With it, a removal failed.
3. Leave out limits that equal the recorded one. A limit that isn't recorded differs from any, also from the default. Check the others:

   | Refused (422) | Code |
   |---|---|
   | the app doesn't have this kind | `no_such_storage` |
   | below the current limit (recorded, or else the default), by anyone | `limit_too_low` |
   | above `allowed()`'s maximum and raised, by an owner | `limit_too_high` |

   An administrator, or the platform (`actor` is None), may go beyond the maximum.
4. If nothing is left, return the deployment.
5. Save them. Lower `notified_percent` to the level of the new percentage, if that is lower: 80 from 80 to 99, and NULL below 80. Otherwise a full disk that is raised a little and fills up again sends nothing.
6. Add an `audit_log` row: `AuditAction.STORAGE_LIMITS_CHANGED = "storage.limits_changed"`, with `{"deployment_id": "…", "disk": {"from": 10737418240, "to": 53687091200}}`.
7. `ready`: enqueue a reconcile with the new reason `storage`, and commit. `error`: call `update_deployment` without changes, in the same transaction. A failed release is never tried again itself, and that call makes a new one, as saving the settings does.

An open job raises `DeploymentInProgressException`, and everything is rolled back.

**What happens then.** The reconcile renders the same manifest with a bigger claim. Kubernetes and Ceph grow the volume and its file system while it is in use. That took 40 to 90 seconds, and no pod restarted, with and without gVisor. A stopped app's file system grows when it is mounted again. The status stays "Running" meanwhile.

**When the reconcile fails**, Helm rolls back to the previous revision. It can't shrink the claim again and says so, but the app does go back to what ran before. The new limit stays recorded, which matches the disk, and the next reconcile works as usual.

`create_deployment` records `allowed()[0]` for each kind that the app has.

### D8. What the API shows

`DeploymentRead.storage`, in lists too, made for all of them at once like `auth_summaries`:

```json
[{"kind": "disk", "used_bytes": 8697308774, "limit_bytes": 10737418240,
  "percent": 81, "max_bytes": 268435456000, "measured_at": "2027-01-04T09:12:00"}]
```

`max_bytes` is the higher of `allowed()`'s maximum and the current limit, for the owner's account, whoever asks. The page needs nothing else: a limit can be raised when `max_bytes > limit_bytes`. Nothing on the page knows about payment methods.

`caelus set-storage-limits --user-id --deployment-id [--disk-gb] [--database-gb] [--objects-gb]` calls the same function as the platform (`actor=None`) and prints the deployment like `stop-deployment` does. Sizes are whole GiB.

### D9. Emails

Queued with `notifications.queue`. Every name goes through `notifications.md`. Sizes are like the dashboard's: "8.1 GB", "10 GB", "300 MB".

| `{storage}` | `{its limit}` | `{data}` |
|---|---|---|
| disk | its **10 GB** disk | files |
| database | its **1 GB** database | data |
| object storage | its **10 GB** of object storage | files |

`storage.limit_warning`:

```
subject: Immich: disk is 81% full
heading: Immich's disk is 81% full

Immich at <https://immich-alex.freepod.app> is using **8.1 GB** of its **10 GB** disk.
When it's full, Immich keeps running but can't save anything new.

Raising the limit gives Immich more room to grow and doesn't cost anything. We only charge
for what you use.

[Raise the limit]
You received this email because you own Immich on Freepod.
```

`storage.limit_reached`:

```
subject: Immich: disk is full
heading: Immich's disk is full

Immich at <https://immich-alex.freepod.app> has filled its **10 GB** disk. It's still running,
but it can't save anything new.

Raising the limit gives Immich more room to grow and doesn't cost anything. We only charge
for what you use. You can also delete files you no longer need.
```

- The button is `notifications.link("Raise the limit", "/?search=<hostname>")`, with the app's name if it has no hostname, as the lines of a bill do.
- If the limit can't be raised, the last paragraph is "To make room, delete files you no longer need, or contact support for a higher limit." and the button "Open your dashboard".
- A full database refuses deletes as well. Its last sentence is "You can also [delete data you no longer need](…)", linking to "Storage limit" in the docs on PostgreSQL, which explains how.
- No email at 150% of a database, as now.

### D10. Screens

Components of their own in `ui/src/components/deployment/storage/`. The mockups that this follows used the app's existing look: bars of 6 px, corners of 10 to 12 px.

**The row** (`StorageGauges`). In the details, between the facts and the buttons:

```
Storage
Disk                                        8.1 of 10 GB
██████████████████████████████░░░░░░░
[Change limits]
```

- The bar is blue, amber from 80% and red from 100%, in the tones of `deploymentView`. Name "Disk", "Database" or "Object storage" on the left, amounts on the right.
- Amounts use `formatBytes`, which moves from `DatabaseFields` to `utils/` and loses a trailing ".0". When both have the same unit, it is shown once.
- At 100% or more, the amount used is at least the limit: "10 of 10 GB", not "9.7 of 10 GB" for a disk that is full.
- Never measured: "10 GB", and no bar.
- When something is full, above the button: "Immich is still running, but it can't save anything new. Raise the limit to give it more room, or delete files you no longer need." If the app is stopped or failed, it starts with "Immich can't save anything new." If the limit can't be raised: "… To make room, delete files you no longer need, or contact support." For a database it says "data" for "files".

**Next to the status:** "Disk 81% full" in amber or "Disk full" in red, for the fullest kind from 80%. It also shows on a phone, under the status. Such a row starts expanded, as one with a problem does. That is also what the email's link opens.

**The dialog** (`StorageLimitsDialog`), from "Change limits":

```
Storage limits for Immich
Raising a limit gives Immich more room to grow and doesn't cost anything.
We only charge for what you use.

Disk       [ 10 ] GB
Uses 8.1 GB now. You can go up to 250 GB.

Immich keeps running. The extra room is there in a minute or two. You can't lower a
limit afterwards.
                                                     Cancel   Save
```

- Only the kinds that the app has. Number fields for whole GB. Each checks only when it has changed, so a limit that isn't a whole number can stay. Without a measured size, leave out the first sentence.
- It checks what the API checks, and sends only what changed. Save is off when nothing did, or while something is invalid or being sent.
- For a stopped app, the last paragraph is "The extra room is there when you start Immich. You can't lower a limit afterwards."
- On success, put the answer in the `deployments` query, as `useDeploymentPower` does. A 409 reads "This app is busy with another change. Try again shortly.", and anything else unexpected "Couldn't change the limits. Try again shortly."
- The page doesn't watch the reconcile. If it fails, the row says so at the next refresh.

**The button** is there if any `max_bytes > limit_bytes`, and disabled unless `view.canEdit`.

**Database details** (`DatabaseFields`): the notices for a read-only and a suspended database get a button "Raise the limit", which opens the dialog, if the database's limit can be raised. They say "limit" where they now say "allowance".

**The Stop dialog** adds to its first paragraph: "Its storage still counts toward what it costs."

### D11. Docs

In American English and only about how it works now:

- `ui/docs/apps/your-data.md`, "Storage": each app has a storage limit; the dashboard shows how full it is; an email at 80% and when it is full; a full app keeps running but can't save; **Change limits**, up to 250 GB, free by itself, no restart, can't be lowered afterwards; support for more.
- `ui/docs/developers/storage/index.md`, `postgresql.mdx`, `object-storage.mdx`, `constraints.md` and `logs-and-debugging.md`: 1 GiB and 10 GiB to start with, up to 10 and 100 GiB from the dashboard. "Size allowance" becomes "Storage limit", and the table of a database's thresholds loses 90%.
- `ui/docs/apps/billing.md` and `developers/usage-and-billing.md`: one line that a higher limit costs nothing by itself.
- `AGENTS.md`: what `caelus db-worker` does, and the new specs.
- `.claude/skills/onboard-product/SKILL.md`: how a chart gives the tenant's data one disk: `disk_claim`, a limit used for nothing else, and volumes that can grow.
- `cli/src/freepod/assets/SKILL.md`: the limits and the table of a database's thresholds. It ships with the next client release, which isn't part of this change, but the version goes up, as for every change under `cli/`.

### D12. What later parts connect to

- **Part 2B** drops the four unused columns of D4.
- **Part 3** sets the free limits. The page and the emails then need the other way out, where the limit can't be raised: "With a payment method you can give it more room, or delete files you no longer need.", with a button "Add a payment method".
- **Starting to bill** changes nobody's limits: after this rollout every app records its own, and the free limits only count for new apps and for raising.
- **Removing a payment method** requires an account to store less than the free limits first, except on disks. The platform then lowers the limits of databases and buckets itself, which owners can't.

## Risks / Trade-offs

- **[Limits promise more than the storage holds]** → They already do, and storage is only used when something is stored. `VolumeFillingUp` and `CephPoolQuotaNearlyFull` alert before a shared volume or a pool is full. The maximums for databases and buckets keep one app from filling the volume that they share.
- **[One large disk takes most of a pool]** → `CephPoolQuotaNearlyFull`, at 80%. It takes days to upload that much, which leaves time to add storage or lower the setting. Lowering it changes no existing limit.
- **[A bundled database or cache fills up while the disk has room]** → `VolumeFillingUp` tells us, and the size is in the chart. PhotoPrism is the one to watch: its thumbnails grow with the photos, on a volume of their own.
- **[Every app is reconciled for its first raised limit]** → A reconcile applies what the platform renders now. An app that was last deployed before a change to, for example, the egress gate can restart because of that.
- **[An app fills its disk and crashes within two minutes]** → Kubernetes reports a disk only while something in its pod runs, and after about two minutes. A chart with the SSH sidecar is measured while the app keeps crashing; Matrix and Discourse have none, and keep their last size. Raising the limit works either way.
- **[Prometheus is down]** → No new sizes and no emails. Read-only for databases doesn't depend on it.
- **[A disk fills up within a minute]** → The owner gets one email, that it is full.

## Migration Plan

The migration only adds and raises, so the old code runs on the new schema.

1. **Before each rollout,** check that no app is at 80% or more of a limit that step 5 raises. Its owner would get an email about a limit that is about to go up. If there is one, raise that limit first, with SQL.
2. **Dev:** build images from the branch with an explicit tag, and roll out the API, the workers and the website. Until the merge, dev has a migration that master doesn't know, so pods that go back to `:latest` won't start.
3. **Recorded limits that don't match the disk.** Before raising anything, compare each app's `disk_limit_bytes` with its claim, which is read-only. Where the claim is larger or no limit is recorded, record the claim's size, with plain SQL: `set_storage_limits` refuses a disk that has no limit yet. Where the claim is smaller, find out why first. Every app must run a chart version that sizes its disk by the limit.
4. **PhotoPrism.** Upgrade the existing apps to the new chart (D3). Each restarts once.
5. **Old limits.** Raise every disk and object limit that is below today's default, or that isn't recorded, to that default, for the apps that have that kind of storage (D1), with `set_storage_limits` as the platform, one app at a time, waiting for each to be `ready`. This puts every change in the audit log.
6. **Merge, then prod**, with steps 1 and 3 to 5 again and the owner's agreement for each. Prod needs no Terraform apply, only `rollout.sh`.
7. **Check** the gauges of a few apps against `df` in their pods, and that `caelus db-worker` logs a storage pass without failures.

**Rolling back:** run the previous image. Limits stay as they are, and disks keep their size.
