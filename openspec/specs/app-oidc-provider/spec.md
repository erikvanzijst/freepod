# app-oidc-provider Specification

## Purpose

Defines the OpenID Provider the app authentication broker runs for tenant apps on its login host: which deployments are clients, how they authenticate, which redirect URIs it accepts, the authorization code flow with PKCE, and the tokens, claims and end-session behavior it offers.

## Requirements

### Requirement: One OpenID Provider per environment

The broker SHALL act as an OpenID Provider for tenant apps with issuer `https://login.freepod.eu` in production and `https://login.dev.freepod.eu` in development. It SHALL authenticate users only through its existing identity-provider client, and SHALL serve only its own environment's deployments.

#### Scenario: Cross-environment client

- **WHEN** the production provider receives an authorization request whose `client_id` is a development deployment's ID
- **THEN** it treats the client as unknown

### Requirement: Discovery metadata

The provider SHALL publish OpenID Connect discovery metadata at `<issuer>/.well-known/openid-configuration`. It SHALL name the authorization, token, userinfo, JWKS and end-session endpoints, all on the issuer's host. It SHALL advertise only the `code` response type, the `public` subject type, `RS256` ID token signing, the `client_secret_basic` and `client_secret_post` client authentication methods, and the `S256` code challenge method. It SHALL advertise `backchannel_logout_supported: true` and `backchannel_logout_session_supported: true`.

#### Scenario: Discovery

- **WHEN** a client fetches `https://login.freepod.eu/.well-known/openid-configuration`
- **THEN** it receives metadata whose `issuer` is `https://login.freepod.eu` and whose endpoints are all on that host

#### Scenario: Back-channel logout advertised

- **WHEN** a client reads the discovery metadata
- **THEN** it says back-channel logout is supported with session IDs

### Requirement: Every SSO-enabled deployment is a client

A deployment SHALL be a client of the provider exactly when it is not deleted, the template of the release it serves declares at least one valid path in the system value `auth.oidc.redirectPaths`, and that release sets both `auth.enabled: true` and `auth.protocol: oidc`: for each key, the release's user value when it sets one, otherwise the template's system value, otherwise the contract's default.

#### Scenario: Enabled by the user

- **WHEN** an authorization request names a deployment whose template declares `auth.oidc.redirectPaths` and `auth.protocol: oidc`, and whose serving release has the user value `auth.enabled: true`
- **THEN** the provider proceeds

#### Scenario: Template does not declare SSO

- **WHEN** a deployment's values set `auth.enabled: true` and `auth.protocol: oidc` but its template declares no `auth.oidc.redirectPaths`
- **THEN** the provider treats the client as unknown

#### Scenario: Enabled by the template

- **WHEN** a deployment's template sets `auth.enabled: true`, `auth.protocol: oidc` and `auth.oidc.redirectPaths` as system values and its user values say nothing about `auth`
- **THEN** the provider proceeds

#### Scenario: User value over the template's default

- **WHEN** a deployment's template sets `auth.enabled: true` as a system value and its user values set `auth.enabled: false`
- **THEN** the provider treats the client as unknown, as the chart renders SSO off

#### Scenario: Not yet rolled out

- **WHEN** a deployment's user values enable SSO but the release it serves does not
- **THEN** the provider treats the client as unknown

#### Scenario: Header authentication alone

- **WHEN** a deployment has `auth.enabled: true` and `auth.protocol` left at `header`
- **THEN** the provider treats the client as unknown, and header authentication is unaffected

#### Scenario: Deleted deployment

- **WHEN** a client authenticates at the token endpoint with the credentials of a deployment that has since been deleted
- **THEN** the provider answers `invalid_client`

### Requirement: Clients need no registration

A client's ID SHALL be its deployment's ID. No record other than the deployment, its release and its template SHALL be needed for it to be a client, and the identity provider SHALL hold no configuration for it.

#### Scenario: New deployment

- **WHEN** a deployment of a template that declares SSO is created with `auth.enabled: true` and `auth.protocol: oidc` and its release is applied
- **THEN** it is a client under its own deployment ID, and nothing changed in the identity provider

