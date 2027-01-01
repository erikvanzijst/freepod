# database-quota-enforcement Specification

## REMOVED Requirements

### Requirement: Thresholds escalate through warning, read-only and refusal
**Reason**: The emails about a database that fills up are now the same as for disks and objects, and storage-fullness defines them. What happens at 100% and 150% stays, as its own requirement here.
**Migration**: None. The email at 90% goes; those at 80% and 100% change their text.

## MODIFIED Requirements

### Requirement: Quota state is measured against logical database size
The system SHALL measure a deployment's usage as the logical size of its PostgreSQL
database and compare it against its allowance to derive a quota state of `ok`,
`warned`, `readonly` or `blocked`. Usage SHALL be compared as the rounded percentage of
storage-fullness.

#### Scenario: Usage below the warning threshold
- **WHEN** a database is measured at 79% of its allowance
- **THEN** its quota state is `ok`

#### Scenario: Measurement is recorded
- **WHEN** a deployment's usage is measured
- **THEN** the measured size and the time of measurement are recorded

### Requirement: Quota state is evaluated during reconcile as well as on the schedule
Reconciling a deployment SHALL evaluate and apply its quota state using the same
evaluation as the scheduled sweep, so that an allowance change takes effect without
waiting for the next sweep.

#### Scenario: An increased allowance takes effect immediately
- **WHEN** a read-only deployment's allowance is increased and the deployment is reconciled
- **THEN** read-only is cleared before the workload is deployed

#### Scenario: Reconcile does not grant a write window
- **WHEN** a deployment that is still over its allowance is reconciled
- **THEN** its read-only state is re-asserted rather than cleared

#### Scenario: Reconcile does not notify
- **WHEN** quota state is evaluated during a reconcile
- **THEN** no email about storage is sent

## ADDED Requirements

### Requirement: A full database becomes read-only, then refuses logins
The system SHALL place a database in read-only mode at 100% of its allowance, and refuse the role's login at 150%. Its state SHALL be `warned` from 80%. Percentages are the rounded ones of storage-fullness, which also defines the emails to the owner.

#### Scenario: Nearly full
- **WHEN** a database crosses 80% of its allowance
- **THEN** the quota state becomes `warned`

#### Scenario: Read-only at 100%
- **WHEN** a database reaches its allowance
- **THEN** it is placed in read-only mode
- **AND** the quota state becomes `readonly`

#### Scenario: Login refused at 150%
- **WHEN** a database exceeds 150% of its allowance
- **THEN** the deployment role's login is refused
- **AND** existing sessions for that role are terminated
- **AND** the quota state becomes `blocked`
