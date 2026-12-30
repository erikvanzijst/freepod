# usage-ledger-data-model Specification

## Purpose
Defines the durable record of what deployments consume: the catalog of quantities the
platform measures, the subjects those quantities are attributed to, and the rules that
make a sample trustworthy enough to bill from later.

## Requirements

### Requirement: Every recorded quantity is catalogued

The system SHALL maintain a catalog of measurable quantities. Each entry MUST declare
a unique name, the axis it belongs to, its unit, its kind (a value held across the
window, or an amount accrued within it) and its role (consumption, or an allowance
such as a request, limit or quota).

A sample MUST reference a catalog entry. A quantity that is not catalogued MUST NOT be
recordable. Adding a new quantity MUST NOT require changing the shape of the tables.

#### Scenario: An uncatalogued quantity is rejected

- **WHEN** a sample is written naming a quantity that has no catalog entry
- **THEN** the write is rejected

#### Scenario: A new quantity is added without schema change

- **WHEN** a new axis such as storage is introduced
- **THEN** its quantities are added as catalog entries and recorded against existing
  tables, with no change to table definitions

### Requirement: Subjects carry attribution, and it survives deletion

The system SHALL record each quantity against a subject: the thing that consumed it.
A subject MUST declare its kind and a reference that is stable for that subject's
lifetime, and MUST be unique on that pair.

A subject MUST carry the namespace it was observed in and, where one resolves, the
deployment that owns it. Attribution MUST remain resolvable after the deployment is
deleted. A subject that resolves to no deployment — a platform namespace — MUST still
be recorded, with no deployment attributed.

A subject MAY be a build rather than a container. A build subject's deployment is the one
the build belongs to, taken from the build's own record rather than from the namespace it
ran in, since builds run in a namespace shared by every deployment.

A subject MAY be a tenant database. A database subject's deployment is the one the
platform's record of that database names, rather than one resolved from the namespace it
was observed in, since every tenant database is served from one shared cluster. Its
reference is the database's name, which is unique to its deployment.

A subject MAY be an object storage bucket. A bucket subject's deployment is the one whose
identifier the bucket's name carries, confirmed against the platform's deployment
records, since every bucket is served from one shared object store. Its reference is the
bucket's name, `dep-<deployment id>`, which is unique to its deployment.

A subject MAY be a persistent volume. A volume subject's deployment is the one whose
namespace holds the volume's claim, as the platform's deployment records name that
namespace. Its reference is the PersistentVolume's name, which is unique to that volume,
and its namespace is the claim's. A volume in a namespace that resolves to no deployment
is not recorded.

Subject records MAY be updated as attribution improves; samples MUST NOT.

#### Scenario: Usage is attributed to the owning user

- **WHEN** usage is summed for a user over a period
- **THEN** every subject attributed to one of that user's deployments is included,
  whether a container in the deployment's namespace, one of its builds, its database,
  its bucket or one of its volumes

#### Scenario: A deleted deployment keeps its history

- **WHEN** a deployment is deleted and its usage is queried for a past period
- **THEN** the samples remain attributed to that deployment and its owner

#### Scenario: Platform overhead is recorded

- **WHEN** a namespace belongs to the platform rather than a tenant
- **THEN** its subjects are recorded with no deployment attributed, and its usage is
  queryable as unattributed overhead

#### Scenario: A re-created volume is a distinct subject

- **WHEN** a persistent volume is destroyed and a new one created for the same
  deployment
- **THEN** the new volume is recorded as a new subject, and both remain attributed to
  the same deployment through their namespace

#### Scenario: A build is attributed to its own deployment

- **WHEN** a build's usage is recorded
- **THEN** its subject is of kind `build` and attributed to the deployment the build
  belongs to, not to the shared namespace it ran in

#### Scenario: A database is attributed to its own deployment

- **WHEN** a tenant database's usage is recorded
- **THEN** its subject is of kind `database` and attributed to the deployment the
  platform's record of that database names, not to the shared cluster's namespace

#### Scenario: A bucket is attributed to its own deployment

- **WHEN** a bucket's usage is recorded
- **THEN** its subject is of kind `bucket`, its reference is the bucket's name, and it is
  attributed to the deployment that name carries, not to the object store's namespace

#### Scenario: A volume is attributed through its claim's namespace

- **WHEN** a persistent volume's usage is recorded
- **THEN** its subject is of kind `pv`, its reference is the PersistentVolume's name, and
  it is attributed to the deployment whose namespace holds its claim

### Requirement: Samples are window-aligned and self-describing

Each sample SHALL record the start of the window it covers, the length of that window,
and the time the measurement was taken. The window start MUST be aligned to the window
length.