### Requirement: Client secrets are derived

A client's secret SHALL be derived from its client ID with a per-environment keyring that the platform and the provider share, so that no per-client secret is stored. The provider SHALL accept a secret derived with any key in the keyring, and SHALL compare secrets in constant time. The token endpoint SHALL accept the secret by HTTP Basic authentication or in the form body, and SHALL refuse a request that offers it both ways.

#### Scenario: Correct secret

- **WHEN** a client presents its derived secret at the token endpoint
- **THEN** the client is authenticated

#### Scenario: Another deployment's secret

- **WHEN** a client presents the secret derived for a different deployment
- **THEN** the provider answers `invalid_client`

#### Scenario: Key rotation

- **WHEN** a new key has been added in front of the keyring and a client still presents a secret derived with the previous key
- **THEN** the client is authenticated

### Requirement: Redirect URIs match exactly

The provider SHALL accept a redirect URI only when it equals exactly `https://<the deployment's hostname><path>` for a path in the serving release's template system value `auth.oidc.redirectPaths`, or exactly one of the URIs in the template system value `auth.oidc.nativeRedirectUris`. Redirect URIs SHALL NOT be taken from user values, and no other path, query or host SHALL be accepted. A request with a redirect URI the provider does not accept SHALL get an error page and no redirect.

#### Scenario: Declared callback path

- **WHEN** the template declares `auth.oidc.redirectPaths: ["/oidc/callback"]` and the deployment at `wiki-alice.freepod.app` requests `https://wiki-alice.freepod.app/oidc/callback`
- **THEN** the provider accepts the redirect URI

#### Scenario: Custom domain

- **WHEN** a deployment whose hostname is `wiki.example.com` requests `https://wiki.example.com/oidc/callback` and the template declares that path
- **THEN** the provider accepts the redirect URI

#### Scenario: Another path on the same host

- **WHEN** the deployment at `wiki-alice.freepod.app` requests `https://wiki-alice.freepod.app/shared/page`
- **THEN** the provider shows an error page and does not redirect

#### Scenario: Extra query

- **WHEN** a deployment requests `https://wiki-alice.freepod.app/oidc/callback?code=ATTACKER`
- **THEN** the provider shows an error page and does not redirect

#### Scenario: Another host

- **WHEN** a deployment requests `https://evil.example/oidc/callback`
- **THEN** the provider shows an error page and does not redirect

#### Scenario: Plain HTTP

- **WHEN** a deployment requests `http://wiki-alice.freepod.app/oidc/callback`
- **THEN** the provider shows an error page and does not redirect

### Requirement: Callback paths cannot leave the deployment's host

The provider SHALL honor an entry of `auth.oidc.redirectPaths`, and the value of `auth.oidc.backchannelLogoutPath`, only when it starts with `/` but not `//`, contains no `?`, `#`, `\` or control character, and the URI formed by joining `https://`, the deployment's hostname and the entry parses with a host equal to the deployment's hostname and no userinfo or port. It SHALL ignore any other entry and log it. A template whose redirect path entries are all ignored SHALL make no clients.

#### Scenario: Userinfo trick

- **WHEN** a template lists `@evil.example/cb` in `auth.oidc.redirectPaths`, and a request names `https://wiki-alice.freepod.app@evil.example/cb`
- **THEN** the provider ignores the entry and shows an error page without redirecting

#### Scenario: Host suffix trick

- **WHEN** a template lists `.evil.example/cb` in `auth.oidc.redirectPaths`, and a request names `https://wiki-alice.freepod.app.evil.example/cb`
- **THEN** the provider ignores the entry and shows an error page without redirecting

#### Scenario: Port trick

- **WHEN** a template lists `:443@evil.example/cb` in `auth.oidc.redirectPaths`
- **THEN** the provider ignores the entry

#### Scenario: Query in a declared path

- **WHEN** a template lists `/oidc/callback?next=/` in `auth.oidc.redirectPaths`
- **THEN** the provider ignores the entry

#### Scenario: No valid path

