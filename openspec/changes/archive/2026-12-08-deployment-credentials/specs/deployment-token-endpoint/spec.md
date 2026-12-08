# Spec Delta

## Purpose

The OAuth 2.0 token endpoint at which a deployment credential is redeemed for a
short-lived access token that acts for the deployment's owner within the scopes the
deployment's template grants, capped by a ceiling no template can exceed.

## ADDED Requirements

### Requirement: The endpoint redeems the client credentials grant

`POST /api/oauth/token` SHALL accept an `application/x-www-form-urlencoded` body with
`grant_type` `client_credentials`, authenticating the client either by `client_id` and
`client_secret` in the body or by HTTP Basic, but not both. Any other `grant_type` SHALL
be refused with `400` and `unsupported_grant_type`.

#### Scenario: Credentials in the body

- **WHEN** a request posts `grant_type=client_credentials`, the deployment's id as
  `client_id` and its credential as `client_secret`
- **THEN** it receives `200` with an access token

#### Scenario: Credentials by HTTP Basic

- **WHEN** a request posts `grant_type=client_credentials` with `Authorization: Basic`
  carrying the deployment's id and credential
- **THEN** it receives `200` with an access token

#### Scenario: Both forms at once

- **WHEN** a request carries client credentials both in the body and by HTTP Basic
- **THEN** it receives `400` with `invalid_request`

#### Scenario: Another grant

- **WHEN** a request posts `grant_type=refresh_token`
- **THEN** it receives `400` with `unsupported_grant_type`

### Requirement: A client that does not authenticate is refused as invalid_client

The endpoint SHALL answer `401` with `invalid_client` when the client credential is
missing, malformed, or not valid for the deployment the `client_id` names under
`deployment-credentials`, and when the deployment's owner has no bound identity-provider
subject. The answer SHALL be the same for a deployment that does not exist as for a
credential that does not match.

#### Scenario: A credential for another deployment

- **WHEN** `client_id` names one deployment and `client_secret` is the credential of
  another
- **THEN** the request receives `401` with `invalid_client`

#### Scenario: No credential

- **WHEN** a request posts only `grant_type=client_credentials`
- **THEN** it receives `401` with `invalid_client`

#### Scenario: A client id not in canonical form

- **WHEN** `client_id` is the deployment's id in uppercase or without dashes, with its
  valid credential
- **THEN** the request receives `401` with `invalid_client`

#### Scenario: A deleted deployment

- **WHEN** the credential of a deleted deployment is presented
- **THEN** the request receives `401` with `invalid_client`

#### Scenario: An owner never bound to the identity provider

- **WHEN** a valid credential is presented for a deployment whose owner has no bound
  subject
- **THEN** the request receives `401` with `invalid_client` and a description saying the
  owner must sign in to Freepod once

### Requirement: Refusals are RFC 6749 error responses

Every refusal SHALL be a JSON object with `error` and `error_description`, as RFC 6749
§5.2 defines. A `401` SHALL carry `WWW-Authenticate: Basic realm="freepod"`. The
description SHALL NOT contain the presented credential.

#### Scenario: An error body

- **WHEN** a request is refused
- **THEN** the body is a JSON object whose `error` is one of `invalid_request`,
  `invalid_client`, `unsupported_grant_type` or `temporarily_unavailable`, with a description that holds no part of
  the credential

### Requirement: The grant is the template's scopes under a fixed ceiling

The token's scopes SHALL be the scopes the deployment's desired template grants in
`api.scopes`, read when the credential is redeemed, less any outside
the ceiling: `deployments:read`, `deployments:write`, `git:read` and `git:write`. No
template SHALL be able to give a deployment credential `admin` or an `account` scope.

#### Scenario: A grant above the ceiling

- **WHEN** a template's grant holds `deployments:write` and `account:write` and one of
  its credentials is redeemed
- **THEN** the token's `scope` is `deployments:write`

#### Scenario: A changed grant

- **WHEN** a template version that adds `git:read` to the grant is released to a
  deployment
- **THEN** tokens issued for it from then on carry `git:read`

### Requirement: The token response is short-lived and holds no refresh token

A successful response SHALL be an RFC 6749 §5.1 token response with `token_type`
`Bearer`, `expires_in` `300`, `scope` the granted scopes, space-separated, and
`Cache-Control: no-store`, and SHALL carry no refresh token.

#### Scenario: No refresh token

- **WHEN** a studio's credential is redeemed
- **THEN** the response carries `expires_in` `300`, `scope`
  `deployments:write git:write` and no `refresh_token`

### Requirement: The access token is signed with the API's token key

The access token SHALL be an RS256 JWT signed with the first of the API's token signing
keys, naming that key's RFC 7638 thumbprint as `kid`.

#### Scenario: The edge can find the key

- **WHEN** an issued token's header is read
- **THEN** its `alg` is `RS256` and its `kid` is the thumbprint of the API's first token
  signing key

### Requirement: The access token names the owner and the deployment

The token's claims SHALL be `iss` `https://<platform domain>/api/oauth`, `aud` the
environment's API audience, `sub` the owner's identity-provider subject, `email` the
owner's email, `email_verified` `true`, `name` the owner's display name when set, `typ`
`Bearer`, `azp` `deployment:<deployment id>`, `scope` the granted scopes
space-separated, `iat`, and `exp` 300 seconds after `iat`.

#### Scenario: The issued token

- **WHEN** the credential of a deployment owned by alice@example.com (subject `3f2a…`)
  is redeemed on production
- **THEN** the access token's claims hold `iss` `https://freepod.eu/api/oauth`, `aud`
  `freepod-prod`, `sub` `3f2a…`, `email` `alice@example.com`, `typ` `Bearer`, `azp`
  `deployment:<id>` and `scope` `deployments:write git:write`, and expire five
  minutes after issue

### Requirement: An environment without keys refuses with 503

When the credential keyring or the token signing keys are not configured, the endpoint
SHALL answer `503` with `temporarily_unavailable` to every request, before checking it,
so a client keeps the credential it holds.

#### Scenario: Signing keys missing

- **WHEN** the API has no token signing key and a valid credential is presented
- **THEN** the request receives `503` with `temporarily_unavailable`
