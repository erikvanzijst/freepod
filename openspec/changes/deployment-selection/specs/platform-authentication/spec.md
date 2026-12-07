# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: Client-supplied identity headers never reach the API

Every route from the edge to the API, with or without authentication, SHALL remove every app-authentication identity header (as listed in the verifier's *Identity headers*, plus `X-Freepod-Jwt`), `X-Freepod-Credential`, `X-Freepod-Scope`, `X-Freepod-Delegate`, `X-Auth-Request-User` and `X-Auth-Request-Email` before forward-auth runs. The only values the API receives SHALL be those the verifier set.

#### Scenario: Spoofed credential kind

- **WHEN** an anonymous request to `GET /api/products` carries `X-Freepod-Credential: session`
- **THEN** the API receives no `X-Freepod-Credential` header

#### Scenario: Spoofed header on a public path

- **WHEN** an anonymous request to `GET /api/products` carries `X-Freepod-Email: admin@example.com`
- **THEN** the API receives no `X-Freepod-Email` header

#### Scenario: Spoofed header on a webhook

- **WHEN** a request to `/api/webhooks/mollie` carries `X-Freepod-User: 3f2a…`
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