- **WHEN** every entry of a template's `auth.oidc.redirectPaths` is ignored
- **THEN** the provider treats its deployments as unknown clients

#### Scenario: Logout path off the host

- **WHEN** a template sets `auth.oidc.backchannelLogoutPath: "@evil.example/logout"`
- **THEN** the provider ignores it and sends that template's deployments no logout tokens

### Requirement: Native redirect URIs use private-use schemes

The provider SHALL honor an entry of `auth.oidc.nativeRedirectUris` only when its scheme is neither `http` nor `https` and is in reverse-domain form containing at least one `.`. It SHALL ignore any other entry and log it.

#### Scenario: Mobile app callback

- **WHEN** a template lists `app.immich:///oauth-callback` and the request names exactly that URI
- **THEN** the provider accepts the redirect URI

#### Scenario: HTTPS entry in the native list

- **WHEN** a template lists `https://collector.example/cb` in `auth.oidc.nativeRedirectUris`
- **THEN** the provider ignores the entry and refuses requests naming it

#### Scenario: Native scheme from user values

- **WHEN** only the deployment's user values list `app.evil:///steal` under `auth.oidc.nativeRedirectUris`
- **THEN** the provider shows an error page and does not redirect

### Requirement: Errors before and after validation

Until both the client and the redirect URI of an authorization request are validated, the provider SHALL answer every error with an error page on its own host and SHALL NOT redirect. Once both are validated, it SHALL return errors to the redirect URI as OAuth 2.0 error responses carrying the request's `state`.

#### Scenario: Unknown client

- **WHEN** an authorization request names a client ID that is no SSO-enabled deployment
- **THEN** the provider shows an error page and does not redirect

#### Scenario: Unsupported response type

- **WHEN** an otherwise valid request asks for `response_type=token`
- **THEN** the provider redirects back with `error=unsupported_response_type` and the request's `state`

### Requirement: Request parameters are bounded

The provider SHALL refuse an authorization request whose `state` exceeds 512 bytes, whose `nonce` exceeds 256 bytes, whose `redirect_uri` exceeds 2048 bytes, or whose `code_challenge`, when present, is not 43 characters. It SHALL do so before setting any cookie.

#### Scenario: Oversized state

- **WHEN** an authorization request with a valid client and redirect URI carries a 4 KB `state`
- **THEN** the provider answers `invalid_request` and sets no cookie

### Requirement: Authorization code flow

The provider SHALL support only the authorization code flow and SHALL require the `openid` scope. It SHALL accept the authorization request as an HTTP GET with its parameters in the query, and as an HTTP POST with them in a form body, under the same rules. It SHALL authenticate the user through the identity provider, refusing unverified email addresses as the broker does, and passing `prompt` and `max_age` through. It SHALL ask for consent under the same rules, records and claims as header authentication, keyed by the user's subject and the deployment. It SHALL then redirect to the validated redirect URI with a code and the request's `state`.

#### Scenario: First sign-in

- **WHEN** a user signs in to an SSO-enabled deployment for the first time
- **THEN** the provider shows the consent page naming the deployment's hostname before issuing a code

#### Scenario: Consent given through header authentication

- **WHEN** a user already consented to a deployment through header authentication and signs in to it through the provider
- **THEN** no consent page is shown

#### Scenario: Owner signs in

- **WHEN** the deployment's owner signs in to it through the provider for the first time
- **THEN** no consent page is shown, unless the request carries `prompt=consent`

#### Scenario: Authorization request by POST

- **WHEN** an app sends the authorization request as a form POST
- **THEN** the provider handles it exactly as the same request by GET

#### Scenario: Silent sign-in without consent

- **WHEN** a request with `prompt=none` reaches a user who has a session but has not consented to the deployment
- **THEN** the provider redirects back with `error=consent_required` and shows no page

#### Scenario: Consent redirect to a native app

- **WHEN** a user consents during a sign-in whose redirect URI is `app.immich:///oauth-callback`
- **THEN** the consent response's content security policy allows the `app.immich:` scheme as a form action, and the redirect reaches the app

### Requirement: PKCE is required

