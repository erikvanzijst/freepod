# volume-storage-usage Specification

## Purpose

How a deployment's persistent volume usage becomes usage ledger samples: which volumes,
measured over which windows, attributed to whom, how stopped and deleted deployments
are treated, and how that usage is priced and shown alongside the other resources.

## Requirements

### Requirement: A volume's size is recorded for every closed window

The system SHALL record, for every tenant volume on its environment's Ceph pool, the
volume's allocated bytes integrated over each closed and settled window. That is its
average published size across the window times the window's length, in byte-hours.

Windows SHALL use the same grid, length and settling allowance as every other sampled
quantity.

#### Scenario: A volume of constant size

- **WHEN** a volume holds 2 GiB throughout a one-hour window
- **THEN** 2 GiB-hours are recorded for that volume and window

#### Scenario: Usage is billed, not provisioned size

- **WHEN** a 10 GiB claim holds 0.5 GiB throughout a window
- **THEN** 0.5 GiB-hours are recorded for that window

#### Scenario: The current window is not recorded

- **WHEN** recording runs part-way through a window
- **THEN** that window is not recorded until it has closed and settled

### Requirement: A stopped deployment's volumes keep accruing

A volume SHALL be recorded for every window in which it exists and its deployment is
not deleted, whatever the deployment's power state and whether or not any pod mounts
the volume.

#### Scenario: A stopped deployment

- **WHEN** a deployment is stopped for a week
- **THEN** its volumes are recorded for every window of that week, at their size

#### Scenario: An idle App Studio

- **WHEN** an App Studio's workloads are scaled to zero by its idle reaper
- **THEN** its volumes are still recorded

### Requirement: Empty volumes are not recorded

A volume whose average size over a window is zero SHALL have nothing recorded for that
window.

#### Scenario: A claim never written to

- **WHEN** a volume holds no allocated bytes throughout a window
- **THEN** no sample is recorded for it in that window

### Requirement: A window is recorded only if the exporter was measuring

A window SHALL be unusable when its own environment's volume size exporter published no
volume count over it. An unusable window MUST NOT be recorded for any volume and MUST
NOT advance this measurement's progress. A partly covered window SHALL be recorded, at
the average of the sizes published.

#### Scenario: An exporter outage does not record zeros

- **WHEN** the exporter published nothing for the whole of a window
- **THEN** no volume is recorded for that window, and the window is recorded on a later
  run once measurements cover it

#### Scenario: An environment with no tenant volumes still progresses

- **WHEN** the exporter measured throughout a window but no volume belongs to a
  deployment
- **THEN** the window is usable, nothing is recorded, and progress advances past it

#### Scenario: Another environment's exporter does not stand in

- **WHEN** this environment's exporter published nothing for a window but another
  environment's did
- **THEN** the window is unusable for this environment

### Requirement: Attribution comes from the claim's namespace, confirmed by the platform's records

A volume SHALL be attributed to the deployment whose namespace holds its claim, as
this environment's deployment records name that namespace. A volume whose namespace
resolves to no deployment SHALL NOT be recorded, and SHALL NOT keep the window's other
volumes from being recorded.

The lookup SHALL be made for many volumes per round trip.

#### Scenario: A volume's usage appears under its deployment

- **WHEN** usage is reported for the owner of a deployment with volumes
- **THEN** each volume's usage is included under that deployment, its application and
  its product

#### Scenario: Platform volumes are not billed

- **WHEN** the pool holds volumes of the platform's own namespaces, such as the object
  store's data or the tenant database cluster's
- **THEN** none of them is recorded

#### Scenario: A volume of a bundled database

- **WHEN** a catalog app keeps its own database on a volume in its namespace
- **THEN** that volume is recorded under the app's deployment like any other

### Requirement: A deleted deployment's volumes stop accruing at deletion

The system SHALL NOT record a volume for a window that ends after its deployment was
deleted. Windows that ended before the deletion SHALL still be recorded, including when
they are recorded late.

#### Scenario: Volume teardown is not recorded

- **WHEN** a deployment is deleted at 14:20 and its volumes are removed some minutes
  later
- **THEN** no window ending after 14:20 is recorded for those volumes

#### Scenario: Catch-up still records the time before deletion

- **WHEN** recording was unavailable from 10:00, the deployment was deleted at 14:20,
  and recording resumes at 16:00
- **THEN** the windows 10:00–14:00 are recorded for its volumes, and 14:00–15:00 is not

### Requirement: Volume storage is priced and shown as its own resource

Volume size SHALL be priced at €0.000137 per GiB-hour (about €0.10 per GiB-month) for
windows starting on or after 2026-12-01. Usage reports, per account, across accounts and
through the operator CLI, SHALL include it unchanged in how they are requested. The
UI's breakdown by resource SHALL name it "Disk".

#### Scenario: A month of volume storage is priced

- **WHEN** a volume holds 1 GiB throughout a 730-hour period after 2026-12-01
- **THEN** its reported cost for the period is €0.10001

#### Scenario: Disk appears next to the other resources

- **WHEN** an owner views their usage broken down by resource
- **THEN** Disk is shown as a resource alongside CPU, Memory, Database and Object
  storage

#### Scenario: Provisioned size stays unpriced

- **WHEN** a report covers a period in which a mounted volume's provisioned size was
  also recorded by the container measurement
- **THEN** only the volume's used bytes are priced
