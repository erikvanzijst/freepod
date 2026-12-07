# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: The scope header is reserved for scoped API tokens`
- TO: `### Requirement: The verifier states every authenticated caller's scopes`

## MODIFIED Requirements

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
