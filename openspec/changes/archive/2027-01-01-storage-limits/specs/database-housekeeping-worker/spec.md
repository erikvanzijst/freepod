# database-housekeeping-worker Specification

## ADDED Requirements

### Requirement: The same process measures disks and buckets
The housekeeping process SHALL also read the sizes of the deployments' disks and buckets, as storage-fullness defines, on the same interval as the databases and as a task of its own. The number of requests it makes for them SHALL NOT depend on the number of deployments. It SHALL write only the sizes that changed.

#### Scenario: An idle app
- **WHEN** an app's disk has the same size as at the last measurement
- **THEN** nothing is written for it

#### Scenario: Sizes can't be read
- **WHEN** the metrics store doesn't answer
- **THEN** the failure is logged and quota measurement continues

#### Scenario: An environment without a bucket source
- **WHEN** no source of bucket sizes is configured
- **THEN** disks are still measured, and buckets keep having no size
