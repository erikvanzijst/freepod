# volume-size-exporter Specification

## Purpose

Kubelet reports a volume's usage only while a pod mounts it. This capability reads
every persistent volume's allocated bytes from the storage cluster, mounted or not, and
publishes them to Prometheus for the usage sampler.

## Requirements

### Requirement: Each environment's volumes are read by its own exporter

Each environment SHALL run one volume size exporter that reads only that environment's
Ceph pool, the pool its tenant StorageClass provisions into.

The exporter SHALL consider exactly the images in that pool that carry the name of a
PersistentVolume and of the claim it is bound to, as recorded when the volume was
provisioned. Any other image SHALL be ignored.

#### Scenario: Another environment's pool is not read

- **WHEN** the dev exporter lists volumes
- **THEN** none of the prod pool's volumes are published by it

#### Scenario: An image without a claim is ignored

- **WHEN** the pool holds an image that names no PersistentVolume or claim
- **THEN** the exporter does not publish it

### Requirement: Usage is read whether or not a volume is mounted

The exporter SHALL publish each volume's allocated bytes as the storage cluster
computes them for the volume itself, excluding its snapshots. The reading SHALL NOT
depend on any pod mounting the volume.

A volume whose allocated bytes the storage cluster cannot compute SHALL NOT be
published, and SHALL be counted in a published total of unmeasured volumes.

#### Scenario: A stopped deployment's volume

- **WHEN** a deployment is stopped and no pod mounts its volume
- **THEN** the volume's allocated bytes are still published, at each refresh

#### Scenario: An unmeasurable volume is visible

- **WHEN** an image lacks the features its allocated size is computed from
- **THEN** it is left out of the sizes and counted as unmeasured

### Requirement: Storage cluster load is one listing per interval

The exporter SHALL read all of its pool's volumes in one listing per refresh, at a
configured interval that defaults to 5 minutes. Its load on the storage cluster SHALL
be set by that interval, not by how often it is scraped.

#### Scenario: Scrapes do not reach the storage cluster

- **WHEN** Prometheus scrapes the exporter several times within one interval
- **THEN** the storage cluster is listed at most once in that interval

### Requirement: The exporter follows the active storage manager

The exporter SHALL be configured with the address of every storage manager. It SHALL
use whichever answers the API, and move to another when it stops answering. A redirect
from a standby manager SHALL count as not answering.

#### Scenario: Manager failover

- **WHEN** the active storage manager fails and another takes over
- **THEN** the exporter's next refresh reads from the new active manager without a
  restart or reconfiguration

### Requirement: Sizes are published with a liveness signal

The exporter SHALL publish each volume's last read size, labeled with its
PersistentVolume, its claim and the claim's namespace. Once it has listed the pool
successfully since it started, it SHALL also publish the number of volumes it knows,
including when that number is zero.

#### Scenario: An environment with no volumes

- **WHEN** the exporter has listed a pool that holds no claimed volumes
- **THEN** it publishes a volume count of zero

#### Scenario: Started while the storage cluster is unreachable

- **WHEN** the exporter starts and cannot list the pool
- **THEN** it publishes no volume count and no sizes until a listing succeeds

### Requirement: Failed refreshes keep the last known sizes

After a failed refresh, the exporter SHALL keep publishing the sizes and the volume
count from the last successful listing. A size SHALL never be dropped or replaced by zero
for being old. A volume missing from a successful listing SHALL stop being published.

The exporter SHALL publish when it last listed the pool successfully, and how many
refreshes have failed.

#### Scenario: Dashboard unreachable for a while

- **WHEN** the storage manager cannot be reached for twenty minutes
- **THEN** the last known sizes stay published, and the failures and the time of the
  last successful listing show the gap

#### Scenario: A deleted volume disappears

- **WHEN** a volume is deleted and the next listing succeeds
- **THEN** its size is no longer published

### Requirement: The exporter holds read-only credentials and trusts a pinned certificate

The exporter SHALL authenticate as a storage dashboard user with a read-only role,
separate per environment. It SHALL NOT hold any Ceph key, Kubernetes API access or
database credential.

It SHALL accept only the dashboard certificates it is configured with. Published sizes
SHALL be reachable inside the cluster only.

#### Scenario: An unexpected certificate

- **WHEN** a storage manager presents a certificate the exporter was not configured with
- **THEN** the exporter sends it no credentials and counts the refresh as failed
