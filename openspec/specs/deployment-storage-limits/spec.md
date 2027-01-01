# deployment-storage-limits Specification

## Purpose

The storage limits a deployment records for its disk, its database and its
bucket, the platform defaults behind them, and how the disk limit reaches a
product's chart without coupling the reconciler to any chart's structure.

## Requirements

### Requirement: A deployment records its own storage limits

A deployment SHALL record three optional limits in bytes: `disk_limit_bytes`,
`database_limit_bytes` and `object_limit_bytes`. The database SHALL refuse a limit that is
not positive. The create and update contracts SHALL NOT accept any of them: a limit changes
only through the request for changing storage limits.

#### Scenario: A limit of zero

- **WHEN** a deployment row is written with a limit of zero
- **THEN** the database rejects the write

#### Scenario: A client names a limit

- **WHEN** a create or update request carries `disk_limit_bytes`
- **THEN** the request is refused as invalid

### Requirement: An absent database or object limit means the platform default

Where a deployment records no `database_limit_bytes` or `object_limit_bytes`, the platform's
configured default SHALL apply: 1 GiB for a database and 10 GiB for a bucket, unless
configured otherwise. A default SHALL be positive, and the platform SHALL refuse to start
with any other. No database or bucket SHALL ever be unlimited.

#### Scenario: No recorded limit

- **WHEN** a deployment without a recorded object limit is reconciled
- **THEN** its bucket carries the platform's default quota

#### Scenario: A recorded limit wins

- **WHEN** a deployment records a `database_limit_bytes` of 2 GiB
- **THEN** its database is held to 2 GiB, whatever the default

### Requirement: Limits are recorded at create

Creating a deployment SHALL record a limit for each kind of storage that it has, and none for
the others, so that changing a default later changes nobody's limit. The disk's default is
10 GiB unless configured otherwise. A deployment whose product names no claim for its disk
SHALL record no disk limit. An absent disk limit SHALL pass no size to the chart, whose own
default then applies.

#### Scenario: Creating a catalog app

- **WHEN** a deployment is created of a product that names a claim for its disk
- **THEN** it records the default disk limit, and no database or object limit

#### Scenario: Creating an app that stores its files in a bucket

- **WHEN** a deployment is created from a template that enables a database and object storage
- **THEN** it records the default of both, and its disk limit is absent

### Requirement: The disk limit is injected as a system value

The reconciler SHALL inject the disk limit into the Helm values as
`caelus.plan.storageBytes`, in bytes, and `caelus.plan.storageSize`, as a Kubernetes size.
Without a disk limit, `caelus.plan` SHALL be present and empty. System values take precedence
over every other value, so a tenant cannot override the limit.

#### Scenario: Deployment with a disk limit

- **WHEN** a deployment with a disk limit of 10737418240 bytes is reconciled
- **THEN** its Helm values carry `caelus.plan.storageBytes` of `10737418240` and
  `caelus.plan.storageSize` of `"10Gi"`

#### Scenario: Deployment without a disk limit

- **WHEN** a deployment without a disk limit is reconciled
- **THEN** its Helm values carry an empty `caelus.plan`

#### Scenario: A tenant supplies a size of their own

- **WHEN** a deployment's user values carry `caelus.plan.storageSize` of `"999Ti"`
- **THEN** the size in the Helm values is the one of its disk limit

### Requirement: Byte counts convert to Kubernetes sizes

A byte count SHALL convert to the largest binary unit (Ti, Gi, Mi, Ki) that divides it
evenly, or else to the plain byte count.

#### Scenario: An even number of GiB

- **WHEN** 10737418240 is converted
- **THEN** the result is `"10Gi"`

#### Scenario: No unit divides it

- **WHEN** 500000000 is converted
- **THEN** the result is `"500000000"`

### Requirement: Charts take their volume size from the injected value

A product chart that claims storage SHALL size its data volume by
`.Values.caelus.plan.storageSize`, with its own default as the fallback. A chart whose values
schema refuses unknown properties SHALL declare `caelus` as an optional property. A chart
without storage MAY ignore the value.

#### Scenario: A size is injected

- **WHEN** a chart renders with `caelus.plan.storageSize` of `"10Gi"`
- **THEN** its data volume claim requests `10Gi`

#### Scenario: No size is injected

- **WHEN** a chart renders with an empty `caelus.plan`
- **THEN** its data volume claim requests the chart's default size

### Requirement: The owner changes the limits of an app

`PATCH /api/users/{user_id}/deployments/{deployment_id}/storage-limits` SHALL set the limits
that it carries and leave the others. It SHALL save them and queue a reconcile in one
transaction, and answer with the deployment read. Only the owner and administrators may use
it. A request that changes nothing SHALL queue nothing.

#### Scenario: Raising a disk

- **WHEN** the owner of an app with a 10 GiB disk sets `disk_limit_bytes` to 50 GiB
- **THEN** the response shows the new limit, and a reconcile is queued

#### Scenario: Someone else's app

- **WHEN** a user changes the limits of another account's app without being an administrator
- **THEN** the request is refused with `403`

