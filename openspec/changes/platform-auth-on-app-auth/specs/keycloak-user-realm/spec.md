# Spec Delta

## ADDED Requirements

### Requirement: Per-environment API audience clients are configured
The system SHALL keep one Keycloak client per Freepod environment in the
`freepod` realm, `freepod-prod` and `freepod-dev`, solely so their client IDs
can be the API audience in that environment's access tokens. Neither client
SHALL be able to obtain a token: every grant and every flow SHALL be disabled,
and it SHALL list no redirect URI and no post-logout redirect URI.

#### Scenario: Both audience clients exist
- **WHEN** Keycloak clients are listed for realm `freepod`
- **THEN** clients with client IDs `freepod-prod` and `freepod-dev` exist
- **AND** each client protocol is `openid-connect`

#### Scenario: No flow is enabled
- **WHEN** either audience client is inspected
- **THEN** the standard flow, implicit flow, direct access grants, service
  accounts and the device authorization grant are all disabled
- **AND** it has no valid redirect URI and no valid post-logout redirect URI

#### Scenario: Signing in through an audience client fails
- **WHEN** an authorization request names `freepod-prod` as its `client_id`
- **THEN** Keycloak refuses it and issues no code

### Requirement: Only the audience scopes put an API audience into a token
An API audience (`freepod-prod`, `freepod-dev`) SHALL reach a token's `aud` only
through the CLI clients' audience scopes. Because Keycloak also adds a client to
`aud` when a token carries that client's roles, every client in the `freepod` realm
SHALL have full scope disabled, and `freepod-prod` and `freepod-dev` SHALL define no
client roles.

#### Scenario: Full scope is off everywhere
- **WHEN** the clients of realm `freepod` are inspected
- **THEN** none has full scope allowed

#### Scenario: Audience clients have no roles
- **WHEN** the client roles of `freepod-prod` and `freepod-dev` are listed
- **THEN** there are none

#### Scenario: Another client's token carries no API audience
- **WHEN** an access token issued to `grafana`, `freepod-apps-prod` or
  `freepod-apps-dev` is decoded
- **THEN** its `aud` contains neither `freepod-prod` nor `freepod-dev`

## MODIFIED Requirements

### Requirement: Client scopes map email and groups claims
The system SHALL assign the client scopes needed for both identity and
authorization to every client through which a user authenticates to the
platform. The `email` scope carries the identity that Freepod resolves users by.
The `groups` scope carries the membership that per-environment access gating
depends on. It SHALL be assigned to both CLI clients and to `freepod-apps-dev`,
and SHALL NOT be assigned to `freepod-apps-prod`, where nothing is gated.

#### Scenario: Email scope is assigned
- **WHEN** the client scopes of `freepod-cli-prod`, `freepod-cli-dev`,
  `freepod-apps-prod` and `freepod-apps-dev` are inspected
- **THEN** the `email` scope is assigned as a default client scope on each

#### Scenario: Groups scope is assigned
- **WHEN** the client scopes of `freepod-apps-dev` are inspected
- **THEN** the `groups` scope is assigned as a default client scope
- **AND** an ID token issued to it carries a `groups` claim for a user who
  belongs to any group

#### Scenario: Production app client carries no groups
- **WHEN** the client scopes of `freepod-apps-prod` are inspected
- **THEN** the `groups` scope is not assigned

#### Scenario: Group claim carries bare names
- **WHEN** the realm's group membership protocol mapper is inspected
- **THEN** `full.path` is `false`, so the claim carries bare group names such as
  `freepod-dev` rather than paths such as `/freepod-dev`

### Requirement: Audience client scopes bind a token to one environment

The system SHALL declare one audience client scope per environment, assigned as
a default scope to that environment's CLI client, whose audience protocol mapper
adds the environment's API audience client ID to the `aud` claim of issued
access tokens.

This exists because Keycloak's default access token carries `aud: ["account"]`
and records the requesting client only in `azp`, which the edge's audience
verification does not accept. The scope is therefore load-bearing for
authentication, not a convenience.

#### Scenario: Audience scopes exist
- **WHEN** client scopes are listed for realm `freepod`
- **THEN** an audience scope for the production environment exists whose mapper
  adds `freepod-prod`
- **AND** an audience scope for the development environment exists whose mapper
  adds `freepod-dev`

#### Scenario: Each CLI client gets only its own audience scope
- **WHEN** the default client scopes of `freepod-cli-prod` are inspected
- **THEN** the production audience scope is assigned
- **AND** the development audience scope is not assigned
- **WHEN** the default client scopes of `freepod-cli-dev` are inspected
- **THEN** the development audience scope is assigned
- **AND** the production audience scope is not assigned

#### Scenario: Issued tokens name a single environment
- **WHEN** an access token issued to either CLI client is decoded
- **THEN** its `aud` claim contains exactly one Freepod environment client ID

#### Scenario: No browser client receives an API audience
- **WHEN** the default and optional client scopes of `freepod-apps-prod`,
  `freepod-apps-dev` and `grafana` are inspected
- **THEN** neither audience scope is assigned to any of them

### Requirement: Clients issue a public subject identifier

Every client in the `freepod` realm through which an end user authenticates to Freepod
SHALL issue the same subject for a given user — that is, the realm's default public subject
type, not a pairwise one.

A pairwise subject is derived per client. Freepod is reached through more than one client
per environment (the app-authentication client the browser signs in through, and a CLI
client), so a pairwise subject would give one person a different identifier depending on how
they connected, and the platform would resolve them to a different account for each. The
failure is silent and looks to the user like the CLI and the web interface disagreeing about
what they own.

#### Scenario: Subject type is public on every Freepod client
- **WHEN** the app-authentication clients and CLI clients are inspected
- **THEN** none is configured to issue a pairwise subject

#### Scenario: One identity presents one subject across clients
- **WHEN** the same user signs in to the dashboard through `freepod-apps-prod` and
  authenticates through `freepod-cli-prod`
- **THEN** the subject in both tokens is identical

#### Scenario: Subjects bound under oauth2-proxy still match
- **WHEN** a user whose platform record was bound to a subject while the dashboard signed
  in through `freepod-prod` signs in through `freepod-apps-prod`
- **THEN** the subject presented is the one already on their record

## REMOVED Requirements

### Requirement: Per-environment OAuth2 proxy clients are configured
**Reason**: oauth2-proxy is removed. `freepod-prod` and `freepod-dev` no longer run a browser flow and remain only as the API audience.
**Migration**: See *Per-environment API audience clients are configured*. The dashboard signs in through `freepod-apps-prod` / `freepod-apps-dev`.

### Requirement: Dashboard clients issue one-minute access tokens
**Reason**: The one-minute lifespan matched oauth2-proxy's refresh interval. With oauth2-proxy removed, `freepod-prod` and `freepod-dev` issue no tokens.
**Migration**: None. Dashboard sessions follow the Keycloak session through back-channel logout (platform-authentication).
