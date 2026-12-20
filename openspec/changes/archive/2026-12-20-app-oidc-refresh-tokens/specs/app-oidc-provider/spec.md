# Spec Delta

## MODIFIED Requirements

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

## REMOVED Requirements

### Requirement: No refresh tokens and no username

**Reason**: The provider now issues refresh tokens (see "Refresh tokens are issued with the code"). The requirement's other clause, that no token carries `preferred_username`, already contradicted "ID tokens", which puts the account's handle in the ID token as `preferred_username`. "ID tokens" and "Access tokens and userinfo" remain the only requirements that govern that claim.

**Migration**: None for clients. A client that ignores refresh tokens behaves as before; RFC 6749 §5.1 makes the field optional.

## ADDED Requirements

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
