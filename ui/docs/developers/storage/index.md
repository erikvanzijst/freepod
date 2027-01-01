# Storage

A deployment's filesystem is not persistent. Persistent state goes in the two stores every deployment gets:

| | [PostgreSQL](postgresql.mdx) | [Object storage](object-storage.mdx) |
| --- | --- | --- |
| Use for | Structured data, sessions, queues | Files, uploads, exports, backups |
| Access | `DATABASE_URL`, `PG*` variables | S3 API, `AWS_*` and `S3_BUCKET` variables |
| [Storage limit](#storage-limits) | 1 GiB, up to 10 GiB | 10 GiB, up to 100 GiB |

Both are created with the deployment and need no setup; their credentials are in the container's environment.

- Each store belongs to exactly one deployment. It cannot be shared with or reached from another deployment.
- There is no other storage: no persistent disk, no Redis, no MySQL.
- Deleting a deployment deletes both stores. Access ends immediately and the data is destroyed after one day. See [Deleting a deployment](../deployments-and-releases.md#deleting-a-deployment).

## Storage limits

A deployment starts with a limit of 1 GiB for its database and 10 GiB for its bucket. To raise them, expand the deployment on the [dashboard](app:/) and choose **Change limits**, up to 10 GiB for the database and 100 GiB for the bucket. For more, contact [support@freepod.eu](mailto:support@freepod.eu).

- A higher limit costs nothing by itself; only what is stored is billed.
- It applies within about two minutes, without a restart.
- A limit cannot be lowered afterwards.
- The account owner receives an email when either store is 80 % full, and again when it is full.

## Backups

Freepod has processes in place to protect the platform's data and its users' data. It does not restore individual databases or buckets on request. Deployments whose data matters should keep their own backups.

To back up:

- PostgreSQL: `freepod shell pg_dump > backup.sql`. See [PostgreSQL: Backups](postgresql.mdx#backups).
- Object storage: copy objects out with any S3 client, using the credentials from `freepod shell env`.
