# platform-authentication Specification

## Purpose
How the platform's own host (the dashboard and its API) authenticates callers at the edge: browser sessions through app authentication, bearer tokens for non-browser clients, the development group gate, which API routes are public or outside authentication, and the identity the API receives.

## Requirements

### Requirement: The platform host is known by configuration

App authentication SHALL recognize each environment's platform host (`freepod.eu` in production, `dev.freepod.eu` in development) from its own configuration, compared case-insensitively. It SHALL NOT derive that host from the platform database, and no deployment record SHALL make the platform host behave as a tenant app or a tenant app behave as the platform host.

#### Scenario: Platform sign-in without any deployment record

- **WHEN** sign-in starts for `freepod.eu` on the production broker
- **THEN** the broker proceeds without consulting any deployment

#### Scenario: A deployment claiming the platform hostname

- **WHEN** a deployment record somehow carries the hostname `freepod.eu`
- **THEN** sign-in for `freepod.eu` still behaves as platform sign-in, with no consent page, no access list and no app branding

#### Scenario: The other environment's platform host

- **WHEN** the production broker is asked to sign a browser in to `dev.freepod.eu`
- **THEN** it refuses as for any host it does not serve, and does not redirect

### Requirement: Browsers sign in to the platform through app authentication

A browser SHALL authenticate to the platform host with an app-authentication session: sign-in through the environment's broker, a single-use code redeemed at `https://<platform host>/.freepod/auth/callback`, and a `__Host-freepod_session` cookie issued for the platform host. That session SHALL obey the same validity, cookie and sign-in completion rules as a header app's session, except that it SHALL expire 12 hours after it was issued.

#### Scenario: Signing in to the dashboard

- **WHEN** a browser without a session opens `https://freepod.eu/.freepod/auth/login?rd=/deployments`, and the user authenticates at the identity provider
- **THEN** it receives a `__Host-freepod_session` cookie for `freepod.eu` with no `Domain` attribute, and lands on `https://freepod.eu/deployments`

#### Scenario: A tenant session presented to the platform

- **WHEN** a valid session cookie issued for `milk-erik.freepod.app` is sent to `freepod.eu`
- **THEN** the request is treated as having no session

#### Scenario: A platform session presented to a tenant app

- **WHEN** a valid session cookie issued for `freepod.eu` is sent to an auth-enabled tenant app
- **THEN** the request is treated as having no session

#### Scenario: Platform session lifetime

- **WHEN** a platform session cookie issued 12 hours and one minute ago is presented
- **THEN** the request is treated as having no session

#### Scenario: Tenant session lifetime is unchanged

- **WHEN** a header app's session cookie issued 12 hours and one minute ago is presented to that app
- **THEN** the session is still valid

### Requirement: Platform sign-in shows no consent page and applies no access list

The broker SHALL NOT show a consent page and SHALL NOT record consent for the platform host. The platform is the first party to the user's account, not a tenant app. The broker SHALL NOT apply any access list there. It SHALL NOT send app branding to the identity provider for the platform host, so the identity provider shows its own Freepod pages.

#### Scenario: First dashboard sign-in

- **WHEN** a user signs in to `freepod.eu` for the first time
- **THEN** no consent page is shown, no consent is recorded, and a code is issued

#### Scenario: Identity provider pages for the platform

- **WHEN** the broker sends a browser to the identity provider for `freepod.eu`
- **THEN** the request carries no app-branding parameter

### Requirement: Development sign-in requires the development group

When the environment configures a required group, the broker SHALL issue a platform-host code only to a user whose ID token's `groups` claim contains that group. It SHALL refuse anyone else after they authenticate, with a page that names the environment and offers signing out, and without a code. Development SHALL require `freepod-dev`; production SHALL require no group. A missing `groups` claim SHALL count as no membership.

#### Scenario: Group member signs in to dev

- **WHEN** a member of `freepod-dev` signs in to `dev.freepod.eu`
- **THEN** a code is issued and the browser receives a platform session

#### Scenario: Non-member signs in to dev

- **WHEN** a user who is not in `freepod-dev` signs in to `dev.freepod.eu`
- **THEN** the broker shows a refusal page and issues no code

#### Scenario: No groups claim

- **WHEN** a user who belongs to no group signs in to `dev.freepod.eu`, so the ID token carries no `groups` claim
- **THEN** the broker refuses as for a non-member

#### Scenario: Production is not gated

