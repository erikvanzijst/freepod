# Spec Delta

## ADDED Requirements

### Requirement: Login discovers its endpoints from the issuer

The client SHALL obtain the authorization, device authorization and token endpoints it
signs in with from the environment's issuer's OpenID Connect discovery document,
rather than deriving them from the issuer's address. A discovery document that cannot
be fetched, or that lacks the endpoint the chosen flow needs, SHALL fail the login with
an error naming the issuer.

#### Scenario: The flows use the discovered endpoints

- **WHEN** a login runs
- **THEN** the client fetches `<issuer>/.well-known/openid-configuration`
- **AND** the browser flow uses its `authorization_endpoint`, the device flow its
  `device_authorization_endpoint`, and both redeem at its `token_endpoint`

#### Scenario: An unreachable issuer fails the login

- **WHEN** the discovery document cannot be fetched
- **THEN** the login fails with an error naming the issuer, and no flow starts

### Requirement: Login hands the credential to the helpers

After a successful login, the client SHALL build a refresh token record holding the
environment, the discovered token endpoint, the environment's client identifier and the
refresh token, and SHALL send it to every configured credential helper with `store`.

#### Scenario: A login is stored through the built-in helper

- **WHEN** a login completes and no helper is configured
- **THEN** the built-in `store` receives the record and holds it for that environment

#### Scenario: A login reaches every configured helper

- **WHEN** a login completes with two helpers configured
- **THEN** both receive `store` with the record

### Requirement: Login reuses a credential a helper already yields

Unless a fresh login is forced, `freepod login` SHALL first consult the credential
helpers and, when one yields an access token, report the signed-in account without
starting a flow.

#### Scenario: A provisioned credential needs no login

- **WHEN** `freepod login` runs and a configured helper answers a record that is
  redeemed
- **THEN** no browser or device flow starts
- **AND** the output names the account and the helper the credential came from

#### Scenario: A forced login ignores the helpers' answers

- **WHEN** `freepod login --force` runs while a helper yields a usable credential
- **THEN** a flow starts and its result is sent to the helpers with `store`

## MODIFIED Requirements

### Requirement: Credentials are cached durably and privately

The client SHALL request offline access so that the refresh token survives the
interactive session, and SHALL keep it through the credential helpers, **keyed by
environment**. Where the built-in helper keeps it, the cache file SHALL be readable and
writable only by its owner, within a directory that is likewise owner-only.

The client SHALL never print a raw token. Decoded token claims MAY be shown for
diagnostics; they SHALL NOT be used to make a trust decision, because the platform is
what verifies tokens.

#### Scenario: A later command reuses the cached credential

- **WHEN** a command runs after a successful login for the same environment
- **THEN** it obtains an access token from the stored refresh token without user
  interaction

#### Scenario: The cache is not world-readable

- **WHEN** the built-in helper writes the credential cache
- **THEN** its permissions restrict access to the owning user
- **AND** the directory containing it does the same

#### Scenario: Tokens are never displayed

- **WHEN** any command runs, including in its most verbose mode
- **THEN** no access token or refresh token appears in the output

### Requirement: Sign-out discards the local credential only

The client SHALL provide a command that removes the stored credential for an
environment by sending it to every configured credential helper with `erase`. It SHALL
state that this does not revoke anything on the platform, and SHALL say where
server-side revocation is performed.

#### Scenario: Sign-out removes the cached credential

- **WHEN** the sign-out command runs for an environment whose credential the built-in
  helper holds
- **THEN** that environment's cached credential is removed
- **AND** other environments' credentials are untouched

#### Scenario: Sign-out reaches every helper

- **WHEN** the sign-out command runs with several helpers configured, and one of them
  answers a record for the environment
- **THEN** every helper receives `erase` with that record

#### Scenario: Sign-out does not claim a removal it cannot confirm

- **WHEN** the sign-out command runs and the record was answered by a helper other than
  the built-in one
- **THEN** the output states that the helper was asked to erase the credential, naming
  the helper, and does not state that it was removed

#### Scenario: Sign-out with nothing stored says so

- **WHEN** the sign-out command runs and no helper answers a record for the environment
- **THEN** the output states that no credential was stored, and no helper receives
  `erase`

#### Scenario: Sign-out explains its limits

- **WHEN** the sign-out command completes
- **THEN** the output states that the credential remains valid on the platform until
  revoked there

### Requirement: The client acts correctly on the platform's status codes

The platform answers authentication failures as RFC 6750 §3 describes, with a
`WWW-Authenticate: Bearer` challenge. The client SHALL decide by the challenge's
`error` parameter and the body, as follows:

- **401 with `error="invalid_token"`** — the token is expired, malformed, or
  unverifiable. The client SHALL renew the access token by consulting the credential
  helpers again and retry.
- **401 without an error code** — no credential was presented. The client SHALL stop
  and tell the user to sign in.
- **403 with `error="insufficient_scope"`** — a valid credential belongs to a user who
  is not permitted on this environment. The client SHALL stop and explain, naming the
  group that governs access. It SHALL NOT re-authenticate, because re-authenticating
  succeeds and changes nothing.
- **403 from the API** (a JSON body carrying a detail) — the caller is authenticated but
  not permitted to act on that resource. The client SHALL stop.
- **404 carrying a "not authenticated" detail** — no identity reached the API. The
  client SHALL report it as an unexpected platform condition, not as a prompt to log in.

The client SHALL renew at most once per request. If a retry after renewing is
refused again, the client SHALL surface an authentication error and stop, so that a
status the credential cannot satisfy never becomes a login loop.

#### Scenario: An expired access token is recovered silently

- **WHEN** a request is refused with 401 and `error="invalid_token"`
- **THEN** the client asks the credential helpers again, redeems the record they yield,
  and retries the request once
- **AND** the command proceeds normally when the retry succeeds

#### Scenario: A credential replaced during a command is picked up

- **WHEN** a request is refused with 401 and `error="invalid_token"` after the record a
  helper answers has changed since the command started
- **THEN** the retry uses an access token redeemed from the changed record

#### Scenario: A rejected refresh falls back to a full login

- **WHEN** renewing after a 401 with `error="invalid_token"` yields no access token from
  any helper
- **THEN** the client performs a full authentication rather than failing outright

#### Scenario: A missing credential asks the user to sign in

- **WHEN** a request is refused with 401 and a challenge without an error code
- **THEN** the client stops and names the command that signs in

#### Scenario: An unauthorized user is not asked to log in again

- **WHEN** a request is refused with 403 and `error="insufficient_scope"`
- **THEN** the client stops and explains that re-authenticating will not help
- **AND** the message names the group membership that governs access on that environment

#### Scenario: An application permission error does not trigger a refresh loop

- **WHEN** a request is refused with 403 and a JSON body describing the refusal
- **THEN** the client reports the permission error and stops
- **AND** it does not refresh or retry
