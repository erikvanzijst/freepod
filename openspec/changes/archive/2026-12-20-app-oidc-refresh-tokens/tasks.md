# Tasks

## 1. Issuing refresh tokens

- [x] 1.1 Add `refreshIdleTTL` (168 h) and `refreshMaxLifespan` (720 h) next to `signInRetention` in `store.go`, with a comment naming `realm.tf`'s `sso_session_idle_timeout` and `sso_session_max_lifespan`; verify `go build ./...`
- [x] 1.2 Add a `refreshGrant` type and a distinct seal purpose; on code redemption seal one (client ID, sub, email, name, handle, sid, Keycloak session ID, `auth_time`, absolute expiry = `auth_time` + max lifespan) with TTL `refreshIdleTTL` and return it as `refresh_token`; verify a `provider_test.go` case that a redeemed code's response holds `id_token`, `access_token` and `refresh_token`, and that the refresh token does not unseal under the access-token purpose or vice versa
- [x] 1.3 Ignore `offline_access` in authorization requests and keep it out of `scopes_supported`; verify a test that `scope=openid offline_access` proceeds to a code
- [x] 1.4 Add `refresh_token` to `grant_types_supported` in discovery; verify the discovery test asserts exactly `["authorization_code", "refresh_token"]`

## 2. The refresh grant

- [x] 2.1 Add a store lookup for the sign-in row by (Keycloak session ID, deployment) that returns its `sid`, in the Postgres store and the in-memory test store; verify a `store_test.go` case for present, absent and removed-by-`endSession` rows
- [x] 2.2 Accept `grant_type=refresh_token` at the token endpoint: authenticate the client as for codes, unseal the token, then check (in this order) client match, deployment eligibility, sign-in row with matching `sid`, access list for `listed` clients and absolute expiry. Answer `invalid_client` / `invalid_grant` / `invalid_scope` per the spec. Verify `provider_test.go` cases for each spec scenario under "Refresh grant", "Refresh tokens end with their sign-in" and "Access is checked again after the code" (removed while holding a refresh token)
- [x] 2.3 Validate an optional `scope` parameter against the supported scopes, and always answer the original scope; verify the `scope=openid admin` → `invalid_scope` test and a `scope=openid profile email` success test
- [x] 2.4 Issue the refreshed ID token through the signer with the grant's claims, `iat` now, `exp` now + 300 s, original `auth_time`, no `nonce`, and the sign-in's handle; verify tests for "Same sign-in, new times", "Nonce is not repeated" and "Handle claimed after sign-in"
- [x] 2.5 Return a new access token and a new refresh token (same absolute expiry, fresh idle window); verify tests that the previous refresh token still works, that one idle past `refreshIdleTTL` and one past the absolute expiry get `invalid_grant` (using the test clock), and that a token sealed with the previous keyring key still refreshes and comes back sealed with the new key
- [x] 2.6 Update `daemons/app-auth/README.md`'s provider section to say refresh tokens are issued, how long they last and what ends them; verify the README states the 168 h / 720 h lifetimes and the sign-out cut-off

## 3. End-to-end and products

- [x] 3.1 Extend `e2e_test.go` with sign in, refresh, sign out of the identity provider session (back-channel `endSession`), refresh again → `invalid_grant`; verify `go test ./...` passes in `daemons/app-auth`
- [x] 3.2 Deploy app-auth to dev, then for each SSO product deployment on dev (BookStack, Discourse, Immich, Matrix, Nextcloud, PhotoPrism) sign in, use the app past the 5-minute ID token lifetime, sign out of the dashboard, and note whether it refreshes; verify each still signs in and out as before, and record the results in the change
- [x] 3.3 On dev, run Hermes Agent with self-hosted OIDC as an SSO-enabled deployment of a dev template that declares `auth.oidc.redirectPaths: [/auth/callback]` (the Hermes product chart in progress, or a sandbox template); verify the Webapp stays signed in past 10 minutes without a page bounce, and that signing out of the dashboard ends it at the next refresh

### Dev results (2026-12-20)

Each product was signed in to in one browser and one Keycloak session, used past the ID token's 5 minutes, then signed out of the dashboard. Token-endpoint calls were read from the edge's access log.

| Product | Refreshes? | After dashboard sign-out | Signs in again |
|---|---|---|---|
| Hermes Agent | Yes, every ~5 min (`python-httpx`), no page bounce past 10 min | Next refresh got `invalid_grant`; Hermes cleared its cookies and showed its sign-in page | Yes |
| BookStack | No | Keeps its own session (no logout path), as before | Yes |
| Discourse | No | Signed out by its logout token, as before | Yes |
| Immich | No | Signed out by its logout token, as before | Yes |
| Matrix (Tuwunel) | No | Keeps its own session (no logout path), as before | Yes |
| Nextcloud | No | Signed out by its logout token, as before | Yes |
| PhotoPrism | No | Keeps its own session (no logout path), as before | Yes |

## Workflow follow-up

- Roll out to prod after the dev checks, then archive the change and sync the `app-oidc-provider` spec.