- **WHEN** any user with a verified email signs in to `freepod.eu`
- **THEN** a code is issued regardless of group membership

#### Scenario: Tenant apps on dev are not gated by the group

- **WHEN** a user who is not in `freepod-dev` signs in to an auth-enabled tenant app in development
- **THEN** the group plays no part in the decision

### Requirement: Tokens of the API's issuer are exempt from the development group gate

A bearer token issued by the API's token endpoint SHALL NOT be refused for lacking the
development group. Such a token carries no `groups` claim; it can only be obtained with
the credential of a live deployment, which its owner created while signed in through
the gate.

#### Scenario: A studio on development

- **WHEN** a request to `dev.freepod.eu` carries a valid token issued by the API's token
  endpoint
- **THEN** the request reaches the API, although the token carries no `groups` claim

#### Scenario: The gate still applies to realm tokens

- **WHEN** a request to `dev.freepod.eu` carries a valid realm token without the
  `freepod-dev` group
- **THEN** it receives `403` with `error="insufficient_scope"`

### Requirement: Platform access is re-checked at every sign-in, at least every 12 hours

The group and the account's standing at the identity provider SHALL be checked when a platform session is issued, not on every request. Because a platform session expires after 12 hours, a user who is disabled at the identity provider or removed from the required group SHALL lose platform access no later than 12 hours after their last sign-in, without any operator action beyond the change itself. Taking access away sooner SHALL be done by ending the user's Keycloak sessions.

#### Scenario: Removed from the group

- **WHEN** a user with a valid `dev.freepod.eu` session is removed from `freepod-dev`, and nothing else happens
- **THEN** their session keeps working until it expires, at most 12 hours after it was issued, and the sign-in that follows is refused

#### Scenario: Disabled at the identity provider

- **WHEN** a user with a valid platform session is disabled in Keycloak, and nothing else happens
- **THEN** their session keeps working until it expires, at most 12 hours after it was issued, and the sign-in that follows does not issue a code

#### Scenario: Removed from the group and signed out

- **WHEN** an operator removes the user from `freepod-dev` and ends all of the user's Keycloak sessions
- **THEN** within 10 seconds the user's requests to `dev.freepod.eu` are treated as having no session, and signing in again is refused

#### Scenario: Expiry while the identity provider session lives

- **WHEN** a signed-in user's platform session expires while their Keycloak session is still alive, and the SPA makes an API request
- **THEN** the SPA signs the browser in again through redirects alone, without asking for a password

### Requirement: Ending a user's Keycloak sessions revokes platform access

A platform session SHALL be treated as absent within 10 seconds of the identity provider reporting, through back-channel logout, that the Keycloak session it was issued from has ended. Such a report is sent when the user signs out anywhere or an operator ends the user's sessions, and this SHALL be the means of taking platform access away immediately. A Keycloak session that ends by timing out sends no report; a platform session issued from it SHALL then last until its own expiry.

#### Scenario: Operator signs a user out

- **WHEN** an operator ends every Keycloak session of a user who holds a platform session
- **THEN** within 10 seconds that user's API requests receive `401`

#### Scenario: User signs out of a tenant app

- **WHEN** a user signs out of a tenant app, which ends their Keycloak session
- **THEN** within 10 seconds their platform session is treated as absent too

### Requirement: The platform host serves the reserved sign-in paths

Every request on the platform host under `/.freepod/auth/` SHALL be answered by the verifier, exactly as on a header app host, and SHALL NOT reach the UI or the API. The return target SHALL obey the same same-host rule.

#### Scenario: Login path is not served by the UI

- **WHEN** a browser requests `https://freepod.eu/.freepod/auth/login?rd=/`
- **THEN** the verifier answers with a redirect that starts sign-in, and neither the UI nor the API sees the request

#### Scenario: Open redirect on the platform host

- **WHEN** a browser requests `https://freepod.eu/.freepod/auth/login?rd=//evil.example/`
- **THEN** the return target becomes `/`

### Requirement: Bearer tokens authenticate on the platform host

On the platform host, a request that carries `Authorization: Bearer <token>` SHALL be authenticated by that token alone. The token SHALL be accepted only if it is a JWT, `iss` is either the realm's issuer or the API's token issuer (`https://<platform domain>/api/oauth`), it is signed by a key that issuer has (the realm's published keys, or the API's token keys the verifier is configured with), it has not expired, `typ` is `Bearer`, `aud` contains the environment's API audience, it carries `sub`, and `email_verified` is true with a non-empty `email`. A token signed by one issuer's key SHALL NOT be accepted under the other issuer.

