# BookStack — Freepod chart

A self-contained Helm chart for [BookStack](https://www.bookstackapp.com/), a
wiki that organizes documentation into shelves, books, chapters and pages. The
chart renders the entire deployment directly; its only dependency is Freepod's
own `ssh-sidecar` library chart (which provides read-only file access to the
uploads).

## What it deploys

| Component | Object(s) |
|-----------|-----------|
| BookStack (web) | Deployment `<release>-bookstack` (+ SSH sidecar, + wait-for-DB and setup inits), Service `:8080` |
| MySQL | Deployment `<release>-mysql` + PVC `mysql-data` + Service `:3306` |
| Uploads | PVC `uploads` (sized by the disk limit): `public/` at `public/uploads` (images), `storage/` at `storage/uploads` (attachments) |
| Credentials | Secret `<release>-db` (database, `APP_KEY`), Secret `<release>-admin` (first-start owner password, standalone installs only); with SSO, the reconciler's OIDC Secret (`caelus.oidc.secretName`) |
| Ingress | `<release>-ingress` (per-deployment TLS via `caelus.ingress.tls`) |
| File access | Service `<release>-ssh` only (`ssh-sidecar`); session rooted at `volume:/uploads` |

**BookStack publishes no image of its own.** Its docs list two community
images; this chart runs `solidnerd/bookstack`, which runs as uid 33 from the
start, serves one Apache process on 8080, and takes its configuration from the
environment only (it moves any `.env` aside at start). The LinuxServer image
was the alternative: s6 as root, nginx, php-fpm, memcached and a queue worker
in one container, and a `.env` persisted on its volume beside the environment.

**The database is bundled** at the MySQL version upstream's reference compose
runs; BookStack speaks MySQL/MariaDB only, so the platform's PostgreSQL
relational storage cannot serve it. The server is tuned down from its
defaults (see `mysql.args` in `values.yaml`): untuned it idles at ~490Mi for a
database of a few megabytes, tuned it runs at ~135Mi with a 1Gi limit as
headroom.

`APP_KEY` is generated once and read back from `<release>-db` on every later
render: it encrypts stored MFA secrets, so a key that changed would lock
anyone using MFA out.

## The owner account

BookStack is multi-user, but every account shares one set of shelves and
books, with roles on top. A deployment therefore has one owner, and the tenant
is that owner: their account carries their Freepod account's email and name
(`caelus.owner.email`, `caelus.owner.name`), and without Sign in with Freepod
the deploy dialog asks for a password.

The `setup` init container runs `bookstack:create-admin --initial`, which
rewrites the account BookStack's migrations seed (`admin@admin.com` /
`password`) with the owner's details. Once any other admin exists it exits 2
and changes nothing, which the chart treats as success, so later starts leave
the owner's own edits in BookStack alone.

The password is `BOOKSTACK_ADMIN_PASSWORD`, a sensitive runtime var, the same
treatment as PhotoPrism's and Lemmy's admin passwords: encrypted at rest,
write-only through every API surface, and never in Helm values. BookStack
itself never reads it. The template requires it only when Sign in with Freepod
is off. A standalone `helm install` has no vars Secret, so the chart falls back
to a generated password in `<release>-admin`, emitted only in that case.

## Sign in with Freepod

With `auth.enabled` and `auth.protocol: oidc`
([app-oidc-chart-contract](../../openspec/specs/app-oidc-chart-contract/spec.md)),
BookStack runs with `AUTH_METHOD=oidc` against the platform's OpenID Provider
(`caelus.oidc`): password sign-in and BookStack's own registration are gone,
and `AUTH_AUTO_INITIATE` sends the sign-in page straight to Freepod. Signing out
of BookStack lands on its own sign-in page with a button, not back at Freepod,
and leaves the Freepod session alone. The callback is `/oidc/callback`.

