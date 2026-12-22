# daemons — the platform's Go daemons

Every Go daemon the platform runs, one directory and one Go module each, shipped
together in one image, `ghcr.io/erikvanzijst/freepod/daemons`, as `/<directory>`
on `scratch`. The image has no entrypoint: each consumer names its binary as the
container `command`, and pins its own exact version in `tf/app`.

- [`app-auth/`](app-auth/README.md): "Sign in with Freepod", `app_auth_image`
- [`bucket-exporter/`](bucket-exporter/README.md): bucket sizes from Garage,
  `bucket_exporter_image`
- [`notifier/`](notifier/README.md): delivers the notification outbox,
  `notifier_image`
- [`ssh-auth/`](ssh-auth/README.md): the SSH auth resolver, `ssh_resolver_image`
- [`volume-exporter/`](volume-exporter/README.md): persistent volume sizes from Ceph,
  `volume_exporter_image`

Spec: [daemons-image](../openspec/specs/daemons-image/spec.md)

All are static but `volume-exporter`, which loads Ceph's client libraries, so the
image also carries those and the package records an image scan needs to report on
them. **Upgrading the storage cluster's Ceph means moving these libraries too:**
[volume-exporter, Upgrading Ceph](volume-exporter/README.md#upgrading-ceph).

## Adding a daemon

Add a directory with its own `go.mod` and a `main` package at its root, and add
it to `go.work`. The Dockerfile and CI pick it up from there. Add its built
binary to `.dockerignore`.

## Testing

Each module builds and tests against its own `go.mod`; `go.work` is for editors.
`volume-exporter` also needs Ceph's development packages, which the dev container
has.

```sh
cd daemons/<name> && GOWORK=off go vet ./... && GOWORK=off go test ./...
```

## Releasing

Bump `VERSION`. CI publishes `daemons:<VERSION>` on merge to master
(`scripts/build-images.sh --daemons --skip-if-published`); a published version
is never re-pushed. It reaches a daemon only when that daemon's image variable
in `tf/app/variables.tf` names it and is applied.