A sample MUST be interpretable without reference to any other sample or to
configuration. Changing the sampling cadence MUST NOT invalidate or require rewriting
existing samples.

#### Scenario: Cadence changes without breaking history

- **WHEN** the sampling interval is changed by an operator
- **THEN** samples written before and after the change are both interpretable, and
  totals computed across the change remain correct

### Requirement: The ledger is append-only and idempotent

A sample SHALL be uniquely identified by its subject, quantity and window start.
Re-recording a window that is already present MUST leave the stored value unchanged
and MUST NOT raise an error.

Recorded samples MUST NOT be modified or deleted as part of normal operation.

#### Scenario: A replayed window changes nothing

- **WHEN** a window that has already been recorded is recorded again
- **THEN** the stored values are unchanged and the operation succeeds

### Requirement: Only complete, observed windows are recorded

The system MUST NOT record a window that is still in progress, and MUST NOT record a
partial window.

An absent sample MUST mean the quantity was not measured. A recorded zero MUST mean
the quantity was measured and found to be zero. The system MUST NOT record zero for a
window whose measurement was unavailable.

#### Scenario: The current window is not recorded

- **WHEN** sampling runs part-way through a window
- **THEN** that window is not recorded, and the most recent recorded window is the last
  complete one

#### Scenario: An unavailable measurement is absent, not zero

- **WHEN** the measurement source cannot answer for a window
- **THEN** no sample is recorded for that window, rather than a sample of zero

### Requirement: Quantities are recorded exactly, and carry no money

Recorded values SHALL be stored as exact decimal quantities. The system MUST NOT round
fractional measurements to integers, and MUST NOT require callers to apply a scale
factor to interpret a value.

The ledger MUST NOT store monetary amounts, rates or currency. What a quantity costs
is decided outside this record.

#### Scenario: A fractional measurement is preserved

- **WHEN** a measurement reports a fractional quantity
- **THEN** the stored value equals the reported value, without rounding

#### Scenario: Historical usage can be re-priced

- **WHEN** rates change and a past period is re-evaluated at the new rates
- **THEN** the recorded quantities are unchanged and support the new calculation

### Requirement: Daily totals always equal the samples

The system SHALL keep, beside the samples, the total of each additive quantity per
deployment and UTC day, so that a long period can be read without reading its samples.

A total MUST change in the same transaction as the samples it sums, whichever writer
recorded them, and MUST NOT count a replayed window twice. When a subject's deployment is
filled in or changed, the totals MUST follow. Totals hold quantities only, never money.

A report MUST be the same whether it is read from the totals or from the samples. A
period that starts, ends or changes price within a day MUST be read from the samples.

#### Scenario: A replayed window leaves the total unchanged

- **WHEN** a window that has already been recorded is recorded again
- **THEN** the day's total is unchanged

#### Scenario: A subject is attributed after it was measured

- **WHEN** a subject recorded with no deployment is later attributed to one
- **THEN** that deployment's daily totals include everything recorded for the subject

#### Scenario: A price changes during a day

- **WHEN** a report covers a day on which a rate takes effect after midnight
- **THEN** each of that day's samples is priced at the rate in effect at its window start

### Requirement: Consumption and allowance are recorded side by side

For each axis where an allowance exists, the system SHALL record both what was consumed
and what was allowed, as separate catalogued quantities against the same subject and
window, with two exceptions: object storage and volume storage.

Object storage SHALL record consumption only. Its allowance, the plan's storage quota
enforced by the object store, is constant per plan and derivable from the plan when
needed. Recording it every window would double the rows of the axis with the most
subjects.

Volume storage SHALL record consumption only. Its allowance, the claim's provisioned
size, is constant over the volume's life, and the container measurement already records
it while the volume is mounted.

#### Scenario: Requests and usage are both available

- **WHEN** a container's CPU and memory are recorded for a window
- **THEN** both the consumed quantities and the requested and limited allowances are
  recorded, and either can be summed independently

#### Scenario: Object storage records consumption alone

- **WHEN** a bucket's size is recorded for a window
- **THEN** one quantity is recorded for that subject and window, and no allowance

#### Scenario: Volume storage records consumption alone

- **WHEN** a volume's size is recorded for a window
- **THEN** one quantity is recorded for that subject and window, and no allowance

### Requirement: Both metric kinds reduce to one additive quantity

The system SHALL expose recorded samples as a single additive amount per sample,
derived from the metric's kind: a value held across the window is multiplied by the
window length, and an amount accrued within the window is taken as recorded.

#### Scenario: Mixed kinds sum correctly

- **WHEN** an amount is totalled for a subject over a period spanning both metric kinds
- **THEN** each sample contributes its amount without the caller needing to know which
  kind it was
