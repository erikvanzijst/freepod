# Design

## Context

Container usage reaches the ledger only through OpenCost's allocation API, which
reads container requests and usage. OpenCost has no notion of pod overhead; its
"overhead" is node capacity minus allocatable. kube-state-metrics does export
`kube_pod_overhead_*`, but only to Prometheus. Under gVisor, the shim splits the
pod's whole cgroup across its containers, so measured container usage already
includes the sandbox; only the reservation was missing. See proposal.md for why
this matters.

## Goals / Non-Goals

**Goals:**
- Bill the sandbox's reservation through the existing OpenCost path, with no new
  metering code.
- Keep scheduling and the pod's cgroup bounds as they were.

**Non-Goals:**
- Correcting past ledger windows.
- Measuring the sandbox's real footprint per pod; the fixed 10m/80Mi stands.

## Decisions

### D1: Declare the sandbox on the main container, not the RuntimeClass

The sandbox's 10m and 80Mi are added to the main container's requests and to its
CPU and memory limits. The scheduler sees the same total, the pod-level limit
still leaves the sandbox room, and OpenCost prices it as an ordinary request.
Request and measured usage then describe the same thing.

Alternatives considered:
- **Top up in the usage sampler from `kube_pod_overhead_*`:** reads Prometheus
  beside OpenCost and merges the two in code, which is what using OpenCost was
  meant to avoid.
- **Synthesize a container request series with a Prometheus recording rule:**
  depends on how OpenCost builds allocations internally, would break silently on
  an upgrade, and bills the sandbox twice when usage exceeds requests.
- **Price it into the RAM rate:** overcharges every product that runs without a
  sandbox; covering the gap at today's sizes would take RAM to about EUR 6.

### D2: Each workload declares the quantities itself

The charts take a `sandbox` value, the office module has two locals, and build
Jobs have two constants. Quantity arithmetic in the charts is a template helper
that accepts any Kubernetes unit. There is no shared source for the 10m/80Mi; the
RuntimeClass comment names every place that declares it.

### D3: Build floors follow the Job

A sandboxed build's billable floor and its recorded requests and limits include
the sandbox, decided from `build_runtime_class` when the build is recorded.

## Risks / Trade-offs

- [The 10m/80Mi is declared in five places and can drift] → The RuntimeClass
  comment lists them; chart and build tests pin the sums.
- [Tenants see 80 MiB more in their app's requests] → It is part of the app's
  idle footprint, which requests are meant to track.

## Migration Plan

The rollout updated the workloads first and dropped the RuntimeClass overhead
last, so that no pod was ever under-reserved. Overhead is fixed when a pod is
admitted, so every pod recreated by the chart update kept the old overhead as
well as the new container requests: the sandbox is reserved twice until each pod
is recreated again. Removing the overhead first would have recreated each pod
once; the cost would have been 80 MiB of under-reservation for a pod restarted on
an old chart in the minutes before its deployment was updated, which was the
better trade. The doubled reservation affects scheduling headroom only, never
billing, and clears as pods are recreated.

Rollback: restore `overhead.podFixed` on the RuntimeClass and the previous chart
versions; the RAM rate is a separate change.
