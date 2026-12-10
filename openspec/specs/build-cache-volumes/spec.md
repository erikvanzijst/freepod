# build-cache-volumes Specification

## Purpose

Builds keep BuildKit's state on a pool of node-local volumes, so that a deployment's next
build reuses its base images and earlier steps instead of rebuilding them from nothing,
without letting any state pass from one owner to another.

## Requirements

### Requirement: Builds run on a pooled state volume when one is free
A build SHALL run with its BuildKit state on a volume from a fixed-size pool when a pool
volume is free. When none is free, the build SHALL run with an empty state that is
discarded with the build, and SHALL start without waiting for a volume.

#### Scenario: A repeat build reuses its state
- **WHEN** a deployment is built again and the volume its previous build used is free
- **THEN** the build runs on that volume and steps whose inputs are unchanged are not executed again

#### Scenario: Every volume is busy
- **WHEN** a build starts while every pool volume is in use by another build
- **THEN** the build starts immediately with an empty state that is discarded when it ends

### Requirement: A volume is chosen by deployment, then unused, then least recently used
A build SHALL be given the free volume its deployment's previous build used. Failing that,
it SHALL be given a free volume that holds no tenant state. Failing that, it SHALL be given
the free volume whose last use is oldest.

#### Scenario: The deployment's own volume is preferred
- **WHEN** the volume a deployment's previous build used is free
- **THEN** the build is given that volume, even if older volumes are free

#### Scenario: A volume without tenant state before an evicted one
- **WHEN** the deployment has no free volume of its own and a free pool volume holds no tenant state
- **THEN** the build is given that volume

#### Scenario: The least recently used volume is reclaimed
- **WHEN** the deployment has no free volume of its own and every free volume has been used
- **THEN** the build is given the free volume whose last use is oldest

#### Scenario: Two projects of one owner do not evict each other
- **WHEN** an owner builds two deployments alternately and an older volume of a different owner is free
- **THEN** each deployment keeps reusing its own volume, and the older volume is the one reclaimed

### Requirement: State never passes between owners
A volume that held one owner's state SHALL NOT be given to a build of another owner. When
the volume chosen last held another owner's state, the build SHALL instead be given a new
volume that no tenant build has mounted, and the previous volume SHALL be deleted.

#### Scenario: Another owner's volume is replaced, not reused
- **WHEN** the volume chosen for a build last held a different owner's state
- **THEN** the build runs on a new volume, and the previous owner's volume is deleted

#### Scenario: The previous owner's data is removed outside the sandbox
- **WHEN** a replaced volume is deleted
- **THEN** its contents are removed by the platform outside any build sandbox, not by code running in a build

#### Scenario: Volumes of one owner's deployments are shared
- **WHEN** the volume chosen last held state of a different deployment of the same owner
- **THEN** the build reuses that volume as it is

### Requirement: A volume is reused only after a clean finish
A volume SHALL be reused only if the last build on it ended with the build container
exiting by itself and reporting a result, whether success or a failure in the project's
own build. After any other ending, the next build in that slot SHALL get a new volume.

#### Scenario: A failed project build leaves a reusable volume
- **WHEN** a build ends because the project's own build steps failed and the container reported that failure
- **THEN** the volume is reused by the slot's next build

#### Scenario: An interrupted build leaves no reusable volume
- **WHEN** a build ends by eviction, by its deadline, by its Job disappearing, or without its outcome ever being reported
- **THEN** the slot's next build runs on a new volume

### Requirement: A volume is used by one build at a time
A pool volume SHALL NOT be mounted by two builds at the same time, including a build whose
pod is still terminating.

#### Scenario: Concurrent builds get distinct volumes
- **WHEN** two builds run at the same time
- **THEN** they run on different volumes

#### Scenario: A terminating build keeps its volume to itself
- **WHEN** a build was ended without a clean finish and its pod is still terminating
- **THEN** no other build mounts that build's volume

### Requirement: Fresh volumes are seeded with the platform's base images
Each pool slot SHALL keep a spare volume, provisioned ahead of need and filled by a seed
build with the base images every build resolves. A seed build SHALL run only
platform-supplied input: no tenant source, no tenant code, no tenant credential.

#### Scenario: A first build skips the base images
- **WHEN** a deployment's first build is given a seeded spare
- **THEN** the build does not download or unpack the base images the seed already holds

#### Scenario: A seed holds nothing of any tenant
- **WHEN** a seeded spare is inspected before any build has used it
- **THEN** it contains only content derived from the platform's own seed input and public base images

#### Scenario: A spare that is not ready is not waited for
- **WHEN** a build needs a new volume and the slot's spare is missing, still seeding, or failed to seed
- **THEN** the build starts on a newly provisioned empty volume without waiting for a seed