#### Scenario: The same limits again

- **WHEN** the owner sets the limits that the app already has
- **THEN** the response is the deployment, and no reconcile is queued

### Requirement: A limit can only go up

A limit below the current one SHALL be refused, whatever the kind of storage and whoever asks:
a disk can't shrink, and the other two follow the same rule. Where no limit is recorded, the
platform's default is the current one. A limit for a kind of storage that the app doesn't
have SHALL be refused as well. Each SHALL be refused with `422` and a code of its own, and
then nothing changes.

#### Scenario: A lower limit

- **WHEN** the limit of a disk, a database or a bucket is 50 GiB and someone sets it to 20 GiB
- **THEN** the request is refused with code `limit_too_low`

#### Scenario: A kind of storage that the app doesn't have

- **WHEN** a request sets a database limit for an app without a database
- **THEN** the request is refused with code `no_such_storage`

#### Scenario: One of two limits is impossible

- **WHEN** a request raises the database's limit and sets an object limit that is too low
- **THEN** the request is refused and neither limit changes

### Requirement: Limits have a ceiling

An owner SHALL be able to raise a limit up to the platform's configured maximum for its kind:
250 GiB for a disk, 10 GiB for a database and 100 GiB for a bucket, unless configured
otherwise. Beyond it, the request SHALL be refused with `422` and code `limit_too_high`. An
app that already has a higher limit SHALL keep it. An administrator may go beyond the maximum.

#### Scenario: Above the maximum

- **WHEN** an owner sets a database limit of 20 GiB
- **THEN** the request is refused with code `limit_too_high`

#### Scenario: An administrator helps out

- **WHEN** an administrator sets that limit for them
- **THEN** it is set

### Requirement: Accounts without a payment method can have lower limits

The platform MAY be configured with a limit per kind for accounts without a payment method. A
new app of such an account SHALL get that limit, and its owner SHALL NOT be able to raise it. Limits
that existing apps have SHALL stay. Where it isn't configured, which is the default, every
account SHALL have the same defaults and maximums.

#### Scenario: Not configured

- **WHEN** no lower limits are configured and an account has no payment method
- **THEN** its owner can raise limits like everyone else

#### Scenario: Configured

- **WHEN** the lower disk limit is 5 GiB and an account without a payment method creates an app
- **THEN** the app gets a 5 GiB disk, and raising it is refused with code `limit_too_high`

### Requirement: A change is applied without a restart

A changed limit SHALL take effect within two minutes, and the app SHALL keep running
meanwhile, without a restart. A stopped app's disk SHALL have the new size when it starts. If
applying the change fails, the app SHALL be reported as failed like after any other failed
change, and the new limits SHALL stay recorded.

#### Scenario: A running app

- **WHEN** the disk of a running app goes from 10 to 50 GiB
- **THEN** its file system has the new size within two minutes, and its pods are the same ones

#### Scenario: A read-only database

- **WHEN** the limit of a read-only database is raised above what it uses
- **THEN** the app can write to it again within two minutes

### Requirement: Limits change only while the app can be changed

Changing limits SHALL be refused with `409` while the app is being set up, changed or removed,
or is under maintenance. It SHALL be accepted for an app that failed, because a full disk can
be why it failed, unless what failed is its removal. That SHALL then try the failed change again, as a new release.

#### Scenario: A change is being applied

- **WHEN** the owner changes limits while a reconcile is queued or running
- **THEN** the request is refused with `409` and no limit changes

#### Scenario: An app that failed because its disk is full

- **WHEN** an app's status is `error` and its owner raises the disk limit
- **THEN** the limit changes, and a new release with the same settings is rolled out

#### Scenario: An app whose removal failed

- **WHEN** an app's status is `error` because removing it failed, and someone changes its limits
- **THEN** the request is refused with `409`

### Requirement: Changed limits are in the audit log

Every change of limits SHALL be in the audit log, with the app, who did it, and each changed
limit before and after.

#### Scenario: Raised by the owner

- **WHEN** an owner raises a disk from 10 to 50 GiB
- **THEN** the audit log has a row with the owner as the one who did it, and both sizes

### Requirement: The deployment read shows the limits

The deployment read and the list of deployments SHALL carry `storage`: for each kind of storage
that the app has, what it uses, its limit, how full it is in percent, the highest limit that
its owner can choose, and when it was measured. What was never measured SHALL be null. The
number of queries SHALL NOT depend on the number of deployments.

#### Scenario: Reading the list

- **WHEN** the owner of several apps lists their deployments
- **THEN** each has its `storage`, in the order disk, database, objects

#### Scenario: An app without storage

- **WHEN** an app has no storage of its own
- **THEN** its `storage` is an empty list

### Requirement: The command line changes limits too

`caelus set-storage-limits` SHALL change an app's limits with the same rules and answer as the
API, taking sizes in GiB.

#### Scenario: Raising a disk from the command line

- **WHEN** an operator runs it with `--disk-gb 50`
- **THEN** the disk limit is 50 GiB and a reconcile is queued
