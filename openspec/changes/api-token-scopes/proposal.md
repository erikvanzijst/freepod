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
  `git`, `deployments` and `deployments:custom`, plus `admin`. Write implies read. Reads
  whose response holds secrets or other people's data (variables, credentials, logs,
  access lists) need write. A few identity reads need no scope.
- The API authorizes every authenticated route on the caller's scopes, deny by default:
  a route that declares no requirement admits only unrestricted callers, and a test
  requires every route to declare one.
- The `deployments:custom` scopes reach only deployments of the `custom` product: other
  deployments are absent from their listings and answer `404`.
- Administration needs the `admin` scope as well as an admin account, including the
  admin override on user resources.
- An SSH key keeps the scopes of the credential that added it, and those scopes decide
  at connection time which deployments it opens: a key added with
  `deployments:custom:write` opens only `custom` deployments, and the SSH resolver
  enforces that. A token without deployment read or write access sees and deletes only
  keys that reach no further than `custom`.
- Nobody's access changes: no credential the platform issues today is restricted.

## Capabilities

### New Capabilities

- `api-scopes`: the scope vocabulary, which routes each scope opens, the
  deny-by-default rule, the `custom` deployment restriction, and how the API answers a
  missing scope.

### Modified Capabilities

- `platform-authentication`: the scope header is set on every authenticated request
  instead of being reserved.
- `authorization-guards`: `require_admin` and the admin bypass in `require_self` also
  need the `admin` scope.
- `oauth2-token-auth`: realm-issued CLI tokens are unrestricted; the statement that the
  API has no notion of scopes goes.
- `ssh-key-data-model`: a key keeps the scopes of the credential that added it, and
  those scopes decide which deployments it opens.
- `ssh-key-api`: adding a key stores the caller's scopes; a caller without deployment
  read or write access sees and deletes only keys that reach `custom` deployments only;
  reads show the scopes.
- `ssh-auth-resolver`: a key opens only the deployments its scopes reach.

## Impact

- **app-auth** (`daemons/app-auth`): sets `X-Freepod-Scope` for sessions and realm
  tokens, and from the `scope` claim for tokens of other issuers once a later change
  adds one.
- **API** (`api/app/deps.py`, every router): the caller's scopes, route declarations,
  the deployment restriction, the effective admin check, a convention test over every
  route, and the test fixtures' headers.
- **Database**: a `scopes` column on `user_ssh_key`, backfilled with `*` (migration).
- **ssh-auth** (`daemons/ssh-auth`): the resolver query reads the deployment's product;
  its role gains column-level `SELECT` on `product_template_version` and `product`.
- **UI**: the SSH keys list shows a key's scopes when they are not `*`.
- **No CLI change.** A refusal is the API's JSON `403`, which the CLI already reports as
  a permission error.