Every authorization request SHALL carry a `code_challenge` with method `S256`, unless the template sets the system value `auth.oidc.pkce: false`. That opt-out SHALL NOT apply to native redirect URIs. Any other method SHALL be refused. A code issued with a challenge SHALL be redeemable only with the matching `code_verifier`, and a token request carrying a `code_verifier` for a code issued without a challenge SHALL be refused.

#### Scenario: Missing challenge

- **WHEN** a request for a template without the opt-out carries no `code_challenge`
- **THEN** the provider redirects back with `error=invalid_request`

#### Scenario: Plain challenge

- **WHEN** an authorization request carries `code_challenge_method=plain`
- **THEN** the provider redirects back with `error=invalid_request`

#### Scenario: Missing verifier

- **WHEN** a code was issued with a `code_challenge` and the token request carries no `code_verifier`
- **THEN** the provider answers `invalid_grant`

#### Scenario: Downgrade

- **WHEN** a code was issued without a challenge under the template's opt-out, and the token request carries a `code_verifier`
- **THEN** the provider answers `invalid_grant`

#### Scenario: Native redirect without PKCE

- **WHEN** a template sets `auth.oidc.pkce: false` and a request without a challenge names one of its native redirect URIs
- **THEN** the provider redirects back with `error=invalid_request`

### Requirement: Codes are single-use and bound

A code SHALL be redeemable once, within 60 seconds, by the client it was issued to, with the redirect URI it was issued for.

#### Scenario: Code replay

- **WHEN** a code is redeemed a second time
- **THEN** the provider answers `invalid_grant`

#### Scenario: Code for another client

- **WHEN** a client redeems a code issued to another deployment
- **THEN** the provider answers `invalid_grant`

### Requirement: ID tokens

The ID token SHALL be a JWT with `typ: JWT`, signed with RS256 under a key published at the JWKS endpoint and named by `kid`. Its claims SHALL be `iss` (the issuer), `aud` and `azp` (the client ID), `sub` (the user's identity-provider subject), `sid` (the user's session at this client), `email`, `email_verified: true`, `name`, `iat`, `auth_time` (from the identity provider), `exp` at most 300 seconds after `iat`, `nonce` when the request carried one, and `preferred_username` when the platform account bound to `sub` holds a handle. `preferred_username` SHALL be that handle, read when the code is issued.

#### Scenario: Handle

- **WHEN** Alice, whose platform account holds the handle `alice`, signs in to an SSO-enabled deployment
- **THEN** her ID token carries `preferred_username: "alice"`

#### Scenario: No handle

- **WHEN** a user whose platform account holds no handle, or who has no platform account, signs in to an SSO-enabled deployment
- **THEN** the ID token carries no `preferred_username`

#### Scenario: Consent to the handle

- **WHEN** Alice consented to a deployment before she claimed her handle, and signs in to it again after claiming one
- **THEN** the consent page is shown again, listing her handle, before a code is issued

#### Scenario: Audience

- **WHEN** an ID token issued to one deployment is presented to an app verifying against another deployment's client ID
- **THEN** its audience does not match

#### Scenario: Same subject as headers

- **WHEN** the same user signs in to a header-authenticated app and an SSO-enabled app
- **THEN** the ID token's `sub` equals the `X-Freepod-User` header the first app received

#### Scenario: Signing key rotation

- **WHEN** a new signing key has been added in front of the keyring
- **THEN** new ID tokens are signed with it, and the JWKS endpoint publishes both public keys

#### Scenario: Session ID

- **WHEN** a client redeems a code
- **THEN** the ID token carries the `sid` app authentication recorded for that sign-in

### Requirement: Access tokens and userinfo

The access token SHALL be usable only at the userinfo endpoint, for at most ten minutes. The userinfo endpoint SHALL answer only while the token's client is still an eligible deployment and, for a `listed` client, the token's user is still admitted, with the same `sub`, `email`, `email_verified`, `name` and, when present, `preferred_username` as the ID token. The provider SHALL store no issued token.

#### Scenario: Userinfo

