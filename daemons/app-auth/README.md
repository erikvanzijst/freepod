# app-auth — "Sign in with Freepod" for tenant apps and the platform

A deployment whose chart renders the app-auth middlewares and that has
`auth.enabled` (a user value, or a system value of its template) gets verified
identity headers (`X-Freepod-User`, `X-Freepod-Email`, `X-Freepod-Name`,
`X-Freepod-Username`) on every request, with Freepod's Keycloak as the identity
provider. A deployment whose template declares `auth.oidc.redirectPaths` and
that has `auth.protocol: oidc` is instead an OpenID Connect client of this
service. Either way, `auth.access: listed` admits only the owner, recognized by
the Keycloak subject their account is bound to, and the deployment's access
list, which the API edits. It has three roles:

- **The verifier** (`:8080/verify`) is Traefik's forward-auth endpoint for
  every auth-enabled app. It checks a host-bound session cookie, strips it and
  every platform cookie from the request, and sets the identity headers, or
  answers with a redirect to sign in (navigations) or `401` (everything else).
  Its address carries the deployment's public paths (`p`) and, optionally,
  whether the access list applies (`l=1`) and the app's name for the
  no-access page (`n`). It also serves
  `/.freepod/auth/{login,callback,logout}` on each app host, from inside
  forward-auth. A session names the Keycloak session it came from, and counts
  as none once that has ended. The per-request path reads the database only
  to refresh a listed host's access list, at most every 30 seconds; ended
  Keycloak sessions are read every 5 seconds in the background. Both keep
  their last copy through an outage, and signed-in requests fail until the
  ended sessions have been read once.
- **The broker** (`:8081`, public at `login.<domain>`) is the only party that
  talks OIDC to Keycloak, through one client per environment
  (`freepod-apps-{prod,dev}`) with one redirect URI. It checks that the host is
  an auth-enabled deployment, applies its access list when it is `listed`,
  asks for consent once per user and deployment, except from the owner whose
  record carries the signing-in subject, and hands the app host a
  single-use code bound to that host and to the browser that started signing
  in. Issuing a code ties an access list entry to the subject that first signs
  in with it, and queues the owner an `access.invitation_accepted` notice in the
  notification outbox. `preview-<label>.<rest>` signs in as the deployment at
  `<label>.<rest>`. Keycloak posts its back-channel logouts to
  `POST /backchannel-logout`, inside the cluster.
- **The provider** (also `:8081`, issuer `https://login.<domain>`) is an OpenID
  Provider for SSO-enabled deployments, under `/oidc/` plus discovery. It signs
  users in through the broker's Keycloak leg and consent, and has no client
  records: a client's ID is its deployment's ID, its secret is derived, and its
  redirect URIs are the template's declared paths on the deployment's
  hostname. The reconciler publishes each deployment's credentials in a
  Secret. ID tokens carry a `sid` per Keycloak session and client, and each
  sign-in is recorded against the Keycloak session, so that ending it sends
  the app a logout token for that `sid`. The API sends the logout tokens
  that end every session of someone an owner removes. Each code also yields a
  refresh token, sealed like the access tokens and stored nowhere. A refresh
  answers new tokens for the same sign-in, and only while its sign-in record
  exists, the deployment is still a client and, when `listed`, the access list
  entry that sign-in bound remains. It lasts 168 hours without use (the realm's
  SSO idle timeout) and never past 720 hours after `auth_time` (its maximum
  lifespan). Ending the Keycloak session it came from, by signing out of the
  dashboard or an app, cuts it off at the app's next refresh. Keycloak reports
  no session that expires idle, so a refresh token in use outlives that, up to
  the maximum lifespan.