- **BookStack finds an account by its subject alone** (`external_auth_id`, the
  ID token's `sub`) and never links one by email: a sign-in whose email
  already belongs to an account without that subject fails with "A user with
  the email … already exists but with different credentials". So `setup`
  writes the owner account with `--external-auth-id` set to
  `caelus.owner.subject`, and the chart refuses to render without it.
- **BookStack creates an account for whoever the provider admits**, whatever
  its registration setting, so the chart refuses SSO without `auth.access:
  listed`. New accounts get the registration role, which BookStack leaves
  unset, so an account would have no role at all: `setup` names the seeded
  Editor role while the setting is absent, and the owner's own choice stands
  after that. An account an owner adds from BookStack's own Users page has no
  subject, so its person cannot sign in; owners add people from Access.
- **The mode is fixed at install.** Password accounts have no subject, and
  accounts made through Freepod have no password anyone knows, so the chart
  refuses an upgrade that changes `AUTH_METHOD` on the running Deployment.
- **BookStack has no back-channel logout.** Removing someone from Access stops
  their next sign-in; a BookStack session already open lasts until it expires,
  and API tokens keep working.

The catalog template offers "Sign in with Freepod (Recommended)", ticked by
default and marked `x-caelus-immutable`. Its system values carry the protocol,
access mode and callback but not `auth.enabled`, so a deployment that holds
none keeps its own accounts.

## Manual install

```bash
helm dependency build products/bookstack/chart
helm upgrade --install bookstack products/bookstack/chart \
  --namespace bookstack --create-namespace \
  --set image.tag=<tag> \
  --set host=wiki.example.com \
  --set admin.email=me@example.com \
  --set admin.password=choose-a-good-one
```

## Build and publish

Published to `oci://ghcr.io/erikvanzijst/freepod/charts/bookstack` by
[`scripts/publish-charts.sh`](../../scripts/publish-charts.sh), which CI runs on
every merge to `master`: bump `version` in `chart/Chart.yaml` and that version
is published. To publish by hand, from the repository root:

```bash
./scripts/publish-charts.sh bookstack
```

| Field               | Value                                                              |
|---------------------|--------------------------------------------------------------------|
| Chart ref           | `oci://ghcr.io/erikvanzijst/freepod/charts/bookstack`              |
| Chart version       | `template.chart_version` in [`products/catalog/bookstack/bookstack.yaml`](../catalog/bookstack/bookstack.yaml) |
| User values schema  | see [`products/catalog/bookstack/bookstack.yaml`](../catalog/bookstack/bookstack.yaml) |
| Default Helm values | see [`products/catalog/bookstack/bookstack.yaml`](../catalog/bookstack/bookstack.yaml) |

## Upstream references

What a version upgrade has to review beyond the tag in
[`products/catalog/bookstack/bookstack.yaml`](../catalog/bookstack/bookstack.yaml), whose
`upstream` block detects new releases.

- **Release notes:** `https://www.bookstackapp.com/blog/` (one post per
  feature release, with upgrade notices) and the GitHub releases of
  `BookStackApp/BookStack`. The image's `26.5.5` is BookStack's `v26.05.5`.
- **Reference deployment:** `docker-compose.yml` in `solidnerd/docker-bookstack`.
  **The MySQL tag there is the one `mysql.image.tag` tracks**, whatever
  release track it is on; their Renovate bot moves it.
- **Runtime image:** `Dockerfile`, `docker-entrypoint.sh` and `php.ini` in
  `solidnerd/docker-bookstack`: the uid, the port, the required environment,
  the migrate-at-start, and the PHP upload cap.
- **Application configuration:** `.env.example.complete` in BookStack's own
  repository lists every environment option; `app/Config/setting-defaults.php`
  shows which settings are UI-stored rather than environment-driven.
- **Requirements:** `https://www.bookstackapp.com/docs/admin/installation/`
  (PHP and MySQL/MariaDB minimums).

Pitfalls:

- **Rebuild tags are excluded.** The image occasionally republishes a release
  as `X.Y.Z-N` (e.g. `26.3.4-1`) to fix its own packaging; the catalog `match`
  skips those, so such a fix arrives with the next plain release.
- **Uploads above 10M fail.** The image's `php.ini` caps
  `upload_max_filesize`/`post_max_size` at 10M while BookStack defaults to 50;
  `uploadLimitMB` keeps BookStack's own limit at 10 so the UI states the real
  one. Check `php.ini` on each upgrade.
- **Sign in with Freepod leans on three upstream behaviors.** Check each
  release's `.env.example.complete` OIDC section, that `create-admin` still
  takes `--external-auth-id` without a password, and that OIDC sign-in still
  finds accounts by `external_auth_id` (`RegistrationService::findOrRegister`).
- **`create-admin` exit codes are part of the contract.** The setup script
  treats 0 and 2 as success. If upstream renumbers them, first starts fail or,
  worse, later starts rewrite the owner's account.
- **The upload subdirectories are fixed.** `public/` and `storage/` on the
  `uploads` volume are what the two subPath mounts and the SFTP session see;
  renaming them orphans existing uploads.
- **Keep sessions in the database.** The image's file driver keeps them in
  the container filesystem, so every restart would sign everyone out.