- **WHEN** a client calls the userinfo endpoint with a valid access token
- **THEN** it receives the user's `sub`, `email`, `email_verified`, `name` and, when their account holds a handle, `preferred_username`

#### Scenario: Expired access token

- **WHEN** a client calls the userinfo endpoint with an access token issued more than ten minutes ago
- **THEN** the provider answers `401` with `error="invalid_token"`

#### Scenario: Deployment turned SSO off

- **WHEN** a client calls the userinfo endpoint with an unexpired access token after its deployment stopped being an eligible client
- **THEN** the provider answers `401` with `error="invalid_token"`

### Requirement: Ending the session

The end-session endpoint SHALL end the user's identity-provider session through the broker's existing sign-out round trip. It SHALL then redirect to `post_logout_redirect_uri`, carrying the request's `state`, only when `id_token_hint` is an ID token the provider signed whose `aud` equals `client_id`, its expiry aside, and the URI is the deployment's `https://<hostname>/` or passes the redirect URI rules. Otherwise it SHALL end on the broker's signed-out page.

#### Scenario: Return to the app

- **WHEN** an app sends a user to the end-session endpoint with its own `client_id`, an ID token it received, and `https://wiki-alice.freepod.app/` as the post-logout redirect
- **THEN** after the identity-provider session ends, the user lands on `https://wiki-alice.freepod.app/`

#### Scenario: Missing or foreign hint

- **WHEN** the request has no `id_token_hint`, or one whose audience is another deployment
- **THEN** the user lands on the broker's signed-out page

#### Scenario: Foreign post-logout redirect

- **WHEN** the post-logout redirect is neither the deployment's root nor a declared redirect URI
- **THEN** the user lands on the broker's signed-out page

### Requirement: Listed deployments admit only their people

For a client whose serving release has `auth.access: listed`, the provider SHALL apply the access list after the user authenticates and before consent, and SHALL issue a code only to the owner or a listed person. A refused user SHALL see the no-access page on the provider's host, or, with `prompt=none`, be redirected back with `error=access_denied`.

#### Scenario: Stranger signs in

- **WHEN** a Freepod account not on the list of a `listed` OIDC deployment completes sign-in at the identity provider
- **THEN** the provider shows the no-access page naming the deployment's address, shows no consent page, and issues no code

#### Scenario: Silent sign-in of a stranger

- **WHEN** a request with `prompt=none` reaches such an account that has a session
- **THEN** the provider redirects back with `error=access_denied` and shows no page

#### Scenario: Listed person

- **WHEN** a listed person signs in to the deployment for the first time
- **THEN** the provider shows the consent page and then issues a code

### Requirement: Access is checked again after the code

The token endpoint and the userinfo endpoint SHALL refuse a user who is no longer the owner or on the list of a `listed` client, even with an unexpired code, refresh token or access token: the token endpoint with `invalid_grant`, userinfo with `401` and `error="invalid_token"`.

#### Scenario: Removed between code and token

- **WHEN** a listed person's entry is removed after the provider issued them a code and before the client redeems it
- **THEN** the token endpoint answers `invalid_grant`

#### Scenario: Removed while holding an access token

- **WHEN** the client calls userinfo with an unexpired access token for a person since removed from the list
- **THEN** the provider answers `401` with `error="invalid_token"`

#### Scenario: Removed while holding a refresh token

- **WHEN** the client presents a refresh token for a person since removed from the list
- **THEN** the token endpoint answers `invalid_grant`, and a person added back to the list must sign in again to get a working refresh token

### Requirement: Back-channel logout tokens

When access for a subject is revoked, or an identity provider session ends after signing in to a client, on a client that declares `auth.oidc.backchannelLogoutPath`, the platform SHALL POST a logout token as `logout_token` in a form body to `https://<hostname><path>`, reaching the app through the platform's own ingress, without following redirects.

#### Scenario: App refuses the token

- **WHEN** the app answers a logout token for a revocation with any status other than `2xx`, or cannot be reached
- **THEN** the revocation fails and is not retried

#### Scenario: App refuses a sign-out

