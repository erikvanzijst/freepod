# Nextcloud

A self-contained Nextcloud chart: it renders the Nextcloud application and a
bundled PostgreSQL database directly, on the official `nextcloud` and `postgres`
images. Its only dependency is Freepod's `ssh-sidecar` library chart, which adds
read-only file access to the data volume. Two platform features are opt-in
through values: [Sign in with Freepod](#sign-in-with-freepod) and
[Euro-Office](#euro-office) editing.

## What it deploys

| Component   | Object(s)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
|-------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Nextcloud   | Deployment `<release>-nextcloud` (+ SSH sidecar, + wait-for-DB init), Service `<release>-nextcloud` `:8080→80`                                                                                                                                                                                                                                                                                                                                                                                  |
| PostgreSQL  | StatefulSet `<release>-postgresql` on `postgres:17-alpine` + headless Service + Secret `<release>-db` (auto-generated password); data on PVC `data-<release>-postgresql-0`                                                                                                                                                                                                                                                                                                                                 |
| Data        | PVC `<release>-data` (plan-sized), mounted into the app via subPaths (`html`, `data`, `config`, `custom_apps`, `themes`, `tmp`)                                                                                                                                                                                                                                                                                                                                                                            |
| App secrets | Secret `<release>-app` (admin username + SMTP); Secret `<release>-admin` (generated admin password, standalone installs and SSO only — see [Admin password](#admin-password))                                                                                                                                                                                                                                                                                         |
| App config  | ConfigMap `<release>-config` (non-secret env via `envFrom`) + ConfigMap `<release>-hooks` (`before-starting` entrypoint hooks: `apps.sh` installs Calendar and Contacts, see [Calendar and Contacts](#calendar-and-contacts); `db-maintenance.sh` runs `occ db:add-missing-indices/columns/primary-keys` and `occ maintenance:repair --include-expensive` after each upgrade, clearing the "missing indices" and "mimetype migrations available" admin warnings, and rewrites the persisted `trusted_domains` from `NEXTCLOUD_TRUSTED_DOMAINS` so a hostname change takes effect — the image applies that variable at install time only) + ConfigMap `<release>-apache` (`hsts.conf` so Nextcloud's server-side HTTP-headers check sees HSTS, edge Traefik still owning the browser-facing header; `000-default.conf`, the image's default vhost with `ServerName https://<host>`, so Apache's own `/.well-known/caldav` and `carddav` redirects keep https behind the edge) |
| Ingress     | `<release>-ingress` (per-deployment TLS via `caelus.ingress.tls`)                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| File access | Service `<release>-ssh` only (`ssh-sidecar`); session rooted at `volume:/data`, the `data` subPath alone — the PVC root also holds `config/config.php`                                                                                                                                                                                                                                                                                                                                                                                                       |

With SSO on, ConfigMap `<release>-freepod-app` holds the chart's Nextcloud app
`freepod`, mounted read-only into `custom_apps`. With `nodePool` set, both pods
tolerate and prefer the nodes of that pool.

The bundled PostgreSQL password is generated on first install and reused from the
`<release>-db` Secret on upgrade, so it never rotates a live credential. Set
`postgresql.auth.password` to pin an explicit value instead.

## Calendar and Contacts

Core's `dav` app serves CalDAV and CardDAV; the Calendar and Contacts apps are
their web UI. The image's automated install skips the setup wizard that would
offer them, so `apps.sh` installs both from the Nextcloud app store on every
start, not only the first, so an instance without them gets them. An app
that was ever installed, whether enabled, disabled or removed, is the admin's
and the hook leaves it alone. A failed download is logged and retried on the
next start; one that runs past 90 seconds also skips the remaining app, so an
unreachable store delays startup by at most that.

The hook never updates them. On a new image `occ upgrade` updates enabled app
store apps and re-enables the ones it disabled as incompatible, when the store
offers a compatible release; otherwise they stay disabled until the admin
updates and enables them under Apps.

## Sign in with Freepod

With `auth.enabled` and `auth.protocol: oidc`, the chart needs the values the Caelus reconciler injects for an
OIDC-enabled deployment, and refuses to render without them:

- `caelus.oidc.issuer`, `caelus.oidc.clientId` and `caelus.oidc.secretName`
  (the Secret holding `OIDC_CLIENT_SECRET`), and
- `caelus.owner.subject` and `caelus.owner.email`, the owner who becomes an
  administrator.

Sign-in goes through Nextcloud's own OpenID Connect app, `user_oidc`. A
`before-starting` hook, `00-sso.sh`, installs it from the app store if it is
missing and, on every start, pins its `freepod` provider and turns off
Nextcloud's login form, so Log in goes straight to Freepod. A start where any of
that fails stops before Apache, since the instance would have no way in.

Accounts are keyed by the Freepod subject, unhashed, and take their email and
display name from Freepod on every sign-in. That is what lets `owner.php`
provision the owner's account into the `admin` group before they first sign
in. The install's own `admin` account has a generated password in
`<release>-admin` that nobody is given, and the hook keeps it disabled.

Nextcloud creates an account for whoever the provider admits, as `user_oidc`
intends, so the chart refuses SSO without `auth.access: listed`: the owner
invites people from the deployment's Access dialog, not from Nextcloud's Users
page. Groups, quotas and sharing stay Nextcloud's; the provider sends no groups.
An account created under Users is a local one, with a password and outside the
access list. A Freepod sign-in never merges into it, even with the same email,
and gets an account of its own.

Back-channel logout goes to the chart's own Nextcloud app, `freepod`
(`chart/files/freepod`, mounted read-only into `custom_apps`). It hands every
token to `user_oidc`, which verifies it and ends the sessions it names. A token
that also carries `freepod_access: "revoked"`, which the platform sends only
when someone is removed from the access list, makes it remove all of that
person's auth tokens too: browser sessions, app passwords held by desktop and
mobile clients, and remembered logins. The account and its files stay, so adding
the person back is enough for them to sign in again. Signing out of Freepod
ends only the browser session.

Changing the app's version in `appinfo/info.xml` makes Nextcloud require an
upgrade, so `00-sso.sh` runs `occ upgrade` when one is pending. The app declares
the Nextcloud majors it supports, like `user_oidc`; a new major needs
`max-version` raised first.

An upgrade that switches sign-in fails the render, in either direction: SSO
accounts are named after Freepod subjects and have no passwords, and
Nextcloud's own accounts cannot sign in through Freepod. A release counts as
SSO while it holds `<release>-freepod-app`, so a release from the catalog chart
counts as having its own accounts. A fresh install takes either.

### Desktop and mobile clients

A CalDAV, CardDAV or WebDAV client such as Thunderbird cannot sign in through
Freepod, and an SSO account has no password. The client authenticates with a
Nextcloud app password instead: under Personal settings → Security → Devices &
sessions, name the device and choose **Create new app password**. The dialog
shows the login to use with it, which is the account's Freepod subject, not an
email address.

![Nextcloud's New app password dialog, showing the login and the generated password](images/app-password.webp)

In Thunderbird's "New Calendar → On the Network" dialog, enter that login as
the username and the instance's address as the location, then paste the app
password when Thunderbird asks for it. Discovery from the bare hostname follows
`/.well-known/caldav`; the full endpoint, `https://<host>/remote.php/dav/`,
works too. Each device should get its own app password, so it can be revoked
on its own, and removing someone from the access list revokes all of theirs.

If sign-in ever breaks, the way in is `occ user:enable admin`, then
`/login?direct=1` with the password from `<release>-admin`. The next start
disables it again.

The catalog template's system values carry the whole `auth` block. Tenants
choose only `auth.enabled`, when they deploy (see
[User values schema](#user-values-schema)):

```yaml
auth:
  enabled: true
  protocol: oidc
  access: listed
  oidc:
    redirectPaths: ["/apps/user_oidc/code"]
    backchannelLogoutPath: /apps/freepod/backchannel-logout
```

Spec: [app-oidc-chart-contract](../../openspec/specs/app-oidc-chart-contract/spec.md),
[app-access-list](../../openspec/specs/app-access-list/spec.md).

## Euro-Office

With `office.enabled` in the system values, the reconciler makes the deployment
a tenant of the environment's shared Euro-Office Document Server and injects
`caelus.office.url`, the deployment's own editor address, and
`caelus.office.secretName`, the Secret holding its `OFFICE_JWT_SECRET`. The
chart renders the office parts only when all three are present.

The `office.sh` hook installs the connector, the app store's `eurooffice` app,
and enables it on every start. `office.config.php`, copied into `config/`,
gives it the Document Server's address and the secret from the environment.
The connector prefers settings saved in its admin page to those, so the hook
deletes any an admin saved. A failed install is logged and retried on the next
start; Nextcloud works without an editor.

## Manual install

```bash
helm dependency build products/nextcloud/chart
helm upgrade --install nextcloud products/nextcloud/chart \
  --namespace nextcloud --create-namespace \
  --set host=cloud.example.com
```

`image.tag` defaults to `<appVersion>-apache`. Set the `smtp.*` values for a
real deployment (defaults are dev-only). The `admin` password is generated on
first install; read it back with:

```bash
kubectl -n nextcloud get secret nextcloud-admin \
  -o jsonpath='{.data.NEXTCLOUD_ADMIN_PASSWORD}' | base64 -d
```

## Build and publish

Published to `oci://ghcr.io/erikvanzijst/freepod/charts/nextcloud` by
[`scripts/publish-charts.sh`](../../scripts/publish-charts.sh), which CI runs on
every merge to `master`: bump `version` in `chart/Chart.yaml` and that version
is published. To publish by hand, from the repository root:

```bash
./scripts/publish-charts.sh nextcloud
```

The published chart is then referenced from a Caelus product template:

| Field               | Value                                                                               |
|---------------------|-------------------------------------------------------------------------------------|
| Chart ref           | `oci://ghcr.io/erikvanzijst/freepod/charts/nextcloud`                               |
| Chart version       | `template.chart_version` in [`products/catalog/nextcloud/nextcloud.yaml`](../catalog/nextcloud/nextcloud.yaml) |
| User values schema  | see [User values schema](#user-values-schema) below                                 |
| Default Helm values | see [Default values (system_values_json)](#default-values-system_values_json) below |

## User values schema

Defines the form fields on the user-facing deployment dialog; the schema itself
is `template.values_schema` in
[`products/catalog/nextcloud/nextcloud.yaml`](../catalog/nextcloud/nextcloud.yaml). Everything else
(images, storage sizing, DB credentials, SMTP, TLS) is operator- or
plan-controlled and is not exposed. The tenant chooses the hostname, whether
people sign in with Freepod, and, without it, the admin password.

### Sign in with Freepod

`auth.enabled` is a checkbox, on by default and marked `x-caelus-immutable`:
the tenant chooses it when deploying and keeps it, because neither set of
accounts can sign in under the other mode, and the chart refuses the switch
anyway. Deployments that predate it hold `auth.enabled: false`, set when they
were moved onto a template that offers it. Spec:
[deployment-immutable-values](../../openspec/specs/deployment-immutable-values/spec.md).

### Admin password

The tenant signs in as `admin` (`system_values.admin.username`) with a password
they choose in the dialog, when Sign in with Freepod is off. It is
`NEXTCLOUD_ADMIN_PASSWORD`, marked `x-caelus-target: runtime` and
`x-caelus-sensitive: true`, and required when `auth.enabled` is `false` — the same
treatment as BookStack's, Lemmy's and PhotoPrism's admin passwords — so it is
encrypted at rest, write-only through every API surface, and never enters Helm
values. The chart reads the vars Secret with `envFrom`, ahead of `<release>-db`
and `<release>-config`, so no var can displace a credential or the config.

The image reads it only on first start, when it runs `occ maintenance:install
--admin-pass "$NEXTCLOUD_ADMIN_PASSWORD"`, and ignores it afterwards; the admin
changes it in Nextcloud itself (Personal settings → Security). Two constraints
follow from that command and from Nextcloud's own `password_policy` app:

- `minLength: 10` matches the app's default minimum. The install itself runs
  before the app is enabled and would accept less, but the admin could then
  never change it to anything as short.
- A leading hyphen is refused: Symfony console reads `--admin-pass -x…` as a
  missing value and the first install fails, crash-looping the pod.

A standalone `helm install` has no vars Secret, so the chart falls back to a
generated password in `<release>-admin` (or `admin.password` when set). That
Secret is emitted only in the standalone case and with SSO on, where nobody is
given it.

**Deployments created before chart 0.2.7** were installed with the template's
shared default password and hold no `NEXTCLOUD_ADMIN_PASSWORD` var. A tenant's
Edit stays on the deployment's own template, which does not declare the var, so
editing is unaffected. Moving one to a template that requires it is an
administrator action, and the platform validates the move against the new
template's `required`: the administrator must type a value, which is stored but
has no effect, because Nextcloud is already installed. It does not change the
password either; the shared default stays in place until an operator resets it
with `occ user:resetpassword admin`.

## Default values (system_values_json)

The admin configures a static default-values blob (`system_values_json`) on the
product template. It is merged over the chart's `values.yaml` for every
deployment created from that template, and is where operator-wide settings live —
SMTP, the admin account's username, a pinned image tag, Sign in with Freepod's
`auth` block, Euro-Office and the node pool. It is not where
per-tenant values (the hostname), plan-injected values (storage sizing), or the
auto-generated DB password go.

```json
{
  "image": {
    "tag": "32.0.6-apache"
  },
  "admin": {
    "username": "admin"
  },
  "smtp": {
    "host": "smtp.mailer.svc.cluster.local",
    "port": 25,
    "fromAddress": "nextcloud",
    "domain": "freepod.eu"
  },
  "auth": { "enabled": true, "protocol": "oidc", "access": "listed", "oidc": { ... } },
  "office": { "enabled": true },
  "nodePool": "tenant"
}
```

`image.tag` pins the Nextcloud release, including the `-apache` suffix (otherwise
it floats on `<appVersion>-apache`); leave `smtp.host` empty to disable mail.
`admin.username` names the first-run admin account. Its password is never a
system value: each tenant supplies their own (see [Admin password](#admin-password)).

## Upstream references

What a version upgrade has to review beyond the tag in
[`products/catalog/nextcloud/nextcloud.yaml`](../catalog/nextcloud/nextcloud.yaml), whose `upstream`
block detects new releases.

- **Release notes:** the `nextcloud/server` GitHub releases are only one-line
  pointers. The changelog is on the `nextcloud-releases/server` release with the
  same tag (`vX.Y.Z`).
- **Image source:** `nextcloud/docker`, directory `<major>/apache/`
  (`Dockerfile`, `entrypoint.sh`, `cron.sh`, `upgrade.exclude`,
  `config/*.config.php`), which is generated from `Dockerfile-debian.template`
  and `docker-entrypoint.sh` at the repository root. That repository has no
  per-release tags. `git log -- <major>/apache/Dockerfile` lists the
  "Runs update.sh" commits that bump `NEXTCLOUD_VERSION`, so diff from the
  commit that bumped to the current version to the one that bumped to the
  target.
- **Official chart:** `nextcloud/helm`, `charts/nextcloud`. Its `appVersion`
  names the release a chart version targets, and it can lag behind the image.
- **Major versions:** critical changes are listed at
  `https://docs.nextcloud.com/server/<major>/admin_manual/release_notes/upgrade_to_<major>.html`,
  and requirements (PHP, databases) at
  `https://docs.nextcloud.com/server/<major>/admin_manual/installation/system_requirements.html`.

Pitfalls:

- Nextcloud upgrades one major version at a time. An instance can't skip a
  major, and must be on the latest patch release of its current major before
  moving to the next (for example 32.0.6 → 32.0.15 → 33.x).
- The bundled PostgreSQL (`postgres:17-alpine`) doesn't follow Nextcloud's
  version. On a new major, check its supported database versions against it.
- The image's `config/*.config.php` files (S3, Swift, Redis, SMTP, …) only take
  effect when their environment variables are set. Check which ones this chart
  sets (`templates/configmap.yaml`) before calling a change to one of them not
  applicable.
- On a new major, check that Calendar and Contacts have app store releases
  compatible with it. Without one, `occ upgrade` disables them and nothing
  re-enables them (see [Calendar and Contacts](#calendar-and-contacts)).
- The `before-starting` hook (§ What it deploys) runs the post-upgrade repair
  steps. If upstream starts recommending a new one after upgrades, it belongs
  there.
- **`user_oidc` moves on its own.** The chart doesn't pin it: a new install gets
  the store's newest compatible release, a Nextcloud upgrade updates it, and the
  instance's admin can update it any time. The `freepod` app calls
  `LoginController::backChannelLogout(string $providerIdentifier, string $logout_token = '')`,
  which isn't public API. On every Nextcloud bump, check that method's signature
  in the `user_oidc` release that supports the new version, and that it still
  answers 200 only for a token it verified.
- **A new Nextcloud major** needs `max-version` in
  `chart/files/freepod/appinfo/info.xml` raised first: Nextcloud disables an
  app that doesn't declare its version, and `00-sso.sh` then fails the start.
- **A new Nextcloud major** also needs an app store release of `eurooffice`
  that supports it. Without one, `office.sh` can't enable it and the instance
  has no editor.
