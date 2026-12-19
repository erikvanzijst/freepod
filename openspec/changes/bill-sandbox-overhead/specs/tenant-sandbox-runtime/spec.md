## ADDED Requirements

### Requirement: Sandboxed runtime class without pod overhead

The cluster SHALL provide a RuntimeClass named `gvisor` whose handler is the
gVisor runtime. It SHALL NOT declare a pod overhead: the sandbox's own memory and
CPU are declared by each sandboxed workload instead, so they are priced with it.

#### Scenario: A pod requests the sandboxed runtime

- **WHEN** a pod sets `runtimeClassName: gvisor`
- **THEN** its containers run inside a gVisor sandbox, and the kernel they see
  reports itself as gVisor rather than the host kernel

#### Scenario: No overhead is added to the pod

- **WHEN** a pod using the `gvisor` RuntimeClass is admitted
- **THEN** its `spec.overhead` is empty

### Requirement: Sandboxed workloads reserve the sandbox in their own requests

A workload that runs under the `gvisor` RuntimeClass SHALL add the sandbox's own
CPU and memory, 10m and 80 MiB, to its main container's requests and to that
container's CPU and memory limits where it has them, so the scheduler reserves
the sandbox, the pod's cgroup bounds leave it room, and usage priced per
container includes it. A workload on the default runtime SHALL NOT add it.

#### Scenario: A sandboxed custom app

- **WHEN** the custom chart renders with `runtimeClassName: gvisor` and requests
  of 10m and 128Mi with an 8Gi memory limit
- **THEN** the app container requests 20m and 208Mi and is limited to 8272Mi

#### Scenario: The same app on the default runtime

- **WHEN** `runtimeClassName` is empty
- **THEN** the app container's requests and limits are the chart's own

#### Scenario: A sandboxed build

- **WHEN** builds run under the `gvisor` RuntimeClass
- **THEN** the build container requests 510m and 1104Mi, is limited to 4010m and
  6224Mi, and its usage is floored at those requests

## REMOVED Requirements

### Requirement: Sandboxed runtime class
**Reason**: OpenCost prices containers and never reads pod overhead, so overhead declared on the RuntimeClass is reserved but never billed. Replaced by "Sandboxed runtime class without pod overhead" and "Sandboxed workloads reserve the sandbox in their own requests".
**Migration**: Drop `overhead.podFixed` from the RuntimeClass only after every sandboxed workload declares the sandbox in its own containers (see the proposal's rollout order).
