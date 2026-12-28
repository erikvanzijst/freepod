# Spec Delta

## ADDED Requirements

### Requirement: Measuring a volume never affects its users

The exporter SHALL open every image read-only. It SHALL NOT acquire, request or break
an image's lock, and SHALL NOT cause any client of the storage cluster to be
blocklisted, whether or not the image's current user is responding.

#### Scenario: The volume's node has lost contact

- **WHEN** the client holding a volume's lock has been out of contact for longer than
  the storage cluster's watch timeout, and the exporter measures that volume
- **THEN** the volume's size is published
- **AND** the lock keeps its owner, and that client is not blocklisted

#### Scenario: A volume in use

- **WHEN** the exporter measures a volume that a pod is writing to
- **THEN** the pod's reads and writes continue without error

### Requirement: The exporter can only read its own pool

The exporter SHALL authenticate to the storage cluster with a login of its own, separate
per environment. The storage cluster SHALL allow that login to read its environment's
pool and the cluster's status, and SHALL refuse it everything else, including writes,
blocklisting a client, and reading another environment's pool.

The exporter SHALL NOT hold Kubernetes API access or a database credential. Published
sizes SHALL be reachable inside the cluster only.

#### Scenario: Another environment's pool is refused

- **WHEN** the dev exporter's login is used to read the prod pool
- **THEN** the storage cluster refuses it

#### Scenario: Blocklisting is refused

- **WHEN** the exporter's login is used to blocklist a client
- **THEN** the storage cluster refuses it

### Requirement: No single storage host is needed

The exporter SHALL be configured with the address of every storage monitor, and SHALL
keep refreshing while the storage cluster is available, without a restart or
reconfiguration. It SHALL be able to run on more than one node, and SHALL resume on
another when its node fails.

#### Scenario: One storage host is down

- **WHEN** one storage host is down and the storage cluster still serves I/O
- **THEN** the exporter's refreshes succeed

#### Scenario: The exporter's node fails

- **WHEN** the node the exporter runs on fails or is drained
- **THEN** the exporter starts on another node and publishes sizes again, without an
  operator's action

### Requirement: A failed refresh changes no published size

After a failed refresh, the exporter SHALL keep publishing the sizes and the volume
count from the last successful one. A size SHALL never be dropped or replaced by zero for
being old. A volume missing from a successful refresh SHALL stop being published.

The exporter SHALL publish when it last read the pool successfully, and how many
refreshes have failed.

#### Scenario: Storage cluster unreachable for a while

- **WHEN** the storage cluster cannot be reached for twenty minutes
- **THEN** the last known sizes stay published, and the failures and the time of the
  last successful refresh show the gap
- **AND** refreshes succeed again once it can be reached, without a restart

#### Scenario: A deleted volume disappears

- **WHEN** a volume is deleted and the next refresh succeeds
- **THEN** its size is no longer published

### Requirement: A refresh reads the whole pool or fails

A refresh SHALL succeed only when every image in the pool was read, was found to be
unmeasurable, or was deleted while the refresh ran. Any other error SHALL fail it. A
refresh SHALL end within a configured time when the storage cluster does not answer, and
SHALL then count as failed.

#### Scenario: A volume is deleted during a refresh

- **WHEN** an image is deleted after the refresh listed it and before it was read
- **THEN** the refresh succeeds without that volume

#### Scenario: One image cannot be read

- **WHEN** reading one image fails for any other reason
- **THEN** the refresh counts as failed, and the previous sizes of all volumes stay
  published

#### Scenario: The storage cluster does not answer

- **WHEN** the storage cluster accepts no connection
- **THEN** the refresh ends within the configured time and counts as failed

## MODIFIED Requirements

### Requirement: Storage cluster load is one listing per interval

The exporter SHALL read its pool once per refresh, at a configured interval that
defaults to 5 minutes. Its load on the storage cluster SHALL be set by that interval and
the number of volumes, not by how often it is scraped. Refreshes SHALL NOT overlap.

#### Scenario: Scrapes do not reach the storage cluster

- **WHEN** Prometheus scrapes the exporter several times within one interval
- **THEN** the pool is read at most once in that interval

## REMOVED Requirements

### Requirement: Failed refreshes keep the last known sizes

**Reason**: Its scenario describes the dashboard being unreachable.
**Migration**: Replaced by "A failed refresh changes no published size", with the same
rules, and "A refresh reads the whole pool or fails".

### Requirement: The exporter follows the active storage manager

**Reason**: The exporter no longer uses a storage manager's API.
**Migration**: Replaced by "No single storage host is needed".

### Requirement: The exporter holds read-only credentials and trusts a pinned certificate

**Reason**: There is no dashboard user or certificate any more. The storage cluster's own
login authenticates both sides and can be limited to one pool.
**Migration**: Replaced by "The exporter can only read its own pool".