- **WHEN** the app answers a logout token for an ended session with any status other than `2xx`, or cannot be reached
- **THEN** the failure is logged, the sign-out is unaffected, and it is not retried

### Requirement: Logout token contents

A logout token SHALL be signed with the provider's current ID token key, with `typ: logout+jwt`. It SHALL carry the provider's issuer as `iss`, the client ID as `aud`, `iat`, `exp` at most 120 seconds later, a unique `jti`, `sub` and the back-channel logout event, and no `nonce`. A token for an ended session SHALL also carry that session's `sid` at the client; a token for a revocation SHALL carry no `sid`.

#### Scenario: Token contents

- **WHEN** the platform sends a logout token for Ana's subject to a client
- **THEN** the token verifies against the JWKS endpoint, its `aud` is the client ID, its `sub` is Ana's subject, and it has the `http://schemas.openid.net/event/backchannel-logout` event and no `nonce`

#### Scenario: Revocation ends every session

- **WHEN** the owner removes Ana from a deployment's access list
- **THEN** the logout token carries no `sid`

#### Scenario: Sign-out ends one session

- **WHEN** Ana signs out of the dashboard in a browser where she signed in to the deployment
- **THEN** the logout token carries the `sid` her ID token in that browser carried

### Requirement: Session IDs are per client and per browser

The `sid` the provider gives a client SHALL be derived from the identity provider session and the client ID with a key only app authentication holds. Sign-ins from one identity provider session to one client SHALL receive the same `sid`. Different clients, or different identity provider sessions, SHALL receive different values, and no client SHALL receive the identity provider's own session ID.

#### Scenario: Signing in twice in one browser

- **WHEN** a user signs in to Immich twice in the same browser without signing out
- **THEN** both ID tokens carry the same `sid`

#### Scenario: Two apps

- **WHEN** a user signs in to two deployments in the same browser
- **THEN** their ID tokens carry different `sid` values, and neither equals the identity provider's session ID

#### Scenario: Phone and laptop

- **WHEN** a user signs in to Immich on their laptop and on their phone
- **THEN** the two ID tokens carry different `sid` values

### Requirement: Discovery advertises the refresh grant

The discovery metadata SHALL list exactly the `authorization_code` and `refresh_token` grant types in `grant_types_supported`.

#### Scenario: Refresh grant advertised

- **WHEN** a client reads the discovery metadata
- **THEN** its `grant_types_supported` lists exactly `authorization_code` and `refresh_token`

### Requirement: Refresh tokens are issued with the code

When a client redeems an authorization code, the token endpoint SHALL return a refresh token alongside the ID token and the access token. The refresh token SHALL be opaque to the client. The provider SHALL NOT support offline access: it SHALL ignore the `offline_access` scope and SHALL NOT list it in `scopes_supported`.

#### Scenario: Token response

- **WHEN** a client redeems a code
- **THEN** the response holds an ID token, an access token and a refresh token

#### Scenario: Offline access requested

- **WHEN** an authorization request asks for the scopes `openid offline_access`
- **THEN** the provider proceeds as if `offline_access` were absent, and the refresh token it issues is bound to the sign-in like any other

### Requirement: Refresh grant

The token endpoint SHALL accept `grant_type=refresh_token` with a `refresh_token`, authenticating the client exactly as for a code. It SHALL serve only the client the token was issued to. It SHALL answer with a new ID token, a new access token and a new refresh token. A `scope` parameter, when present, SHALL name only scopes the provider supports, and the response SHALL carry the same scope as the original sign-in.

#### Scenario: Successful refresh

- **WHEN** a client presents, with its own credentials, a valid refresh token issued to it
- **THEN** it receives an ID token, an access token usable at userinfo for at most ten minutes, and a refresh token

#### Scenario: Another client's refresh token

- **WHEN** a client presents a refresh token issued to a different deployment, with its own valid credentials
- **THEN** the token endpoint answers `invalid_grant`

#### Scenario: No client authentication

- **WHEN** a refresh request carries a valid refresh token but no client secret
- **THEN** the token endpoint answers `invalid_client`

