# Proposal

## Why

The volume exporter reads volume sizes through the Ceph dashboard's REST API, and that
API can cut a node off from its volumes. To compute a size, the dashboard opens each
image read-write and tries to take its lock. If the lock's owner has been out of
contact for more than 30 seconds, Ceph takes the lock and blocklists the owner. A node
whose network drops briefly then loses every volume it has mounted from that pool,
even after the network returns.

This happened to a node running tenant apps on 2026-12-22. The API has no read-only
option. Ceph's own library has one, and it computes the same size.

## What Changes

- **The volume exporter reads Ceph directly.** It opens each image read-only through
  Ceph's `librbd`, using the Go bindings (`go-ceph`), and no longer calls the dashboard.
  The metrics, their names and labels, and the 5-minute interval stay the same, so the
  usage sampler, the ledger and prices don't change.
- **A Ceph login that can only read its own pool,** one per environment, replaces the
  dashboard users. It cannot take a lock, blocklist a client, or read the other
  environment's pool.
- **The shared `daemons` image also carries Ceph's client libraries** and the package
  records that let the nightly image scan report on them. It still has no shell and no
  package manager. The other daemons stay static binaries that load none of it.
- **The exporter runs on the system nodes** instead of the oldest, busiest one. If its
  node fails, Kubernetes moves it to another of the three.
- **The exporter's settings change.** **BREAKING** for operators: `ceph_dashboard_*`
  variables are replaced by the monitors' addresses and a login per environment.
- **A Ceph upgrade procedure is written down,** and one of its steps is moving the
  exporter's library to the new version.
- **The Ceph dashboard is removed** once both environments have switched, along with
  its users and certificate. Nothing else uses it.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `volume-size-exporter`: measuring a volume must never affect whoever is using it. The
  credential is limited to reading one pool. The requirements about dashboard managers
  and certificates go.
- `daemons-image`: the image may also contain the shared libraries a daemon needs, and
  must identify them to the image scan.

## Impact

- **Code:** `daemons/volume-exporter/` (the dashboard client is replaced),
  `daemons/Dockerfile`, `daemons/VERSION`.
- **Dev container:** gains Ceph's development packages, because the exporter's tests
  now compile against them, locally and in CI.
- **Dependencies:** `github.com/ceph/go-ceph`; `librbd1` and `librados2` from Proxmox's
  Ceph repository, at the cluster's version.
- **Terraform:** `tf/app` variables, and the exporter's Deployment and Secret.
- **Ansible repository:** the two logins, the Ceph upgrade procedure, and the removal
  of the dashboard role.
- **Image size:** 111 MB on disk (59 MB before) and 43 MB to download (23 MB
  before).
- **Docs:** `AGENTS.md`, `daemons/README.md`, `daemons/volume-exporter/README.md`.
- **Out of scope:** the node shutdown hang seen in the same incident.
