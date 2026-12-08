# Proposal

## Why

App Studio's agent deploys with the `freepod` CLI, which needs the owner's credential.
Today the agent starts a device login, hands the owner a link and a code, and polls
until they approve it. The result is a login with the owner's full power, in a studio
that everyone on its access list can use. The platform created the studio for that
owner, so it can give the studio a credential of its own at deploy time. With
`api-token-scopes` and `deployment-selection`, that credential can be limited to what
the studio needs: building and running the apps in its selection. The CLI's credential helpers
(`cli-credential-helpers`) already redeem any token request record, so only the
platform side is missing.

## What Changes

- **Deployment credentials.**
  - A template opts in by granting scopes in its system values, e.g.
    `api.scopes: [deployments:write, git:write]`.
  - For such a deployment, the reconciler derives a credential,
    `fpd_<deployment>_<release number>_<mac>`, and publishes it into the deployment's
    namespace as a Secret holding a client credentials token request record.
  - Nothing secret is stored: the credential is recomputed to verify it, every release
    rotates it, and deleting the deployment revokes it.
- **A token endpoint**, `POST /api/oauth/token`, routed outside forward-auth like
  `/api/registry/token`.
  - It accepts the `client_credentials` grant with a deployment credential.
  - It answers with a five-minute access token for the deployment's owner, signed by a
    key of the API's own, whose `scope` is the template's grant.
  - A fixed ceiling caps every grant: a deployment credential can never hold `admin`,
    `account:*`, or any scope outside `deployments` and `git`.
  - Refusals are RFC 6749 errors.
- **The platform edge accepts those tokens** as bearer credentials alongside the
  realm's. It binds each issuer to its own keys and exempts the API's tokens from the
  development group gate. They reach the API as `bearer` with the token's scopes in
  `X-Freepod-Scope`, so the API needs no notion of where a token came from.
- **A chart contract**: an opted-in chart receives
  `caelus.api.secretName` and `.environment`, mounts the Secret by
  name, and never sees the credential in its values.
- **App Studio** opts in with `deployments:write git:write`, which reach only the
  studio's selection: the apps it created and those the owner added to it.
  - Its chart mounts the Secret and takes `FREEPOD_ENV` from the injected environment.
  - Its image configures a credential helper that reads the mounted record, after the
    CLI's own store, so an explicit `freepod login` in the studio still takes
    precedence.
  - The agent starts signed in with the studio's limited access. It can deploy and
    manage the apps in its selection, and cannot see or touch anything else.
- Terraform generates the HMAC keyring the credentials are derived from and the key the
  API signs access tokens with, and hands the public half to app-auth.

## Capabilities

### New Capabilities

- `deployment-credentials`: which deployments get a credential and with which grant,
  its format and derivation, the releases it is valid for, how it is published,
  rotated and revoked.
- `deployment-token-endpoint`: `POST /api/oauth/token`: the grant it accepts, how it
  authenticates the client, the ceiling on what it grants, the access token it issues,
  and its refusals.
- `deployment-credential-chart-contract`: what an opted-in chart receives and how it
  must use it.
- `app-studio-cli-credential`: the studio's `freepod` CLI holds the studio's limited
  access from the start, and how the studio falls back when it has no credential.

### Modified Capabilities

- `platform-authentication`:
  - bearer tokens may also be the API's own tokens, each issuer verified with its own
    keys only;
  - those tokens are exempt from the development group gate;
  - `/api/oauth/token` joins the routes outside authentication.

## Impact

- **Depends on `api-token-scopes`**, which defines the scope names, makes the verifier
  pass a non-realm token's `scope` claim to the API, and records an SSH key's scopes.
- **Depends on `deployment-selection`**, which limits a delegate,
  named by its token's `azp`, and the SSH keys it adds, to its own set of deployments.
  Both must be live first.
- **API (`api/`):**
  - a credential service (derivation, verification, record) and the grant ceiling;
  - the `/api/oauth/token` router;
  - reconciler publication and removal of the Secret and its
    `caelus.api` values;
  - template validation of `api.scopes`;
  - settings for the keyring, the signing key, the issuer and the audience;
  - `test_public_paths`.
- **app-auth (`daemons/app-auth/`):** the bearer verifier trusts a second issuer whose
  public keys come from configuration, and skips the group gate for it.
- **Terraform (`tf/app/`):** the HMAC keyring and the signing key with their
  distribution, the new outside-authentication Ingress for `/api/oauth/token`, and the
  network policy comment.
- **App Studio (`products/appstudio/`, `products/catalog/appstudio/`):**
  - the chart's mount and environment;
  - the image's config and AGENTS.md;
  - a new image and chart version;
  - the catalog's grant;
  - the user docs.
- No CLI change: client 0.31.0 redeems the record as it is. No database migration in
  this change.