#### Scenario: Unsupported scope

- **WHEN** a refresh request carries `scope=openid admin`
- **THEN** the token endpoint answers `invalid_scope`

#### Scenario: Tampered token

- **WHEN** a client presents a refresh token the provider did not issue, or one altered after issue
- **THEN** the token endpoint answers `invalid_grant`

### Requirement: ID tokens from a refresh

An ID token returned by a refresh SHALL follow "ID tokens" and OpenID Connect Core §12.2: its `iss`, `sub`, `aud`, `azp`, `sid`, `auth_time`, `email`, `name` and `preferred_username` SHALL be those of the ID token issued at sign-in, its `iat` the time of the refresh, and its `exp` at most 300 seconds later. It SHALL carry no `nonce`.

#### Scenario: Same sign-in, new times

- **WHEN** a client refreshes ten minutes after a sign-in
- **THEN** the new ID token's `sub`, `sid` and `auth_time` equal the original's, and its `iat` is the time of the refresh

#### Scenario: Nonce is not repeated

- **WHEN** the original authorization request carried a `nonce`
- **THEN** the ID token returned by a refresh carries no `nonce`

#### Scenario: Handle claimed after sign-in

- **WHEN** a user claims a handle after signing in, and the client then refreshes
- **THEN** the refreshed ID token carries no `preferred_username`, as the user consented to no handle at sign-in

### Requirement: Refresh tokens end with their sign-in

A refresh token SHALL work only while the sign-in it came from is recorded: the token endpoint SHALL answer `invalid_grant` once the identity provider session that sign-in used has ended, or its sign-in record for the deployment has been removed. It SHALL answer `invalid_client` once the deployment is deleted, and `invalid_grant` while it is not an eligible client.

#### Scenario: User signs out of Freepod

- **WHEN** a user signs out of the dashboard in the browser where they signed in to the app, and the app then refreshes
- **THEN** the token endpoint answers `invalid_grant`

#### Scenario: Other devices keep refreshing

- **WHEN** the same user signed in to the app on a second device with its own identity provider session, and signs out on the first
- **THEN** the second device's refresh token keeps working

#### Scenario: Deployment turned SSO off

- **WHEN** a deployment stops being an eligible client and its app then refreshes
- **THEN** the token endpoint answers `invalid_grant`

#### Scenario: Deployment deleted

- **WHEN** a client refreshes with the credentials of a deployment that has since been deleted
- **THEN** the token endpoint answers `invalid_client`

### Requirement: Refresh token lifetime follows the identity provider session

A refresh token SHALL stop working when the identity provider's session would have expired: at the realm's SSO session maximum lifespan after the original authentication (`auth_time`), and after the realm's SSO session idle timeout without a refresh. Each refresh SHALL restart the idle window for the refresh token it returns. A change to either realm setting SHALL change the matching lifetime.

#### Scenario: Idle too long

- **WHEN** a client presents a refresh token issued eight days earlier and never used since, with the idle timeout at seven days
- **THEN** the token endpoint answers `invalid_grant`

#### Scenario: Active use

- **WHEN** a client refreshes every few minutes for three weeks after a sign-in
- **THEN** every refresh succeeds

#### Scenario: Past the maximum lifespan

- **WHEN** a client refreshes 31 days after the original authentication, with the maximum lifespan at 30 days
- **THEN** the token endpoint answers `invalid_grant`, however recently it last refreshed

### Requirement: Refresh tokens are not stored

The provider SHALL store no refresh token. A refresh token SHALL be sealed with the provider's per-environment keyring, and SHALL be accepted when sealed with any key in it. A refresh token a client has replaced SHALL keep working until its own lifetime ends.

#### Scenario: Key rotation

- **WHEN** a new key has been added in front of the keyring and a client presents a refresh token sealed with the previous key
- **THEN** the refresh succeeds, and the refresh token it returns is sealed with the new key

#### Scenario: Earlier refresh token reused

- **WHEN** a client refreshes, then presents the refresh token it held before that refresh
- **THEN** the refresh succeeds while that earlier token's own lifetime lasts