#### Scenario: Valid CLI token

- **WHEN** a request to `/api/me` on `freepod.eu` carries an unexpired access token issued to `freepod-cli-prod` for a verified user
- **THEN** the request reaches the API with the token's subject, email and name as identity headers

#### Scenario: Valid token of the API's issuer

- **WHEN** a request to `/api/me` on `freepod.eu` carries an unexpired access token from `https://freepod.eu/api/oauth`, signed with one of the API's token keys
- **THEN** the request reaches the API with the token's subject, email and name as identity headers, `X-Freepod-Credential: bearer`, and the token's `scope` claim as `X-Freepod-Scope`

#### Scenario: Issuer and key that do not belong together

- **WHEN** a request carries a token whose `iss` is the API's token issuer but which is signed by a realm key, or whose `iss` is the realm's but which is signed by an API token key
- **THEN** the request is refused with `401` and `error="invalid_token"`

#### Scenario: Expired token

- **WHEN** a request carries an access token whose `exp` has passed
- **THEN** the request is refused and does not reach the API

#### Scenario: ID token presented as a bearer credential

- **WHEN** a request carries a realm-signed token whose `typ` is `ID`
- **THEN** the request is refused

#### Scenario: Token from another issuer

- **WHEN** a request carries a correctly signed token whose `iss` names a different realm
- **THEN** the request is refused

#### Scenario: Unverified email

- **WHEN** a request carries an otherwise valid token whose `email_verified` is false or absent
- **THEN** the request is refused

### Requirement: Bearer tokens must name this environment's audience

The verifier SHALL accept a bearer token only when its `aud` claim contains the environment's API audience: `freepod-prod` in production and `freepod-dev` in development. It SHALL NOT accept a token on the strength of any other audience, Keycloak's `account` audience in particular, because every token issued in the realm carries it.

#### Scenario: Token for the other environment

- **WHEN** a request to `freepod.eu` carries an access token whose `aud` names only `freepod-dev`
- **THEN** the request is refused

#### Scenario: A realm token without the API audience

- **WHEN** a request to `freepod.eu` carries an access token issued to Grafana's client, whose `aud` is `account`
- **THEN** the request is refused

### Requirement: Bearer failures follow RFC 6750

On the platform host, refusals on protected paths SHALL follow RFC 6750 §3: a `WWW-Authenticate: Bearer realm="freepod"` challenge, a plain-text body and no redirect. A token that does not verify gets `401` with `error="invalid_token"`, a verified token outside the required group `403` with `error="insufficient_scope"`, and no credential `401` without an error code. Tenant hosts' answers are unchanged.

#### Scenario: Unverifiable token

- **WHEN** a request to a protected API path carries `Authorization: Bearer garbage`
- **THEN** it receives `401` with `WWW-Authenticate: Bearer realm="freepod", error="invalid_token"`, a non-JSON body and no `Location` header

#### Scenario: Expired token

- **WHEN** a request to a protected API path carries an access token whose `exp` has passed
- **THEN** it receives `401` with `error="invalid_token"`

#### Scenario: Other authorization scheme on a protected path

- **WHEN** a request to a protected API path carries `Authorization: Basic …`
- **THEN** it receives `401` with `error="invalid_token"` and does not reach the API

#### Scenario: Valid token outside the group

- **WHEN** a request to `dev.freepod.eu` carries a valid token for a user whose `groups` claim lacks `freepod-dev`, or carries no `groups` claim
- **THEN** it receives `403` with `WWW-Authenticate: Bearer realm="freepod", error="insufficient_scope"` and a plain-text body naming `freepod-dev`

#### Scenario: No credential

- **WHEN** a `fetch` with neither a session cookie nor an `Authorization` header requests `/api/me`
- **THEN** it receives `401` with `WWW-Authenticate: Bearer realm="freepod"` and no `error` parameter

#### Scenario: A tenant app's refusal is unchanged

- **WHEN** a request without a session to a protected path of an auth-enabled tenant app is refused
- **THEN** the answer is the same as before this change, without a `WWW-Authenticate` header

### Requirement: A bearer token takes precedence over the session cookie

When a request on the platform host carries an `Authorization` header, the verifier SHALL decide it on that header alone and SHALL NOT consult the session cookie.

