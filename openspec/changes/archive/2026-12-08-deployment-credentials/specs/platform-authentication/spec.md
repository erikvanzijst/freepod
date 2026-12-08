# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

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

### Requirement: Some API routes are outside authentication

`/api/webhooks`, `/api/registry/token` and `/api/oauth/token` SHALL be routed to the API without forward-auth, because their callers authenticate in the request itself. These routes SHALL receive no identity headers, and SHALL receive the client's `Authorization` header unchanged.

#### Scenario: Registry token exchange

- **WHEN** the node's container runtime requests `GET /api/registry/token` with `Authorization: Basic …`
- **THEN** the API receives that `Authorization` header unchanged and no identity headers

#### Scenario: Deployment token exchange

- **WHEN** a studio posts to `/api/oauth/token` with `X-Freepod-User` set and `Authorization: Basic …`
- **THEN** the API receives that `Authorization` header unchanged and no `X-Freepod-User` header

#### Scenario: Mollie webhook

- **WHEN** Mollie posts to `/api/webhooks/mollie` without any credential
- **THEN** the request reaches the API

#### Scenario: The verifier is down

- **WHEN** the verifier is unavailable
- **THEN** webhooks, registry token requests and deployment token requests are still served
