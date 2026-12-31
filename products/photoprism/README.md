# PhotoPrism — Freepod chart

A self-contained Helm chart for [PhotoPrism](https://www.photoprism.app/), a
self-hosted, AI-powered photo library. The chart renders the entire deployment
directly; its only dependency is Freepod's own `ssh-sidecar` library chart
(which provides read-only file access to the pictures).

## What it deploys

| Component | Object(s) |
|-----------|-----------|
| PhotoPrism (web/API) | Deployment `<release>-photoprism` (+ SSH sidecar, + wait-for-DB init, + `owner` init under sign-in), Service `:2342` |
| MariaDB | Deployment `<release>-mariadb` + PVC `mariadb-data` + Service `:3306` |
| Pictures | PVC `originals` (sized by the disk limit), mounted at `/photoprism/originals` |
| Derived data | PVC `storage`, mounted at `/photoprism/storage` (thumbnails, sidecars, backups, logs) |
| Credentials | Secret `<release>-db` (database), Secret `<release>-admin` (first-start admin password, standalone installs without sign-in only) |
| Ingress | `<release>-ingress` (per-deployment TLS via `caelus.ingress.tls`) |
| File access | Service `<release>-ssh` only (`ssh-sidecar`); session rooted at `volume:/originals` |

**The database is bundled rather than platform-provided.** PhotoPrism's only
database drivers are SQLite and MySQL/MariaDB, so the platform's relational
storage — which is PostgreSQL — cannot serve this product, and the chart ships
MariaDB itself. The `originals`, `storage` and `mariadb-data` PVCs use fixed
names (not release-prefixed) so an existing volume in the namespace is
re-adopted on upgrade rather than replaced by a fresh, empty one.

**The two data volumes are separate because upstream requires it:** the storage
tree must not live inside `originals`, or PhotoPrism indexes its own
thumbnails. Only `originals` is sized from the disk limit; `storage` holds derived
data whose footprint tracks thumbnail settings rather than the tenant's
allowance.

## How it runs

The container starts as **root**, and that is required rather than preferred:
the image's PID 1 is s6-overlay (`ENTRYPOINT ["/init"]`), which prepares `/run`
before handing off and exits when it cannot. A pod-level `runAsUser: 1000`
produces a container that fails to start, not one that runs unprivileged.

Unprivileged operation is configured through the image instead.
`PHOTOPRISM_UID`/`PHOTOPRISM_GID` are set to 1000, so the entrypoint performs
the setup that needs root, chowns `/photoprism/storage`, and then `setpriv`s
the application down to that uid. Capabilities are deliberately not dropped:
that chown and that uid switch need CHOWN, SETUID and SETGID, which are in the
default set and so ask nothing of Pod Security `baseline`. `fsGroup: 1000`
covers `originals`, which the entrypoint does not chown.

Probes use PhotoPrism's own endpoints. `/readyz` reports whether the server
finished initializing — it does not bind its port until schema migrations are
done, which is why the startup budget is 15 minutes. `/healthz` answers without
touching the database or the index, which is what makes it safe to restart on:
it cannot be starved by a long indexing or face-recognition pass.

## Accounts and roles

The published image is the Community Edition, and the chart is built around
what that edition allows. It has no user management: the admin page is a stub,
`/api/v1/users` does not exist, and accounts are added or changed only with the
`photoprism users` CLI. Roles cannot be assigned at sign-in either: an OIDC
sign-in only ever creates a guest (`PHOTOPRISM_OIDC_ROLE` and role mapping are
paid-edition features).

So the tenant is PhotoPrism's one administrator, its super admin, created on
first start from `PHOTOPRISM_ADMIN_USER`. Everyone else is a guest, and a guest
sees only what has been shared with it: nothing in the library, until it opens
an album's share link while signed in. That redeems the link into the account
(`User.RedeemToken`), and the album stays in the guest's library, including
photos added to it later, until the owner deletes the link. A guest can view,
search and like the photos in those albums, and cannot upload. The same link
works without an account, as a visitor session scoped to the album.

## Sign in with Freepod

`auth.enabled` with `auth.protocol: oidc` (the catalog's default, held from
creation with `x-caelus-immutable`) signs the owner in with their Freepod
account through PhotoPrism's own OIDC client. The callback is
`/api/v1/oidc/redirect`, and `PHOTOPRISM_OIDC_REDIRECT` sends an unauthenticated
visitor straight to Freepod; after signing out, PhotoPrism shows its own sign-in
page with a **Continue with Freepod** button instead.

PhotoPrism never links a sign-in to an existing account: it looks the account
up by provider `oidc` and the token's subject, and anything else is a new
account. So the `owner` init container makes the super admin that account,
with `photoprism users mod --auth oidc --auth-id <caelus.owner.subject>`. It
finds the super admin through `photoprism users ls` rather than by name, since
the account keeps the name it was created with, and skips the change once the
account is already an OIDC account: `users mod --auth` revokes every login
session of the account even when nothing changes, so running it on each start
would sign the owner out on every restart.

The account is named after `caelus.owner.handle`, falling back to
`admin.username`, and takes its email and display name from the token.
`PHOTOPRISM_OIDC_REGISTER` is on, so a person on the deployment's access list
gets a guest account at their first sign-in, named from `preferred_username`
or, without a handle, from their name or verified email. `auth.access` must be
`listed`, and the chart refuses to render otherwise: with `anyone`, every
Freepod account could make itself a guest.

The account has no password, so PhotoPrism disables its password and
two-factor settings. Sync apps and WebDAV clients use app passwords
(Settings → Account → Apps and Devices), which PhotoPrism issues to an OIDC
account without asking for a password.

The mode is fixed at install. The chart reads the live Deployment with
`lookup` and refuses to switch: an SSO install has no password to fall back to,
and an install with its own accounts has a local super admin that sign-in would
have to take over.

## The owner's password

Without Sign in with Freepod, the deploy dialog asks for the owner's own
**Username** and **Password** rather than for an "admin password". The catalog
requires them only when `auth.enabled` is false.

Both are applied when the account is created on first start and ignored after
that, and PhotoPrism offers no invite flow, so both are required from the
outset.

They travel by different channels, which is invisible in the dialog but matters
here. The username is an ordinary chart value (`admin.username`), because it
reaches the pod as `PHOTOPRISM_ADMIN_USER` and is not a secret. The password is
`PHOTOPRISM_ADMIN_PASSWORD`, marked `x-caelus-target: runtime` and
`x-caelus-sensitive: true` — the same treatment as Lemmy's admin password — so
it is encrypted at rest, write-only through every API surface, and never enters
Helm values, which are logged in full and persisted by Helm into an object in
the tenant's own namespace.

Neither can be changed by editing the deployment later: the template's
`system_values` still carry `admin.username: admin` as a fallback, and a
tenant's value overrides it, but PhotoPrism itself only reads either one when
it creates the account.

Requiring it is safe on later edits: vars are validated as the deployment's
**desired** state, so a var the request does not mention is carried forward
from its current value rather than treated as absent. An untouched password
field therefore satisfies `required` without being retyped.

A standalone `helm install` has no vars Secret, so the chart falls back to a
generated password in `<release>-admin`. That Secret is emitted **only** in the
standalone case without sign-in: under Caelus it would be a second, unused copy
of a credential that is write-only everywhere else, and under sign-in there is
no password at all.

PhotoPrism reads the value straight from its environment, so unlike Lemmy no
init container is needed to merge it into a config file. The database
credentials are applied after it in `envFrom`, so no var can displace them.

## Manual install

```bash
helm dependency build products/photoprism/chart
helm upgrade --install photoprism products/photoprism/chart \
  --namespace photoprism --create-namespace \
  --set image.tag=<tag> \
  --set host=photos.example.com \
  --set admin.password=choose-a-good-one
```

`image.tag` is required: pass the tag the catalog pins at
`template.system_values.image.tag`.

## Build and publish

Published to `oci://ghcr.io/erikvanzijst/freepod/charts/photoprism` by
[`scripts/publish-charts.sh`](../../scripts/publish-charts.sh), which CI runs on
every merge to `master`: bump `version` in `chart/Chart.yaml` and that version
is published. To publish by hand, from the repository root:

```bash
./scripts/publish-charts.sh photoprism
```

The published chart is then referenced from a Caelus product template:

| Field               | Value                                                       |
|---------------------|-------------------------------------------------------------|
| Chart ref           | `oci://ghcr.io/erikvanzijst/freepod/charts/photoprism`      |
| Chart version       | `template.chart_version` in [`products/catalog/photoprism/photoprism.yaml`](../catalog/photoprism/photoprism.yaml) |
| User values schema  | see [`products/catalog/photoprism/photoprism.yaml`](../catalog/photoprism/photoprism.yaml) |
| Default Helm values | see [`products/catalog/photoprism/photoprism.yaml`](../catalog/photoprism/photoprism.yaml) |

## Upstream references

What a version upgrade has to review beyond the tag in
[`products/catalog/photoprism/photoprism.yaml`](../catalog/photoprism/photoprism.yaml), whose
`upstream` block detects new releases.

- **Release notes:** GitHub releases of `photoprism/photoprism`, which link the
  fuller entry at `https://docs.photoprism.app/release-notes/`.
- **Reference deployment:** `https://dl.photoprism.app/docker/compose.yaml`.
  **The compose files in the repository are not it** — `compose.yaml`,
  `compose.latest.yaml` and `compose.mariadb.yaml` all say "FOR TEST AND
  DEVELOPMENT ONLY" and describe the contributor environment, including a
  non-default database port and a Traefik with its own certificates.
- **Runtime image:** `docker/photoprism/stonking/Dockerfile` (the production
  stage: `ENV`, `EXPOSE`, `WORKDIR`), plus `scripts/dist/entrypoint.sh` and
  `scripts/dist/entrypoint-init.sh`, which are where the uid switch, the chown
  and `PHOTOPRISM_INIT` actually happen. `docker/README.md` says which base is
  current. The published image moved onto this Ubuntu 26.10 base at 261223;
  its production stage is identical to the previous one
  (`docker/photoprism/resolute/Dockerfile`) apart from the base and labels.
- **Official chart:** `photoprism/photoprism-plus`, published from
  `setup/charts/plus/` and served at `https://charts.photoprism.app/photoprism`;
  its `appVersion` names the release a chart version targets.
- **Images:** one tag drives `docker.io/photoprism/photoprism`, and the plain
  dated tag is the one to pin: it keeps new deployments on the image family
  existing ones already run. Mind the labels, though. The published plain tag's
  image config records `DOCKER_ENV=prod` and `DOCKER_IMG=plus` and its labels
  say "PhotoPrism® Plus", while the repository's Dockerfiles record
  `DOCKER_IMG=ce` and the `-ce` tags are separate community builds, not
  aliases. `DOCKER_IMG` is only an identity the startup scripts carry —
  nothing in the application reads it — and the Plus features it stands for
  need an activation key this chart never sets, so the running edition behaves
  as the community one the chart is built around. The `-legacy`, `-jammy`,
  `-debian` and `armv7` variants are unmaintained by upstream's own
  statement.

Pitfalls:

- **Never set `runAsUser` on the application container, and do not drop its
  capabilities.** PID 1 is s6-overlay, which needs root to prepare `/run`;
  starting as a non-root uid fails with `/run belongs to uid 0 instead of
  <uid> … we're lacking the privileges to fix it`, and dropping CHOWN/SETUID/
  SETGID breaks the same startup path. The uid the application ends up running
  as is `PHOTOPRISM_UID`, never the pod security context.
- **Keep the image tag quoted.** Upstream versions are six-digit dates, so an
  unquoted `tag: 260919` parses as an integer and the chart's values schema
  rejects it. This applies to the catalog file the upgrade tooling edits.
- `PHOTOPRISM_INIT` is emptied on purpose. The image ships `"https"`, which
  installs packages over the network at first start; nothing a pod needs in
  order to boot should be fetched at boot. `PHOTOPRISM_DEFAULT_TLS` is off for
  the same reason — left on, the init step generates a self-signed certificate
  this deployment never serves.
- The MariaDB flags mirror upstream's reference compose (isolation level,
  character set, lock behavior). Only `--innodb-buffer-pool-size` is retuned,
  halved to 256M for density on a shared node; it is the largest single term in
  an idle instance's memory footprint. If upstream moves the MariaDB major
  version, the data directory needs `mariadb-upgrade`, which the chart requests
  with `MARIADB_AUTO_UPGRADE`.
- Database and admin credentials are generated once and then read back from
  their Secrets on every later render. Both seed state that cannot be changed
  afterwards — the MariaDB data directory and the admin account — so a value
  that drifted between releases would lock the deployment out of itself.
- Upstream is explicit that a hard memory limit causes restarts while indexing
  RAW images and panoramas, so the chart sets requests and no memory limit.
  `PHOTOPRISM_WORKERS` is pinned low instead of upstream's `auto`, which would
  give one tenant every core on the node.
