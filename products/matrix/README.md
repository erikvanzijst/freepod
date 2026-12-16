# Matrix / Tuwunel Helm Chart

Custom Helm chart for deploying [Tuwunel](https://matrix-construct.github.io/tuwunel/) in Caelus.

## Design intent

- Single-replica `StatefulSet` with persistent storage for RocksDB data.
- One domain value (`serverName`) drives both ingress host and Matrix `server_name`.
- Federation is expected via HTTPS `:443` + `.well-known` endpoints (no explicit `8448` service).
- Curated config surface with `extraEnv` for advanced overrides.
- [Element Web](https://github.com/element-hq/element-web) served at the hostname's root, locked to this homeserver.

## Quick test

```bash
helm lint ./products/matrix/chart
helm template matrix ./products/matrix/chart --set serverName=matrix.app.example.com
```

## Key values

| Value                           | Description                             | Default                            |
|---------------------------------|-----------------------------------------|------------------------------------|
| `serverName`                    | Matrix homeserver name and ingress host | `matrix.example.com`               |
| `image.repository`              | Tuwunel image repository                | `ghcr.io/matrix-construct/tuwunel` |
| `image.tag`                     | Tuwunel image tag                       | `v1.5.0`                           |
| `service.port`                  | Kubernetes Service port                 | `80`                               |
| `service.targetPort`            | Tuwunel container listen port           | `6167`                             |
| `ingress.enabled`               | Enable ingress creation                 | `true`                             |
| `ingress.className`             | Ingress class                           | `traefik`                          |
| `persistence.enabled`           | Enable persistent data                  | `true`                             |
| `persistence.size`              | Data PVC size                           | `10Gi`                             |
| `persistence.storageClassName`  | StorageClass (`null` = cluster default) | `null`                             |
| `registration.token`            | Static registration token               | `""`                               |
| `registration.tokenSecretRef.*` | Existing secret reference for token     | empty                              |
| `federation.enabled`            | Enable federation behavior in Tuwunel   | `true`                             |
| `auth.enabled`                  | Sign in with Freepod (with `protocol`)  | `false`                            |
| `auth.protocol`                 | `oidc` is the only protocol it speaks   | `header`                           |
| `auth.access`                   | Must be `listed` with SSO               | `anyone`                           |
| `trustedServers`                | Notary trusted key servers              | `["matrix.org"]`                   |
| `wellKnownSupport.contacts`     | `/.well-known/matrix/support` contacts  | `{}`                               |
| `wellKnownSupport.policies`     | Policy links in the same document       | `{}`                               |
| `extraEnv`                      | Extra container env entries             | `[]`                               |
| `elementWeb.enabled`            | Serve Element Web at `/`                | `true`                             |
| `elementWeb.image.tag`          | Element Web image tag                   | `v1.12.28`                         |

## Registration behavior

Without Sign in with Freepod, registration is enabled implicitly when any of
these is set:

1. `registration.token`,
2. `registration.tokenSecretRef.name` + `registration.tokenSecretRef.key`, or
3. `caelus.vars.secretName`, injected by Caelus. The token is then read from that
   Secret's `TUWUNEL_REGISTRATION_TOKEN` key, which the catalog declares as a
   required sensitive var so it never passes through Helm values.

If none is set, registration remains closed.

When `registration.token` is set (and `tokenSecretRef.name` is empty), the chart
creates a Secret automatically.

Set only one source at a time: inline token or existing secret reference.

## Sign in with Freepod

With `auth.enabled` and `auth.protocol: oidc`, Tuwunel signs people in through
the platform's OpenID Provider and nobody has a password:

- One identity provider, brand `freepod`, with the reconciler's issuer, client
  ID and client secret (read from `caelus.oidc.secretName`, never from values).
  Its `callback_url` is `/_tuwunel/sso/callback/freepod`: Tuwunel finds a
  provider by its brand when only one carries it, so the path is the same for
  every deployment, as the template's `auth.oidc.redirectPaths` must be.
- `authentication.login.with_password` is off, registration is closed and the
  registration token is ignored. New accounts come only from the provider.
- Naming is Tuwunel's default: a new account is named after the
  `preferred_username` claim (the person's Freepod handle), else the email's
  local part, else a generated ID, skipping any name already taken. A person
  is recognized by their subject from then on. The provider is not `trusted`:
  a trusted provider signs a new identity in to an existing account its claims
  name, which would hand `@alice` to the next `alice@` address.
- The first account Tuwunel creates becomes the server's admin, so the owner
  signs in once before adding anyone under Access. Nothing creates their
  account ahead of time: an untrusted provider never signs in to an account
  Tuwunel did not create through SSO.
- Element Web sends a visitor from its welcome page straight to Freepod
  (`sso_redirect_options.on_welcome_page`). Element X and other OAuth-aware
  clients register with Tuwunel's built-in OAuth server, which hands the user
  to the same provider, so Freepod sees only the one web callback.

The chart refuses `auth.access` other than `listed`, since Tuwunel creates an
account for whoever the provider admits. It also refuses an upgrade that
switches sign-in either way: with SSO, accounts have no passwords; without it,
password accounts cannot sign in. A release's mode is whether its StatefulSet
configures the `freepod` provider (`lookup`, so `helm template` skips the
check).

Tuwunel's sign-in and account pages all link `/_tuwunel/oidc/account.css`.
Under SSO the ingress routes that exact path to Element Web, which serves
`files/tuwunel-account.css` (Tuwunel's own stylesheet, copied from the release
the chart runs) followed by `files/freepod-account.css`, Freepod's skin with
fonts from the login host (`caelus.oidc.issuer`). The pages' wording and
buttons stay Tuwunel's. The chart lists `serverName` in
`authentication.oidc.approved_redirect_hosts`, so Element Web on the
deployment's own host signs in without Tuwunel's approval page ("Continue
sign-in"); every other client, Element X included, still registers and still
sees it. The host qualifies because the chart serves every path on it.

Removing someone from the Access list stops new sign-ins, but Tuwunel accepts
no back-channel logout, so their existing sessions keep working until the owner
deactivates the account in the admin room.

## Automatic well-known wiring

The chart always injects:

- `TUWUNEL_WELL_KNOWN__CLIENT=https://<serverName>`
- `TUWUNEL_WELL_KNOWN__SERVER=<serverName>:443`

This supports federation on a single hostname with TLS termination handled upstream.

`wellKnownSupport` becomes `/.well-known/matrix/support` through env vars, which
Tuwunel ranks above config files, including any a server admin layers in with
`!admin server reload-config`. The tenant is that admin, so env is what keeps the
platform's contacts in place.

## Element Web

Tuwunel has no web UI, so the ingress sends everything outside `/_matrix`,
`/_tuwunel` and `/.well-known/matrix` to a stateless Element Web Deployment.
Its `config.json` is rendered from `serverName` and:

- pins the homeserver and hides the server picker (`disable_custom_urls`);
- opens on the login form instead of Element's welcome page;
- turns off guest access, email/phone login, the integration manager and bug
  reports, none of which this deployment provides;
- turns off voice and video calls (`UIFeature.voip`, `element_call.disable`),
  since Tuwunel is deployed without TURN or MatrixRTC.

On phones, Element redirects the bare URL to its own mobile guide, which
recommends Element X and deep-links it to this server. That redirect is built
into Element and not configurable.

The image's nginx runs as a non-root user and defaults to port 80, so the chart
sets `ELEMENT_WEB_PORT=8080`. A startup hook in `/docker-entrypoint.d` pins nginx
to a single worker process, since it only serves static files.

## Upstream references

What a version upgrade has to review beyond the tag in
[`products/catalog/matrix/matrix.yaml`](../catalog/matrix/matrix.yaml), whose `upstream` block
detects new releases.

- **Release notes:** GitHub releases of `matrix-construct/tuwunel`.
- **Reference deployment:** `matrix-construct/tuwunel` at the release tags:
  the `docker` target in `docker/bake.hcl` (the published image: `FROM
  scratch`, `EXPOSE 8008 8448`, `ENTRYPOINT ["tuwunel"]`, `HEALTHCHECK`),
  `docs/deploying/docker-compose.yml` and its `with-caddy`/`with-traefik`
  variants (env vars behind a reverse proxy), `docs/deploying/docker.md`
  (health check, stopping during a migration),
  `docs/deploying/kubernetes.md` (probes, `terminationGracePeriodSeconds`),
  and `docs/deploying/container-security.md` (task limits, io_uring seccomp).
- **Images:** `ghcr.io/matrix-construct/tuwunel`; the catalog tag is the only
  Tuwunel image. Element Web is Freepod's own companion, pinned in the chart.

Pitfalls:

- The first boot after an upgrade runs a one-time database migration before
  the listener opens, and a kill part way through leaves a half-migrated
  database that no admin command repairs. New Freepod deployments start with
  an empty database, so this only bites if an existing deployment ever moves
  to a newer template.
- The reconciler's atomic Helm upgrade times out after 300s, so upstream's
  30-minute startup probe and stop grace don't fit: the chart caps them to
  that budget, and a longer migration rolls back to the old image.
- Since v1.9.0 the server will not start without a CA bundle; the published
  image includes one at `/etc/ssl/certs/ca-certificates.crt`.
- The database pool defaults to 2048 workers; on a node whose
  `podPidsLimit` is at or below that, startup fails with `EAGAIN`.
- Sign in with Freepod rests on `identity_provider` keys (`brand`,
  `client_id`, `callback_url`), `authentication.login.with_password`,
  `registration.displayname_suffix`, Tuwunel's default claim order for new
  account names, and the first account becoming admin
  (`registration.grant_admin_to_first_user`). Check release notes for renames
  and for changes to how a provider is found from the callback path or how new
  SSO accounts are named. Since 2.1.1 the provider's ID token must match the
  issuer, client, nonce and expiry or the sign-in is refused; the platform's
  broker sends a nonce, but a provider that omits it fails every sign-in.
  After rollout, sign in on a dev deployment and confirm the first account is
  `@<handle>` and an admin.
- `files/tuwunel-account.css` is a copy of `src/api/oidc/account/account.css`
  at the release in `image.tag`. Replace it with the new release's copy, and
  check Freepod's layer against changed markup on the approval, "Continue
  sign-in" and account pages.
- A release that lets admins change `well_known` settings at runtime (stored
  in the database rather than config), or that changes the env-over-file order,
  would let a tenant replace the platform's support contacts. Check the release
  notes for `well_known` and `config` changes, and after rollout confirm
  `/.well-known/matrix/support` still lists `abuse@freepod.eu`.

## Build and publish

Published to `oci://ghcr.io/erikvanzijst/freepod/charts/matrix` by
[`scripts/publish-charts.sh`](../../scripts/publish-charts.sh), which CI runs on
every merge to `master`: bump `version` in `chart/Chart.yaml` and that version
is published. To publish by hand, from the repository root:

```bash
./scripts/publish-charts.sh matrix
```

## Caelus product template

The product is curated: its template, including the values schema, lives in
[`products/catalog/matrix/matrix.yaml`](../catalog/matrix/matrix.yaml).
