## Why

The `gvisor` RuntimeClass declares the sandbox's own 10m CPU and 80 MiB as
`overhead.podFixed`. The scheduler reserves it, but OpenCost prices containers
and never reads pod overhead, so the usage ledger records none of it. Across the
41 sandboxed pods running on 2026-12-20 that is about 3.2 GiB and 0.4 vCPU
reserved and never billed. For a minimal custom app (141 MiB requested), the
unbilled sandbox is 57% on top of what it is billed for. Pricing it into the
RAM rate instead would overcharge every product that runs without a sandbox.

## What Changes

- The `gvisor` RuntimeClass declares no overhead.
- Each sandboxed workload adds the sandbox's CPU and memory to its main
  container's requests and limits: the custom and appstudio charts (a `sandbox`
  value, applied when `runtimeClassName` is set), the office module's docservice
  and converter containers, and build Jobs.
- A sandboxed build's billable floor follows its Job's requests, so it includes
  the sandbox.

Scheduling and the pod-level cgroup bounds are unchanged: the sandbox is still
reserved and still bounded, only declared on a container. OpenCost then prices
it with the app, and no metering code reads pod overhead.

## Capabilities

### Modified Capabilities

- `tenant-sandbox-runtime`: the RuntimeClass no longer declares overhead;
  sandboxed workloads declare the sandbox in their own containers' requests and
  limits.

## Impact

- `tf/deps/sandbox/main.tf`, `tf/app/office/`, `products/custom/chart` (0.16.6),
  `products/appstudio/chart` (0.2.40), their catalog entries,
  `api/app/services/build_jobs.py`, `api/app/services/usage/builds.py`.
- Rollout order: publish the charts, apply the catalog and update every
  sandboxed deployment, deploy the API image (builds) and apply `tf/app`
  (office), then apply `tf/deps` to drop the RuntimeClass overhead. Overhead is
  fixed at pod admission, so pods created in between carry both, which reserves
  80 MiB twice but never too little.