**The platform host** (`APP_AUTH_PLATFORM_URL`'s host: `freepod.eu`,
`dev.freepod.eu`) is the dashboard and its API, behind the verifier like an app
but known from configuration, never from the database. The broker signs
browsers in to it without consent, access list or branding, and when
`APP_AUTH_PLATFORM_GROUP` is set (development: `freepod-dev`) only for members
of that group, read from the ID token's `groups` claim. Its sessions last 12
hours, so every renewal re-runs Keycloak's checks and the group gate. There,
and only there, the verifier also accepts a Keycloak access token in
`Authorization: Bearer` (the CLI's): RS256, signed by a key from the realm's
JWKS, the realm's issuer, `aud` naming `APP_AUTH_API_AUDIENCE`, `typ: Bearer`, a
verified email and the group. A bearer token decides the request alone.
Refusals follow RFC 6750: `401` with `error="invalid_token"`, `403` with
`error="insufficient_scope"` for the group, `401` without an error code for no
credential, and `503` while the keys have never been fetched. Unknown key IDs
refetch the keys at most every 30 seconds.

It also accepts the API's own tokens, which `POST /api/oauth/token` issues for a
deployment credential: issuer `<APP_AUTH_PLATFORM_URL>/api/oauth`, signed by
one of the PEM public keys in `APP_AUTH_PLATFORM_TOKEN_KEYS`, named by their
RFC 7638 thumbprint. A token's `kid` picks the issuer, and each issuer is
verified with its own keys only, so a realm key cannot vouch for the API's
issuer or the reverse. These keys are static, so this path never answers `503`;
an unparsable value stops app-auth at start, and an empty one accepts realm
tokens only. The API's tokens skip the group gate: the API knows no groups, and
a token comes only from a live deployment its owner created while signed in
through the gate.

Every identified request also carries `X-Freepod-Credential: session` or
`bearer`, and `X-Freepod-Scope`: `*` for sessions and realm tokens, whatever
the token's own `scope` claim says, and for the API's tokens their `scope`
claim (read by `scopeClaim`, which refuses `*`). The API authorizes on that
header. `X-Freepod-Delegate` is an API token's `azp` (`deployment:<uuid>`, read
by `delegateClaim`); no session or realm token carries it, whatever its own
`azp`. Public paths must be in canonical form (no dot or empty segments, no
encoded `/`, `\` or `.`).

**Logout** (`/.freepod/auth/logout?rd=…`) clears the app host's session, then
goes through the broker's `/logout` to Keycloak's end-session endpoint, so the
next sign-in asks for credentials and can pick another account. Keycloak
returns to the broker's `/signed-out` (the client's only post-logout redirect
URI), which forwards to the app host. Ending the Keycloak session, from an app
or the dashboard, signs the browser out of every app it used: header apps
within seconds, and OIDC apps that declare `auth.oidc.backchannelLogoutPath`
through one logout token each, sent in the background and never retried.

**Keycloak branding.** Every sign-in and sign-out tells Keycloak which app it
is for, in a signed `freepod_app` parameter: the deployment's own name and its
effective icon (its own, else its product's, served from `APP_AUTH_PLATFORM_URL`,
optional). Keycloak's Freepod provider shows it on that flow's pages and emails
([`tf/deps/keycloak/provider`](../../tf/deps/keycloak/provider)). The consent
page shows the same name and icon, with the hostname always beside the name,
since the owner chooses the name. When the deployment cannot be read, a sign-in
goes ahead branded by hostname alone.

Spec: [app-auth-verifier](../../openspec/specs/app-auth-verifier/spec.md),
[app-auth-broker](../../openspec/specs/app-auth-broker/spec.md),
[app-auth-chart-contract](../../openspec/specs/app-auth-chart-contract/spec.md),
[app-auth-data-model](../../openspec/specs/app-auth-data-model/spec.md),
[app-access-list](../../openspec/specs/app-access-list/spec.md),
[app-studio-access](../../openspec/specs/app-studio-access/spec.md),
[app-oidc-provider](../../openspec/specs/app-oidc-provider/spec.md),
[app-oidc-chart-contract](../../openspec/specs/app-oidc-chart-contract/spec.md),
[app-sign-out](../../openspec/specs/app-sign-out/spec.md),
[platform-authentication](../../openspec/specs/platform-authentication/spec.md) ·
Rationale: [app-authentication](../../openspec/changes/archive/2026-09-28-app-authentication/design.md),
[app-auth-owner-and-preview](../../openspec/changes/archive/2026-10-16-app-auth-owner-and-preview/design.md),
[app-oidc-provider](../../openspec/changes/archive/2026-10-26-app-oidc-provider/design.md),
[platform-auth-on-app-auth](../../openspec/changes/platform-auth-on-app-auth/design.md)

## Coupling

This service is coupled to five things outside its directory, deliberately and
each with a test that fails when one side moves:

1. **The charts' middlewares** (`templates/app-auth.yaml` in the `custom` and
   `appstudio` charts). Each must list `Cookie` plus exactly `identityHeaders`
   (`request.go`) in `authResponseHeaders`, strip the same set on every route,
   and leave `trustForwardHeader` unset. `api/tests/test_custom_chart.py` and
   `api/tests/test_appstudio_chart.py` read `identityHeaders` out of
   `request.go` and compare.
2. **Traefik's forward-auth behavior**: listed headers are deleted before being
   copied, non-2xx responses reach the browser with `Location` and
   `Set-Cookie`, and relative `Location`s are resolved against the *verifier's*
   address, which is why every redirect here is absolute. `traefik_test.go` runs
   the verifier behind the Traefik version the cluster runs (pinned there;
   bump it with the cluster's) and asserts all of it.
3. **The platform schema.** `store.go` hardwires its queries, and
   `tf/app/caelus/app-auth-bootstrap.sql` grants the `caelus_app_auth` role
   exactly the columns they name. `store_test.go` runs against the migrated test
   database as that role, created by that file.
4. **Keycloak's Freepod provider**, which verifies `freepod_app` with a key
   derived from this broker's Keycloak client secret (`brand.go`).
   `brand_test.go` and the provider's `VectorCheck`, run by the Keycloak image
   build, pin the same vectors.
5. **The platform's middlewares** (`tf/app/caelus/ingress.tf`): `strip-identity`
   first on every API route, and `platform-auth` listing `identityHeaders` plus
   `X-Freepod-Credential`, `X-Freepod-Scope`, `X-Freepod-Delegate` and
   `Authorization` in `authResponseHeaders` (the verifier never sets
   `Authorization`, so Traefik deletes the client's copy), with
   `trustForwardHeader` unset. `traefik_test.go` runs the same configuration.

## Keys

`APP_AUTH_SESSION_KEYS` is `id:base64,id:base64…`, current key first. The first
key seals; all keys open. Rotate by adding a new key in front, and drop the old
one after 7 days (the session lifetime). Replacing a key outright signs every
user out of every app. Values are sealed with AES-256-GCM, with the key derived
per purpose, so a broker flow cookie can never open as a session. The
provider's access tokens are sealed with the same keys, and the first key also
derives the `sid` apps see; a rotation leaves the `sid`s already given out as
they are.

The provider needs two more, and leaves its routes out unless both are set:

- `APP_AUTH_OIDC_CLIENT_KEYS`, the same format, derives every client secret
  (`api/app/services/app_auth_oidc.py` derives the same values; `client_test.go`
  and the API's test pin one shared vector). The first key derives; all keys
  verify. Rotate by adding a new key in front on both app-auth and the API,
  letting the reconciler republish every SSO deployment's Secret, and dropping
  the old key once every app has restarted with its new secret.
- `APP_AUTH_OIDC_SIGNING_KEYS` is PEM RSA private keys, current first. The first
  signs ID tokens, and the API signs logout tokens with it too;
  `/oidc/jwks` publishes them all, named by their RFC 7638 thumbprint
  (`oidc_test.go` and the API's test pin one shared vector). Rotate by adding
  a key in front on both, and drop the old one after five minutes (the ID
  token lifetime).

Terraform generates all three (`tf/app/app-auth`).

## Running the tests

```bash
cd daemons/app-auth
go test ./...
```

The store tests need `CAELUS_TEST_DATABASE_URL` (set in the devcontainer) and a
migrated database. `traefik_test.go` downloads the pinned Traefik release once,
checks its SHA-256, and caches it; set `TRAEFIK_BIN` to use a local binary,
or `-short` to skip it.

## Releasing

It ships in the shared daemons image; see [`daemons/`](../README.md). It
reaches the cluster only when `app_auth_image` in `tf/app/variables.tf` names a
new version of that image.