#### Scenario: Cookie and a bad token

- **WHEN** a request carries a valid platform session cookie and `Authorization: Bearer garbage`
- **THEN** it receives `401` with `error="invalid_token"`

#### Scenario: Cookie and a valid token for another user

- **WHEN** a request carries Alice's platform session cookie and a valid bearer token for Bob
- **THEN** the request reaches the API as Bob

### Requirement: A failed credential on a public path is anonymous

On a public path, a request whose `Authorization` header fails verification, or whose user fails the required group, SHALL reach the API with no identity headers instead of being refused, exactly as a request with an invalid session cookie does there.

#### Scenario: Stale token on the catalog

- **WHEN** a request to `GET /api/products` carries an expired bearer token
- **THEN** the request reaches the API with no identity headers

#### Scenario: Valid token on the catalog

- **WHEN** a request to `GET /api/products` carries a valid bearer token for Alice
- **THEN** the request reaches the API with Alice's identity headers

### Requirement: Signing keys that cannot be fetched are not a token failure

When the verifier cannot obtain the realm's published signing keys needed to check a bearer token, it SHALL answer the request `503`, and SHALL NOT answer `401` or `403`. A client then does not discard or refresh a credential that may be valid. A key ID the verifier has not seen SHALL cause it to fetch the published keys again before refusing the token, but no more than once every 30 seconds.

#### Scenario: Identity provider unreachable at startup

- **WHEN** the verifier has never obtained the realm's signing keys and a request to a protected path carries a bearer token
- **THEN** it receives `503`

#### Scenario: Key rotation

- **WHEN** the realm starts signing with a new key and a request carries a token signed with it
- **THEN** the verifier fetches the published keys, verifies the token and lets the request through

#### Scenario: Random key IDs

- **WHEN** many requests arrive within 30 seconds, each carrying a token naming a different unknown key ID
- **THEN** the verifier fetches the published keys at most once in that period, and refuses those tokens with `401` and `error="invalid_token"`

### Requirement: Bearer tokens are honored on the platform host only

The verifier SHALL derive identity from an `Authorization` header only on the platform host. On every tenant app host it SHALL neither verify nor act on that header, and SHALL leave it for the app exactly as the client sent it.

#### Scenario: Freepod token sent to a tenant app

- **WHEN** a request without a session carries a valid Freepod bearer token to a protected path of an auth-enabled tenant app
- **THEN** it is treated as a request without a session, and no identity header is set

#### Scenario: The app's own Authorization header

- **WHEN** a request with a valid session to an auth-enabled tenant app carries `Authorization: Basic …`
- **THEN** the app receives that header unchanged along with the session's identity headers

### Requirement: Bearer requests are exempt from the cross-origin rule

The rule that a state-changing request a page on another origin started carries no session SHALL apply to session-cookie authentication only. A bearer token is not sent by the browser on its own, so a bearer-authenticated request SHALL be decided by its token whatever its `Origin` or `Sec-Fetch-Site`.

#### Scenario: Cross-origin POST with a session cookie

- **WHEN** a `POST` to `/api/deployments` on the platform host carries a valid session cookie and `Sec-Fetch-Site: cross-site`
- **THEN** the verifier answers `401` and the API sees no request

#### Scenario: POST with a bearer token and an Origin

- **WHEN** a `POST` carries a valid bearer token and an `Origin` of another site
- **THEN** the request reaches the API with the token's identity

### Requirement: The API receives the app-authentication identity headers

A request that the platform edge authenticates SHALL reach the API carrying `X-Freepod-User` (the Keycloak subject), `X-Freepod-Email` (the verified email), `X-Freepod-Name` (the display name, percent-encoded UTF-8) and `X-Freepod-Credential` (`session` or `bearer`, naming how the caller authenticated). A session-authenticated request SHALL also carry `X-Freepod-Username` when the session holds a handle; a bearer-authenticated one SHALL NOT. An anonymous request SHALL carry none of these.

#### Scenario: Cookie session

- **WHEN** Alice (subject `3f2a…`, name `Alice Ångström`) calls `/api/me` with her platform session
- **THEN** the API receives `X-Freepod-User: 3f2a…`, `X-Freepod-Email: alice@example.com`, `X-Freepod-Name: Alice%20%C3%85ngstr%C3%B6m` and `X-Freepod-Credential: session`

