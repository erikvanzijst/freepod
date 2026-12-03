# Spec Delta

## MODIFIED Requirements

### Requirement: The client acts correctly on the platform's status codes

The platform answers authentication failures as RFC 6750 §3 describes, with a
`WWW-Authenticate: Bearer` challenge. The client SHALL decide by the challenge's
`error` parameter and the body, as follows:

- **401 with `error="invalid_token"`** — the token is expired, malformed, or
  unverifiable. The client SHALL refresh and retry.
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

The client SHALL refresh at most once per request. If a retry after refreshing is
refused again, the client SHALL surface an authentication error and stop, so that a
status the credential cannot satisfy never becomes a login loop.

#### Scenario: An expired access token is recovered silently

- **WHEN** a request is refused with 401 and `error="invalid_token"`
- **THEN** the client refreshes the access token and retries the request once
- **AND** the command proceeds normally when the retry succeeds

#### Scenario: A rejected refresh falls back to a full login

- **WHEN** refreshing after a 401 with `error="invalid_token"` is itself refused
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
