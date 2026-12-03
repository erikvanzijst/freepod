# Proposal

## Why

The platform has two authentication stacks. The dashboard and API sit behind oauth2-proxy, which forwards only an email and a subject. Tenant apps sit behind app-auth, which forwards subject, email, display name and handle and already does single sign-out. oauth2-proxy can't put a `name` claim into any header, so the API can't name people. For example, an access-list invitation can only say who sent it by email. Running the platform on app-auth gives one sign-in path, one session model and one sign-out path, and the API gets the full identity.

## What Changes

- app-auth treats the platform's own host (`freepod.eu`, `dev.freepod.eu`) as a third kind of host, next to header apps and OIDC apps. The host is recognized from app-auth's configuration and never looked up in the platform database.
  - **Sign-in.** The broker signs browsers in to the platform host through the same Keycloak client, code handoff and host-bound session as header apps. It shows no consent page, applies no access list and sends no app branding. In development it admits only members of the `freepod-dev` group, checked at sign-in.
  - **Bearer tokens.** On the platform host only, the verifier accepts a Keycloak access token in `Authorization: Bearer`. It checks signature, issuer, expiry, environment audience, token type, verified email and, in development, the group. Refusals follow RFC 6750 with a `WWW-Authenticate: Bearer` challenge: `401` with `error="invalid_token"` for a token that fails verification, `401` with no error code for no credential, and `403` with `error="insufficient_scope"` for a valid token whose user is outside the group. **BREAKING (CLI contract):** oauth2-proxy answered `403` and `401` for the first and last, and the CLI is changed to match.
  - **Credential kind.** Every authenticated request reaches the API with `X-Freepod-Credential: session` or `bearer`. `X-Freepod-Scope` is stripped at the edge and reserved for scoped API tokens in a later change.
- The apex `/api` routes, and a new apex `/.freepod/auth` route, use app-auth's verifier as their forward-auth. The public API reads move from oauth2-proxy's `skip_auth_routes` to the verifier's public-path patterns. Public reads now carry the caller's identity when the caller is signed in.
- `/api/registry/token` moves to an ingress without forward-auth, like `/api/webhooks`. Every ingress to the API removes client-supplied identity headers, oauth2-proxy's and app-auth's alike, before anything else runs.
- **BREAKING (edge→API contract):** the API reads `X-Freepod-User`, `X-Freepod-Email` and `X-Freepod-Name` instead of `X-Auth-Request-User` and `X-Auth-Request-Email`. During the switch it accepts either set, preferring `X-Freepod-*`. The old set is dropped once the switch is complete.
- **BREAKING (UI routes):** the SPA signs in through `/.freepod/auth/login?rd=<path>` and signs out through `/.freepod/auth/logout?rd=/`. The `/oauth2/*` endpoints go away.
  - After a session has expired, an API `401` sends the browser to sign in once instead of showing the landing page.
  - Signing out now passes through Keycloak's sign-out confirmation, as signing out of an app already does.