#### Scenario: Same identity by bearer token

- **WHEN** Alice calls `/api/me` with a bearer token
- **THEN** `X-Freepod-User` and `X-Freepod-Email` carry the same values as for her session, and `X-Freepod-Credential` is `bearer`

#### Scenario: Anonymous public read

- **WHEN** an anonymous request asks for `GET /api/products`
- **THEN** the API receives no `X-Freepod-Credential` header

#### Scenario: Name falls back to the username claim

- **WHEN** a bearer token carries no `name` claim
- **THEN** `X-Freepod-Name` carries the token's `preferred_username`

### Requirement: The API resolves callers from the app-authentication headers

The API SHALL resolve the caller from `X-Freepod-User` and `X-Freepod-Email` under the existing caller-identity rules, and SHALL take the display name from `X-Freepod-Name`, percent-decoded. It SHALL accept that identity only together with an `X-Freepod-Credential` of `session` or `bearer`, and SHALL make the credential kind available to every endpoint and authorization dependency. It SHALL NOT read `X-Auth-Request-User` or `X-Auth-Request-Email`.

#### Scenario: Header from the old edge

- **WHEN** a request reaching the API carries only `X-Auth-Request-Email`
- **THEN** the API treats it as carrying no identity

#### Scenario: Identity without a credential kind

- **WHEN** a request reaching the API carries `X-Freepod-User` and `X-Freepod-Email` but no `X-Freepod-Credential`, or an unknown value in it
- **THEN** the API treats it as carrying no identity

#### Scenario: Name decoding

- **WHEN** a request carries `X-Freepod-Name: Alice%20%C3%85ngstr%C3%B6m`
- **THEN** the API's display name for the caller is `Alice Ångström`

### Requirement: Client-supplied identity headers never reach the API

