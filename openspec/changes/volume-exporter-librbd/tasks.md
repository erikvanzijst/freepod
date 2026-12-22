# Tasks

## 1. Logins and proof (Ansible repository and storage cluster)

- [x] 1.1 Add an Ansible playbook that creates one Ceph login per environment with the
  rights in design D3, and describe it in the storage runbook. Verify with each login:
  `rbd du` and reading metadata through a read-only open work on its own pool; a write, `ceph osd blocklist
  add` and the other environment's pool are refused; a second playbook run changes
  nothing.
- [x] 1.2 Reproduce the eviction in a throwaway pool that no exporter reads, with an
  ordinary user process as the volume's user, so no node's volumes are involved:
  - create a pool and a test image with the StorageClass's image features;
  - start a `librbd` process that writes to the image and so holds its lock, and pause
    it (`SIGSTOP`) for more than 30 seconds;
  - run `rbd du` with a read-only login. Verify that the lock's owner is unchanged and
    that the blocklist gained no entry;
  - list the pool through the dashboard. Verify that the process is now blocklisted.

  Keep the pool for task 3.1. If the dashboard doesn't cause the eviction, stop and
  revisit the proposal's premise.

## 2. Exporter and image

- [x] 2.1 Install Ceph's development packages in `.devcontainer/Dockerfile` per design D4,
  with a comment at the pin that names `daemons/Dockerfile` and the upgrade steps. Verify
  that the dev container builds and that a `go-ceph` program compiles in it.
- [x] 2.2 Replace the dashboard client and its parser with the reader in design D2, and
  the configuration with its variables. Remove `dashboard.go`, its tests and its
  recorded responses. Verify with `GOWORK=off go vet ./... && GOWORK=off go test ./...`,
  covering: claimed, unclaimed and unmeasured images; an image deleted during a refresh;
  one image that fails; an unreachable cluster ending within the timeout; and the
  required variables.
- [x] 2.3 Update `daemons/Dockerfile` per design D4, with the matching comment at its pin,
  and bump `daemons/VERSION`. Verify on the built image:
  - its Ceph version is the one in `.devcontainer/Dockerfile`;
  - every daemon other than the exporter is a static executable;
  - there is no shell;
  - a Trivy scan lists `librbd1` and `librados2` with their versions;
  - every copied library belongs to a package in the records.
- [ ] 2.4 Update the docs:
  - `daemons/volume-exporter/README.md`: configuration, running it by hand, and
    "Upgrading Ceph" per design D5;
  - `daemons/README.md`: the image's contents, and a link to those steps;
  - `AGENTS.md`: the usage paragraph no longer names the dashboard.

  Verify that following the README runs the exporter from the dev container.

## 3. Rollout

- [x] 3.1 Run the built image by hand:
  - against the throwaway pool, repeat task 1.2's paused process. Verify that its lock
    and the blocklist are unchanged. Then delete the pool, the test login and any
    blocklist entry the test left;
  - against the dev and prod pools. Verify that the volume count and every unmounted
    volume's size equal what the current exporter publishes, and that mounted volumes
    match `rbd du` taken at the same time. Record the duration and peak memory.
- [x] 3.2 Update Terraform: replace the `ceph_dashboard_*` variables with
  `ceph_monitors` and `ceph_volume_exporter_logins` (sensitive, keyed by workspace),
  update the Secret and the Deployment, set memory from task 3.1, and repoint
  `volume_exporter_image`. Let it run on the system nodes per design D6. Verify with
  `terraform validate`, and that a dev plan changes
  only the exporter.
- [x] 3.3 Once CI has published the image, apply dev. Verify that refreshes succeed, that
  the volume count matches the one before, and that the next hour's `volume_byte_hours`
  are recorded.
- [x] 3.4 On dev, evict the exporter from its node (cordon it, delete the pod, uncordon).
  Verify that it starts on another system node, that Prometheus scrapes it there, and that
  the volume count is the same.
- [x] 3.5 Apply prod, with the checks of task 3.3.

## 4. Remove the dashboard, and the upgrade procedure (Ansible repository)

- [x] 4.1 Write `howto/ceph-upgrade.md` and link it from the README and the storage
  runbook, per design D5. Verify that it names both Dockerfiles and the image variable,
  and that all three exist.
- [ ] 4.2 After a day of clean refreshes on dev and prod, confirm that nothing else logs
  in to the dashboard. Then disable the module, purge the package, and remove the role,
  playbook, vault entries and runbook section. Verify that the port is closed on every
  storage host, that Ceph's Prometheus metrics still arrive, that the cluster is healthy,
  and that a full playbook run doesn't bring the dashboard back.
- [ ] 4.3 Remove the `ceph_dashboard_*` values from `secrets.auto.tfvars`. Verify that dev
  and prod plans are clean, with no warnings about undeclared variables.
