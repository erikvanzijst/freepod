# Proposal

## Why

The client has one source for its credential, the `tokens.json` cache, and it knows
how to use exactly one kind of credential: a Keycloak refresh token, posted to a
token endpoint built from a hardcoded issuer. Anything that wants to hand the client
a credential another way, such as a CI system holding a secret, an operating system
keychain, or a platform that provisions a credential into a container, has to forge
that file. A credential source should be pluggable, and the client should not need
to know where a credential is redeemed.

## What Changes

- A credential becomes a self-describing **token request**: an environment, a token
  endpoint, and the form fields to post there. The client redeems any such record
  the same way (an OAuth 2.0 token request) and no longer decides the endpoint or
  the grant for a stored credential.
- **Credential helpers**, modeled on git's: configured commands that the client asks
  to `get`, `store` and `erase` credentials, exchanging JSON on stdin and stdout.
  The configured list is read from `/etc/freepod/config.json`, then
  `$XDG_CONFIG_HOME/freepod/config.json`, or replaced by
  `FREEPOD_CREDENTIAL_HELPER`.
- The existing token cache becomes the built-in helper `store`, and the default
  when nothing is configured. Its file holds token request records; entries written
  by earlier clients remain readable, so nobody signs in again.
- Helpers are asked in order; the first answer for the targeted environment that
  yields an access token is used. A rejected record is erased and the next helper
  is asked before the client falls back to signing in.
- Renewing an expired access token asks the helpers again, so a credential that
  changed underneath a running command is picked up.
- `freepod login` finds the authorization, device and token endpoints through the
  issuer's OpenID Connect discovery document, and hands the result to the helpers
  with `store`. `freepod logout` sends `erase`.
- The CI deploy guide uses a helper that reads a credential from a CI secret,
  instead of writing the cache file.

## Capabilities

### New Capabilities

- `cli-credential-helpers`: the token request record, how helpers are configured
  and run, their `get`/`store`/`erase` protocol, the order in which the client
  consults them, and the built-in `store` helper.

### Modified Capabilities

- `cli-authentication`: login discovers its endpoints from the issuer and hands the
  credential to the helpers; durable, private caching becomes the built-in
  helper's property rather than the client's; sign-out erases through the helpers;
  renewing after an `invalid_token` refusal re-resolves the credential through the
  helpers before falling back to a login.

## Impact

- `cli/src/freepod/auth.py`, `config.py`, `api.py`, `cli.py` (`login`, `logout`,
  `whoami`), and a new module for helper configuration and invocation.
- `cli/tests/`: helper resolution, protocol, ordering, the built-in store's format
  and its reading of the earlier format, discovery.
- `cli/DEVELOPMENT.md` documents the mechanism for contributors.
  `ui/docs/developers/ci-deploys.md` changes its recipe. Helpers are not documented
  for users: they are an internal mechanism, and users cannot issue the credentials
  a helper other than the built-in one would return.
- Client version 0.31.0. No API, edge or infrastructure change. A client older than
  this one cannot read a cache file this one has written, and asks to sign in again.
