# Proposal

## Why

Every app has a storage limit, but its owner can't see how full it is and can't raise it: that takes an email to support. Only databases send a warning. Someone whose photo library fills its disk finds out when uploads start to fail.

Raising a limit can be left to people now that they are billed by what they use: a higher limit costs nothing by itself.

This is part 2A of the new billing. Part 1, monthly bills, is live. Part 2B stops apps that nothing pays for and limits their number. Part 3 adds payments. Each is a change of its own, with its own rollout.

## What Changes

- An app's row on the dashboard shows how full its disk, database and object storage are. "Disk 81% full" stands next to the status from 80%, and "Disk full" when it is.
- **Change limits** lets the owner raise them, up to 250 GB for a disk, 10 GB for a database and 100 GB for object storage. The app keeps running, and the room is there within two minutes. No limit can be lowered afterwards.
- The owner gets an email at 80% and one when it is full, for all three kinds. They replace the emails about databases at 80%, 90% and 100%.
- The API and `caelus` get the same operation, and it goes in the audit log.
- Lower limits for accounts without a payment method are built but switched off, because nobody can add one until part 3.
- New apps get a database of 1 GB instead of 1000 MB. Existing limits below today's defaults are raised to them.
- The catalog states which of an app's volumes its disk limit is for.

Nothing stops, is refused or is charged because of this change, and no limit goes down.

## Capabilities

### New Capabilities

- `storage-fullness`: how full each kind of an app's storage is, and the emails about it
- `storage-limits-ui`: the gauges on the dashboard and the "Change limits" dialog

### Modified Capabilities

- `deployment-storage-limits`: limits are recorded for every kind of storage when an app is created, and can be changed, within bounds
- `database-quota-enforcement`: the emails move to `storage-fullness`; read-only at 100% and refusing logins at 150% stay
- `database-housekeeping-worker`: the same process also measures disks and buckets
- `storage-chart-contract`: a chart sizes one claim by the disk limit, the one that the catalog names
- `product-catalog-format`: a catalog file names the claim that the disk limit is for
- `catalog-reconciliation`: that name is applied like the listing fields
- `apps-dashboard`: a row with nearly full storage starts expanded
- `deployment-power-ui`: the Stop dialog says that storage still counts

## Impact

- **Database:** one migration: table `deployment_storage`, column `product.disk_claim`, two notification kinds, and database limits below 1 GB raised to 1 GB. It only adds, so the old code keeps working on it.
- **API and CLI:** `app/services/storage.py`, one route, one field on the deployment read, one `caelus` command, and settings for the highest limits. Nothing changes for existing clients.
- **Worker:** `caelus db-worker` gets a tick that reads disk and bucket sizes from Prometheus.
- **Charts and catalog:** `disk_claim` in 13 catalog files, which needs no app to be redeployed. A new PhotoPrism chart, which restarts existing PhotoPrism apps once.
- **UI:** the app's row, a dialog, the database details and the Stop dialog.
- **Docs:** storage limits in `ui/docs/apps/your-data.md` and the developers' storage pages.
- **Shared storage:** all databases share one volume, and so do all buckets. Higher limits promise more than those hold, as the limits do today. The existing alerts on those volumes and on the storage pools warn first.