- **BREAKING (sessions):** dashboard sessions become app-auth sessions. A platform session lasts 12 hours from sign-in, and ends sooner when Keycloak reports its session ended through back-channel logout (a sign-out anywhere, or an operator ending the user's sessions). oauth2-proxy's one-minute refresh goes away. A user disabled in Keycloak or removed from `freepod-dev` loses access at their next sign-in, at most 12 hours later. While the Keycloak session lives, that sign-in is silent: the SPA re-signs in on a `401`. Ending the user's Keycloak sessions takes access away within 10 seconds. Tenant app sessions keep their 7 days. Everyone signs in again once at cutover; while the Keycloak session is alive this involves only redirects, no password.
- oauth2-proxy is removed:
  - its Helm release, the `forward-auth` and `oauth-errors` middlewares, and the `/oauth2` route;
  - its cookie secret and client-credential variables.
- The `freepod-prod` and `freepod-dev` Keycloak clients remain only as the audience the CLI's tokens name. They lose the browser flow, their redirect URIs and their one-minute token lifespan. `freepod-apps-dev` gains the `groups` scope.
- The invitation's "Name (email)" wording that this unblocks is **out of scope**; it is a follow-up change.
- A `suspended` flag on platform accounts, enforced on every authentication path, is **out of scope**; it is a separate change. So are scoped API tokens, for which this change only reserves the header.

## Capabilities

### New Capabilities

- `platform-authentication`: how the dashboard and the API authenticate callers at the edge. It covers:
  - browser sessions through app-auth on the platform host;
  - bearer tokens and the development group gate;
  - which API routes are public and which are outside authentication altogether;
  - the identity headers the API receives and how they are protected from spoofing;
  - how the SPA starts sign-in and reacts to a lost session.

### Modified Capabilities

- `app-auth-broker`:
  - serves the platform host without a database record, consent or access list, and applies the development group gate there;
  - the verifier may fetch the identity provider's published signing keys.
- `logout-ui`: production sign-out goes through `/.freepod/auth/logout` instead of `/oauth2/sign_out`.
- `oauth2-token-auth`:
  - the token audience is the environment's API audience, verified by app-auth instead of oauth2-proxy; no reference to `/oauth2/start`;
  - token errors follow RFC 6750 (`401 invalid_token`, `403 insufficient_scope`).
- `cli-authentication`: the client decides by the `WWW-Authenticate` challenge: refresh on `invalid_token`, stop on `insufficient_scope`.
- `keycloak-user-realm`:
  - `freepod-prod`/`freepod-dev` become audience-only clients, and their one-minute token lifespan is removed;
  - full scope stays off on every client and the audience clients define no roles, so only the CLI clients' audience scopes put an API audience into a token;
  - the groups claim used for gating now comes from the CLI clients and `freepod-apps-dev`.
- `keycloak-terraform-config`:
  - the oauth2-proxy credential maps are removed;
  - `freepod-apps-dev` carries the `groups` scope.
- `keycloak-google-identity-provider`: the clients through which Google sign-in is offered no longer include oauth2-proxy.
- `hostname-check-endpoint`: the public-route list it refers to is the platform's public-path list, not `skip_auth_routes`.
- `garage-s3-edge`: the omitted middleware is the platform's authentication middleware, not oauth2-proxy specifically.
- `platform-apex-edge`: framing headers cover `/.freepod/auth` instead of `/oauth2`.
- `freepod-tls-termination`: the OAuth2 endpoints are no longer an example of a router bound to `web`.
- `authorization-guards`, `admin-list-deployments-endpoint`, `mollie-webhook`, `parking-page`: these name the identity header the API reads, which becomes `X-Freepod-Email`.
- `oauth2-proxy-deployment`, `auth-header-integration`, `logout-infrastructure`: every requirement is removed. What still applies moves to `platform-authentication`.

## Impact

- **app-auth (`daemons/app-auth/`):**
  - platform-host branches in the verifier and broker;
  - an access-token verifier using the realm's published signing keys, fetched by the verifier;
  - a `groups` claim read from the ID token;
  - a 12-hour session lifetime for the platform host only;
  - RFC 6750 refusals with `WWW-Authenticate` on the platform host, and the `X-Freepod-Credential` header;
  - new configuration: platform host (from `APP_AUTH_PLATFORM_URL`, now required), API audience, optional required group.

  No database schema change.
- **API (`api/app/deps.py`):** identity is read from `X-Freepod-*`, with the display name percent-decoded, and accepted only with an `X-Freepod-Credential` the dependencies can see. `MIN_CLIENT_VERSION` is raised to the new CLI. Both header sets are accepted during the transition. Tests change accordingly.
- **UI:**
  - `useStartSignup`, `AppShell` sign-out and the request layer, for the `401` redirect and the signed-in marker;
  - in local development, `useAuthEmail` sends `X-Freepod-Email`.
- **Terraform:**
  - `tf/app/caelus/ingress.tf`: platform-auth middleware, `strip-identity` middleware, `/.freepod/auth` route, registry-token ingress;
  - `tf/app/login/` is removed;
  - `tf/app/main.tf` and `variables.tf`;
  - `tf/app/app-auth/`: new environment variables;
  - `tf/deps/keycloak-config/`: `clients.tf`, `scopes.tf`.
- **CLI (`cli/src/freepod/api.py`):** reads the RFC 6750 challenge instead of the old 401/403 inversion. Published at the prod cutover (dev is tested with a build from the branch), with the API's minimum client version (`api/app/client_version_gate.py`) raised to that release; App Studio's image carries the new CLI. The token audience is unchanged, so stored credentials keep working; users only upgrade the CLI.
- **Operations:** taking a user's access away becomes Keycloak's "Sign out" of all of that user's sessions. app-auth, still one replica, now fronts the dashboard and the API as well as tenant apps.
- **Docs:**
  - `api/README.md`: public endpoints;
  - `tf/app/README.md`, `tf/README.md`, `tf/deps/README.md`, `AGENTS.md`;
  - `daemons/app-auth/README.md`.