Every route from the edge to the API, with or without authentication, SHALL remove every app-authentication identity header (as listed in the verifier's *Identity headers*, plus `X-Freepod-Jwt`), `X-Freepod-Credential`, `X-Freepod-Scope`, `X-Freepod-Delegate`, `X-Auth-Request-User` and `X-Auth-Request-Email` before forward-auth runs. The only values the API receives SHALL be those the verifier set.

#### Scenario: Spoofed credential kind

- **WHEN** an anonymous request to `GET /api/products` carries `X-Freepod-Credential: session`
- **THEN** the API receives no `X-Freepod-Credential` header

#### Scenario: Spoofed header on a public path

- **WHEN** an anonymous request to `GET /api/products` carries `X-Freepod-Email: admin@example.com`
- **THEN** the API receives no `X-Freepod-Email` header

#### Scenario: Spoofed header on a webhook

- **WHEN** a request to `/api/webhooks/example` carries `X-Freepod-User: 3f2a…`
- **THEN** the API receives no `X-Freepod-User` header

#### Scenario: Spoofed old header

- **WHEN** any request to the API carries `X-Auth-Request-Email: admin@example.com`
- **THEN** the API receives no `X-Auth-Request-Email` header

#### Scenario: Spoofed header alongside a session

- **WHEN** Alice's session request also carries `X-Freepod-User: <Bob's subject>`
- **THEN** the API receives only Alice's subject

#### Scenario: Spoofed delegate

- **WHEN** a session request carries `X-Freepod-Delegate: deployment:7c1e…`
- **THEN** the API receives no `X-Freepod-Delegate` header, and the caller acts as a
  person

### Requirement: Bearer tokens and platform cookies never reach the API

On every authenticated route to the API, the edge SHALL remove `Authorization` from the request, and the verifier SHALL remove every cookie whose name starts with `__Host-freepod_`.

#### Scenario: Token stripped

- **WHEN** a bearer-authenticated request reaches the API
- **THEN** it carries no `Authorization` header

#### Scenario: Session cookie stripped

- **WHEN** a session-authenticated request reaches the API
- **THEN** it carries no `__Host-freepod_session` cookie

### Requirement: The verifier states every authenticated caller's scopes

On the platform host, the verifier SHALL set `X-Freepod-Scope` on every request it authenticates: `*` for a session and for a token issued by the realm, and for a token from another issuer it accepts, that token's `scope` claim. Such a claim SHALL be a space-separated list of names, each matching `[a-z][a-z0-9:_-]*`; a token whose claim is missing, not a string, or holds any other name, `*` included, SHALL be refused with `401` and `error="invalid_token"`. The platform edge SHALL pass the header to the API only as the verifier set it.

#### Scenario: A session

- **WHEN** a session-authenticated request reaches the API
- **THEN** it carries `X-Freepod-Scope: *`

#### Scenario: A CLI token

- **WHEN** a request carrying a realm-issued access token reaches the API
- **THEN** it carries `X-Freepod-Scope: *`, whatever the token's own `scope` claim says

#### Scenario: A token of another issuer claims to be unrestricted

- **WHEN** a request carries a token of another accepted issuer whose `scope` claim is `*`
- **THEN** it is refused with `401` and `error="invalid_token"`

#### Scenario: Spoofed scope header

- **WHEN** a request carries `X-Freepod-Scope: admin` of its own
- **THEN** the API receives the value the verifier set, or none for an anonymous request

### Requirement: Public API paths are declared at the edge

The platform edge SHALL declare as public exactly the API paths whose endpoints need no caller, as anchored RE2 patterns matched against the path only, for every method. A request without identity to any other path SHALL NOT reach the API. A signed-in caller's request to a public path SHALL carry its identity.

#### Scenario: Anonymous catalog read

- **WHEN** an anonymous request asks for `GET /api/products/12`
- **THEN** it reaches the API with no identity headers

#### Scenario: Anonymous protected read

- **WHEN** an anonymous `fetch` asks for `GET /api/me`
- **THEN** it receives `401` and the API sees no request

#### Scenario: Public read on the gated environment

- **WHEN** an anonymous request asks for `GET /api/products` on `dev.freepod.eu`
- **THEN** it reaches the API, because the group gate applies only to authentication

#### Scenario: Query string cannot make a path public

- **WHEN** an anonymous request asks for `/api/me?x=/api/products`
- **THEN** it is treated as a request to a protected path

### Requirement: Only canonical paths can be public on the platform host

On the platform host, a request path SHALL be matched against the public patterns only when it is in canonical form. That means it has no `.` or `..` segment and no empty segment (`//`), a single trailing `/` excepted, and its raw form has no percent-encoded `/`, `\` or `.`. Any other path SHALL be treated as protected, whatever the patterns say.

#### Scenario: Dot segments behind a public prefix

- **WHEN** an anonymous request asks for `/api/static/../me`
- **THEN** it is treated as a request to a protected path

#### Scenario: Encoded separator behind a public prefix

- **WHEN** an anonymous request asks for `/api/static%2F..%2Fme`
- **THEN** it is treated as a request to a protected path

#### Scenario: Canonical public path

- **WHEN** an anonymous request asks for `/api/static/icons/nextcloud.svg`
- **THEN** it reaches the API with no identity headers

### Requirement: Unauthenticated requests to protected API paths

A request to a protected API path that carries neither a valid session nor an `Authorization` header SHALL NOT reach the API. A top-level browser navigation (as the verifier defines it) SHALL receive a `302` that starts sign-in with the original path and query as return target. Every other request SHALL receive `401` with `WWW-Authenticate: Bearer realm="freepod"`.

#### Scenario: SPA fetch without a session

- **WHEN** the SPA's `fetch` (`Sec-Fetch-Mode: cors`, `Accept: application/json`) requests `/api/me` without a session
- **THEN** it receives `401` with `WWW-Authenticate: Bearer realm="freepod"`, and the API sees no request

#### Scenario: Browser opens a protected API URL

- **WHEN** a browser without a session navigates to `https://freepod.eu/api/me`
- **THEN** it receives a `302` that starts sign-in with return target `/api/me`

#### Scenario: CLI without a credential

- **WHEN** a client sends `GET /api/me` with no cookie, no `Authorization` header, no `Sec-Fetch-Mode` and an `Accept` without `text/html`
- **THEN** it receives `401`

### Requirement: The edge and the API agree on public paths

Every public path pattern SHALL correspond to an endpoint that has no required-caller dependency, and every endpoint without one SHALL either match a public pattern or be routed outside authentication. Adding, removing or changing a public endpoint SHALL update the edge list in the same change.

#### Scenario: Comparing the lists

- **WHEN** the API's route table and the edge's public patterns are compared
- **THEN** no endpoint requiring a caller matches a public pattern
- **AND** no endpoint without a caller dependency is left unreachable to anonymous requests

### Requirement: Some API routes are outside authentication

`/api/webhooks`, `/api/registry/token` and `/api/oauth/token` SHALL be routed to the API without forward-auth, because their callers authenticate in the request itself. These routes SHALL receive no identity headers, and SHALL receive the client's `Authorization` header unchanged.

#### Scenario: Registry token exchange

- **WHEN** the node's container runtime requests `GET /api/registry/token` with `Authorization: Basic …`
- **THEN** the API receives that `Authorization` header unchanged and no identity headers

#### Scenario: Deployment token exchange

- **WHEN** a studio posts to `/api/oauth/token` with `X-Freepod-User` set and `Authorization: Basic …`
- **THEN** the API receives that `Authorization` header unchanged and no `X-Freepod-User` header

#### Scenario: Webhook

- **WHEN** a service posts to a path under `/api/webhooks` without any credential
- **THEN** the request reaches the API

#### Scenario: The verifier is down

- **WHEN** the verifier is unavailable
- **THEN** webhooks, registry token requests and deployment token requests are still served

### Requirement: The platform fails closed

If the verifier is unreachable or errors, no request to an authenticated API route SHALL reach the API. The UI SHALL keep serving, since it carries no authentication.

#### Scenario: Verifier down

- **WHEN** the verifier is unavailable and a request is made to `/api/me`
- **THEN** the edge answers with an error and the API sees no request

#### Scenario: Verifier has not read ended sessions

- **WHEN** the verifier has not yet read the ended Keycloak sessions since it started, and a request with a platform session cookie arrives
- **THEN** the request receives an error and does not reach the API

### Requirement: The SPA starts sign-in through the verifier

The SPA SHALL start sign-in and registration by navigating to `/.freepod/auth/login?rd=<path>`. `<path>` SHALL be the same-host path, including query, to return to, never an absolute URL.

#### Scenario: Landing call-to-action

- **WHEN** a visitor on the landing page chooses to sign up or sign in
- **THEN** the browser navigates to `/.freepod/auth/login?rd=%2F`

#### Scenario: Return to a deep link

- **WHEN** sign-in is started from `/apps/nextcloud?install=1`
- **THEN** the return target is `/apps/nextcloud?install=1`

### Requirement: The SPA recovers a lost session once

When an API request is answered `401` while the SPA had a signed-in user since its last successful identity check, the SPA SHALL navigate to sign-in, returning to the current path. It SHALL do so at most once per successful identity check, and SHALL otherwise show the public landing page.

#### Scenario: Session expired mid-use

- **WHEN** a signed-in user's platform session expires and their next API request receives `401`
- **THEN** the browser navigates to `/.freepod/auth/login` with the current path as return target

#### Scenario: Sign-in comes back without a session

- **WHEN** after that navigation the identity check still receives `401`
- **THEN** the SPA shows the landing page and does not navigate again

#### Scenario: Anonymous visitor

- **WHEN** a visitor who was never signed in loads the SPA and `/api/me` receives `401`
- **THEN** the SPA shows the landing page without navigating

### Requirement: The verifier states a platform-issued token's delegate

On the platform host, for a token from an issuer other than the realm, the verifier
SHALL set `X-Freepod-Delegate` to the token's `azp` claim. It SHALL NOT set the header
for a session or a realm-issued token, whatever that token's `azp`. The platform edge
SHALL pass the header to the API only as the verifier set it.

#### Scenario: A deployment credential's token

- **WHEN** a request carries a token of another accepted issuer with `azp`
  `deployment:7c1e…`
- **THEN** it reaches the API with `X-Freepod-Delegate: deployment:7c1e…`

#### Scenario: A CLI token

- **WHEN** a request carries a realm-issued access token, whose `azp` is the CLI's client
- **THEN** it reaches the API without `X-Freepod-Delegate`

### Requirement: A platform-issued token without a valid delegate is invalid

A token from an issuer other than the realm SHALL carry an `azp` claim of the form
`deployment:<uuid>`, the UUID in lowercase canonical form. A token whose claim is
missing, not a string, or of any other form SHALL be refused with `401` and
`error="invalid_token"`.

#### Scenario: A token of another issuer without a delegate

- **WHEN** a request carries a token of another accepted issuer without an `azp` claim
- **THEN** it is refused with `401` and `error="invalid_token"`

#### Scenario: A malformed delegate

- **WHEN** a request carries a token of another accepted issuer with `azp` `deployment:*`
- **THEN** it is refused with `401` and `error="invalid_token"`
