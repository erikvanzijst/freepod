# Proposal

## Why

Every API caller today holds the owner's full power, so there is no safe way to hand
a credential to software acting on a user's behalf, starting with the agent in App
Studio. Restrictions belong to what a token was granted, not to how it was obtained:
this change gives every authenticated request a set of scopes and makes the API
authorize on them, so later credentials (deployment credentials, user API tokens) only
have to choose a grant.

## What Changes

- Every authenticated request reaches the API with `X-Freepod-Scope`. Sessions and
  realm-issued bearer tokens carry `*`, unrestricted; a token issued by the platform
  carries the scopes in its `scope` claim. The header stops being reserved.
- A first scope vocabulary of `<area>:read` and `<area>:write` for the areas `account`,
  `git` and `deployments`, plus `admin`. Scopes name actions only; which deployments a
  caller reaches is left to a later deployment-selection change. Write implies read. Reads
  whose response holds secrets or other people's data (variables, credentials, logs,
  access lists) need write. A few identity reads need no scope.
- The API authorizes every authenticated route on the caller's scopes, deny by default:
  a route that declares no requirement admits only unrestricted callers, and a test
  requires every route to declare one.
- Administration needs the `admin` scope as well as an admin account, including the
  admin override on user resources.
- An SSH key records the scopes of the credential that added it, so that a later
  change can derive what a delegate's key opens. What a key opens does not change yet.
- Nobody's access changes: no credential the platform issues today is restricted.

## Capabilities

### New Capabilities

- `api-scopes`: the scope vocabulary, which routes each scope opens, the
  deny-by-default rule, and how the API answers a missing scope.

### Modified Capabilities

- `platform-authentication`: the scope header is set on every authenticated request
  instead of being reserved.
- `authorization-guards`: `require_admin` and the admin bypass in `require_self` also
  need the `admin` scope.
- `oauth2-token-auth`: realm-issued CLI tokens are unrestricted; the statement that the
  API has no notion of scopes goes.
- `ssh-key-data-model`: a key keeps the scopes of the credential that added it.
- `ssh-key-api`: adding a key stores the caller's scopes; reads show them.

## Impact

- **app-auth** (`daemons/app-auth`): sets `X-Freepod-Scope` for sessions and realm
  tokens, and from the `scope` claim for tokens of other issuers once a later change
  adds one.
- **API** (`api/app/deps.py`, every router): the caller's scopes, route declarations,
  the effective admin check, a convention test over every
  route, and the test fixtures' headers.
- **Database**: a `scopes` column on `user_ssh_key`, backfilled with `*` (migration).
- **ssh-auth**: no change.
- **UI**: the SSH keys list shows a key's scopes when they are not `*`.
- **No CLI change.** A refusal is the API's JSON `403`, which the CLI already reports as
  a permission error.