### Requirement: Spares follow the current builder
A spare seeded by a builder version other than the current one SHALL be replaced by a
spare seeded by the current builder.

#### Scenario: A builder upgrade reseeds spares
- **WHEN** the builder image changes
- **THEN** each slot's spare is replaced by one seeded with the new builder's base images

### Requirement: Seeding never delays a tenant build
A seed build SHALL NOT count against the limit on concurrent builds. A seed build SHALL
start only while no tenant build is queued or running, and at most one seed build SHALL run
at a time.

#### Scenario: A queued build is not held back by seeding
- **WHEN** a tenant build is queued while a seed build is running
- **THEN** the tenant build starts as it would have without the seed

#### Scenario: Seeds wait for idle
- **WHEN** a spare needs seeding while a tenant build is queued or running
- **THEN** the seed starts only once no tenant build is queued or running

### Requirement: No volume outlives its purpose
Every pool volume SHALL be either a slot's current volume, a slot's spare, or deleted once
no running pod uses it, whatever point the platform stopped at while assigning, seeding, or
releasing volumes.

#### Scenario: Stopping after the decision, before the volume exists
- **WHEN** the platform records a build's volume and stops before the volume or the build's Job is created
- **THEN** the build fails as a build without a Job, and the slot's next build gets a new volume

#### Scenario: Stopping after the volume exists, before the Job
- **WHEN** the platform creates a build's volume and stops before creating the build's Job
- **THEN** the build fails, and the unused volume is deleted once a newer volume replaces it in that slot

#### Scenario: A build's outcome is recorded late
- **WHEN** recording a build's outcome fails and is retried on later passes
- **THEN** the volume stays assigned to that build until its outcome is recorded or its deadline passes, and no other build mounts it meanwhile

#### Scenario: A pool volume is removed by hand
- **WHEN** a slot's current volume no longer exists when it is next chosen
- **THEN** the build is given a new volume and runs without the lost state

### Requirement: Deleting a volume never interrupts a build
Deleting a pool volume SHALL take effect only once no running pod uses it.

#### Scenario: Deletion waits for the pod
- **WHEN** a volume is deleted while a pod that uses it is still running or terminating
- **THEN** the volume remains available to that pod until the pod has stopped, and is removed afterwards

### Requirement: Volume size is bounded by garbage collection
BuildKit state on a pool volume SHALL be garbage-collected between builds to a configured
maximum, and more aggressively when the node's free disk falls below a configured
threshold.

#### Scenario: A volume above its maximum is collected
- **WHEN** a build ends with the volume's state above the configured maximum
- **THEN** the state is reduced below the maximum before the volume is used again

#### Scenario: A full node disk shrinks volumes
- **WHEN** the node's free disk is below the configured threshold
- **THEN** garbage collection reclaims state until the threshold is met or only the reserved minimum remains

### Requirement: A deleted deployment's state is removed
When a deployment is deleted, every pool volume that any build of that deployment ran on,
since the volume was provisioned, SHALL be deleted once no build is using it.

#### Scenario: Sources do not outlive their deployment
- **WHEN** a deployment is deleted and a pool volume still holds its last build's state
- **THEN** that volume is deleted and its slot gets a new volume

#### Scenario: A sibling deployment's reuse does not keep the state alive
- **WHEN** a deployment is deleted after another deployment of the same owner reused the volume its build ran on
- **THEN** that volume is deleted all the same

### Requirement: A build can be run without the volume cache
A build requested without cache SHALL run on a new volume holding no state from any earlier
tenant build. That volume SHALL then serve as the deployment's volume for its later builds.

#### Scenario: A no-cache build starts clean
- **WHEN** a build is requested without cache
- **THEN** it runs on a volume that holds no state from any earlier tenant build

#### Scenario: The volume a no-cache build replaced is removed
- **WHEN** a no-cache build is given a slot whose volume held tenant state
- **THEN** that volume is deleted once no build uses it

#### Scenario: Later builds reuse the clean volume
- **WHEN** the deployment is built again after a no-cache build
- **THEN** that build is given the volume the no-cache build used, if it is free

### Requirement: The pool size is configurable and can be zero
The number of pool slots SHALL be a per-environment setting. With a size of zero, every
build SHALL run with an empty state discarded with the build. Shrinking the pool SHALL
delete the volumes of removed slots once no build uses them.

#### Scenario: The pool is disabled
- **WHEN** the pool size is zero
- **THEN** every build runs with an empty, per-build state, no seed build starts, and existing pool volumes are deleted once no build uses them

#### Scenario: The pool shrinks
- **WHEN** the pool size is lowered
- **THEN** the volumes of slots beyond the new size are deleted once no build uses them
