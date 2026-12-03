# Spec Delta

## MODIFIED Requirements

### Requirement: Interactive clients authenticate over a loopback redirect

The system SHALL accept the authorization code grant with PKCE for clients that
can open a browser, using a redirect to an HTTP listener on the loopback
interface. Loopback redirect URIs SHALL be registered without a port, so that a
client binding an ephemeral port matches the registration.

Clients SHALL direct the user to the Keycloak authorization endpoint. The
platform's `/.freepod/auth/login` endpoint SHALL NOT be used for this purpose,
because it starts a browser session on the platform host rather than issuing
tokens to a client.

#### Scenario: Loopback redirect URIs are registered port-less

- **WHEN** either CLI client's valid redirect URIs are inspected
- **THEN** they include a port-less `http://127.0.0.1` form and a port-less
  `http://localhost` form
- **AND** the registered path is a fixed, non-wildcard callback path

#### Scenario: An ephemeral local port is accepted

- **WHEN** a client binds an arbitrary high-numbered port on `127.0.0.1` and
  requests authorization with that port in its `redirect_uri`
- **THEN** Keycloak accepts the redirect URI
- **AND** the browser is redirected back to that port with an authorization code

#### Scenario: A non-loopback redirect is refused

- **WHEN** a client requests authorization with a `redirect_uri` whose host is
  not a loopback address
- **THEN** Keycloak refuses the request with an invalid redirect URI error
- **AND** no authorization code is issued

#### Scenario: The code cannot be redeemed without the verifier

- **WHEN** an authorization code obtained through this flow is presented at the
  token endpoint with a `code_verifier` that does not match the original
  challenge
- **THEN** the token request is rejected
- **AND** no access or refresh token is issued

### Requirement: Access tokens carry an audience the edge accepts

The system SHALL assign each CLI client a client scope whose audience protocol
mapper adds that environment's API audience to the `aud` claim of issued access
tokens: `freepod-prod` for `freepod-cli-prod` and `freepod-dev` for
`freepod-cli-dev`. The API audience is the client ID of that environment's
audience-only Keycloak client, and it is what the platform edge verifies.

This is required because a Keycloak access token otherwise carries
`aud: ["account"]` and identifies the requesting client only in `azp`, which
does not satisfy the audience verification performed at the edge.

The audience SHALL identify a single environment. A token whose audience names
one environment SHALL NOT be accepted by the other.

#### Scenario: The audience scope is assigned by default

- **WHEN** the client scopes of `freepod-cli-prod` are inspected
- **THEN** a client scope carrying an audience mapper for `freepod-prod` is
  assigned as a default scope
- **WHEN** the client scopes of `freepod-cli-dev` are inspected
- **THEN** a client scope carrying an audience mapper for `freepod-dev` is
  assigned as a default scope

#### Scenario: An issued access token names the environment audience

- **WHEN** an access token obtained through either CLI client is decoded
- **THEN** its `aud` claim contains that environment's API audience

#### Scenario: A token is not valid across environments

- **WHEN** an access token issued to `freepod-cli-dev` is presented to
  `freepod.eu`
- **THEN** the request is rejected, because audience verification fails

#### Scenario: Tokens issued before the edge changed stay valid

- **WHEN** a CLI holding a refresh token obtained while oauth2-proxy verified
  tokens refreshes and calls the API after the edge moved to app
  authentication
- **THEN** the new access token is accepted without the user signing in again

## ADDED Requirements

### Requirement: Token errors follow RFC 6750

The system SHALL refuse a request bearing an absent, malformed, expired or
unverifiable token, or a valid token of a user not permitted on the environment,
with the status and `WWW-Authenticate` challenge RFC 6750 §3 prescribes, never an
HTML login page, so that a non-browser client can tell the cases apart without
parsing a body.

#### Scenario: An invalid token is refused without a redirect

- **WHEN** a request carries an `Authorization: Bearer` header whose token fails
  verification
- **THEN** the response status is `401` with
  `WWW-Authenticate: Bearer realm="freepod", error="invalid_token"`
- **AND** the response is not a redirect to the Keycloak login page

#### Scenario: An expired token is refused

- **WHEN** a request carries a well-formed access token whose expiry has passed
- **THEN** the request is refused with `401` and `error="invalid_token"`
- **AND** the client can recover by refreshing and retrying

#### Scenario: A request with no credential is refused

- **WHEN** a request to a protected route carries neither a session cookie nor
  an `Authorization` header
- **THEN** the request is refused with a `401` whose challenge carries no error
  code, matching the status the SPA already depends on

#### Scenario: A valid token outside the environment's group is forbidden

- **WHEN** a request to the development environment carries a valid token for a
  user outside its required group
- **THEN** the request is refused with `403` and `error="insufficient_scope"`

## REMOVED Requirements

### Requirement: Token errors are machine-readable
**Reason**: Its statuses were oauth2-proxy's inversion (`403` for a bad token, `401` for a user outside the group), which made an authorization failure look like no credential at all.
**Migration**: See *Token errors follow RFC 6750*: a bad token is `401` with `error="invalid_token"`, a user outside the group is `403` with `error="insufficient_scope"`, and the CLI reads the challenge (cli-authentication).
