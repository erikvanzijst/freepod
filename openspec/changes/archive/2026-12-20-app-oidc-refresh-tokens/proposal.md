# Proposal

## Why

App-auth's OpenID Provider issues ID tokens that expire within 300 seconds and no refresh token. Relying parties that keep the ID token as their session, such as Hermes Agent's self-hosted OIDC sign-in, lose that session every five minutes and send the browser back through a full sign-in round trip. Refresh tokens are the standard OAuth 2.0 (RFC 6749 §1.5, §6) and OpenID Connect (Core §12) answer. The provider's original design left them out as additive and to be added later, and a curated Hermes product now needs them.

## What Changes

- The token endpoint returns a refresh token alongside the ID token and access token when a client redeems an authorization code.
- The token endpoint accepts `grant_type=refresh_token` from the client the token was issued to. It answers with a fresh ID token and a fresh access token for the same sign-in, following OpenID Connect Core §12.2: same `iss`, `sub`, `aud`, `azp`, `sid` and `auth_time`, a new `iat` and `exp`, and no `nonce`. It does not rotate the refresh token: the client keeps the one it holds.
- A refresh token lasts only as long as the sign-in it came from. It stops working when that browser's identity-provider session ends (the sign-in record is removed), when the deployment stops being an eligible client, when the user is removed from a `listed` deployment's access list, or after the identity provider's maximum session lifespan. Each refresh checks all of these again, so a refresh is also where the platform can cut off a signed-in app session.
- Refresh tokens are "online" only. The provider still does not support the `offline_access` scope (Core §11), and ignores it.
- Discovery metadata adds `refresh_token` to `grant_types_supported`.
- The provider still stores no issued token: a refresh token is sealed and self-contained, and its liveness comes from records the platform already keeps (sign-in records, deployments, access lists).
- **Not breaking.** RFC 6749 §5.1 makes the `refresh_token` field optional, so every compliant client already handles a response with or without it. Clients that ignore refresh tokens keep working unchanged. Clients that support them start using them with no change on their side.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `app-oidc-provider`: the "No refresh tokens and no username" requirement is removed (its "no username" clause already contradicted "ID tokens"); new requirements: refresh tokens issued with the code, the refresh grant, ID tokens from a refresh; refresh-token lifetime and revocation; refresh tokens are not stored; discovery advertises the refresh grant; the access re-check after the code also covers refresh tokens.

## Impact

- `daemons/app-auth`: the provider's token endpoint (`provider.go`), sealed refresh tokens using the existing keyring (`seal.go`), ID token issuance on refresh (`signer.go`), and sign-in record and deployment lookups in the store (`store.go`). Tests in `provider_test.go`, `store_test.go` and `e2e_test.go`.
- One nullable column: `app_auth_oidc_code.keycloak_sid`, so a redeemed code names the Keycloak session whose sign-in record its refresh token is bound to. No new table: refresh tokens are validated against existing sign-in records, deployments and access list entries.
- No chart or catalog change is needed for existing SSO products. Each one (BookStack, Discourse, Immich, Matrix, Nextcloud, PhotoPrism) is checked on dev, because a product whose OIDC library supports refresh tokens starts using them.
- Unblocks a curated Hermes Agent product whose Webapp signs in through the provider without re-authenticating every five minutes.
