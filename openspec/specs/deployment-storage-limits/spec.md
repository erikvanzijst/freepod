# deployment-storage-limits Specification

## Purpose

The storage limits a deployment records for its disk, its database and its
bucket, the platform defaults behind them, and how the disk limit reaches a
product's chart without coupling the reconciler to any chart's structure.

## Requirements

### Requirement: A deployment records its own storage limits

A deployment SHALL record three optional limits in bytes: `disk_limit_bytes`,
`database_limit_bytes` and `object_limit_bytes`. The database SHALL refuse a limit that is
not positive. The create and update contracts SHALL NOT accept any of them.

#### Scenario: A limit of zero

- **WHEN** a deployment row is written with a limit of zero
- **THEN** the database rejects the write

#### Scenario: A client names a limit

- **WHEN** a create or update request carries `disk_limit_bytes`
- **THEN** the request is refused as invalid

### Requirement: An absent database or object limit means the platform default

Where a deployment records no `database_limit_bytes` or `object_limit_bytes`, the platform's
configured default SHALL apply: 1000 MiB for a database and 100 GiB for a bucket, unless
configured otherwise. A default SHALL be positive, and the platform SHALL refuse to start
with any other. No database or bucket SHALL ever be unlimited.

#### Scenario: No recorded limit

- **WHEN** a deployment without a recorded object limit is reconciled
- **THEN** its bucket carries the platform's default quota

#### Scenario: A recorded limit wins

- **WHEN** a deployment records a `database_limit_bytes` of 2 GiB
- **THEN** its database is held to 2 GiB, whatever the default

### Requirement: The disk limit is recorded at create

Creating a deployment SHALL record the platform's default disk limit, 10 GiB unless
configured otherwise, because a volume keeps the size it was created with when the default
changes. A deployment whose template enables object storage SHALL record none. An absent disk
limit SHALL pass no size to the chart, whose own default then applies.

#### Scenario: Creating a catalog app

- **WHEN** a deployment is created from a template without object storage
- **THEN** it records the default disk limit

#### Scenario: Creating an app that stores its files in a bucket

- **WHEN** a deployment is created from a template that enables object storage
- **THEN** its disk limit is absent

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
