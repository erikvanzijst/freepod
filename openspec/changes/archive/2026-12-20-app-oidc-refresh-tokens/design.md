# Design

## Context

The provider lives in `daemons/app-auth` (`provider.go`), and is our own code rather than Keycloak's. Today:

- **Access tokens** are sealed with the per-environment keyring (`keys.seal(accessPurpose, accessGrant{…}, accessTokenTTL, now)`) and stored nowhere. Userinfo unseals them and re-checks eligibility and the access list.
- **Each code redemption** records a sign-in row `(keycloak_sid, deployment_id) → subject, sid, signed_in_at` (`app_auth_sign_in`). The `sid` stays stable for that pair.
- **When Keycloak reports an ended session** through back-channel logout, `endSession` removes that session's sign-in rows and records the session as ended (`app-sign-out`).
- **Sign-in rows are aged out** a day after the realm's SSO session maximum lifespan (720 h). The realm's idle timeout is 168 h (`tf/deps/keycloak-config/realm.tf`).
- **The token endpoint** refuses any `grant_type` other than `authorization_code`.

See proposal.md for motivation and specs/app-oidc-provider/spec.md for the requirements.

## Goals / Non-Goals

**Goals:**
- Standard refresh tokens that existing clients either ignore or use with no change on their side.
- No new table. A refresh token's liveness comes from records the platform already keeps.
- A refresh token is never more powerful than the browser session it came from, as far as app-auth can see that session (see D4 for the one gap).

**Non-Goals:**
- Offline access (`offline_access`, OIDC Core §11). It's the opposite of the third goal.
- Refresh-token reuse detection, or a family of rotated tokens. See D3.
- Refresh tokens that grant anything beyond userinfo and new ID tokens. The access token keeps its existing reach.
- Back-channel logout changes. A refresh is an extra point where sessions get cut off, on top of logout tokens, and doesn't replace them.

## Decisions

### D1. Sealed, self-contained refresh tokens

A refresh token is `keys.seal(refreshPurpose, refreshGrant{…}, ttl, now)` with its own purpose string, so it can never be unsealed as an access token or anything else. `refreshGrant` carries:
- the client ID;
- `sub`, `email`, `name` and the handle from the sign-in;
- the app-facing `sid` and the Keycloak session ID;
- `auth_time`;
- the absolute expiry.

The seal's TTL is the idle window (D4).

- **Why:** this matches access tokens, needs no storage and no migration, and the keyring already handles rotation with any-key acceptance.
- **Alternative rejected: a hashed refresh-token table,** like `oidc_code`. It's needed only for reuse detection or individual revocation. Revocation is already covered by the sign-in row (D2), and reuse detection isn't required for confidential clients (D3).

### D2. Liveness = the sign-in row

On refresh, the provider unseals the token and runs these checks, in this order:
1. Client authentication, then: is the token's client the authenticated client?
2. Is the deployment eligible? When the client lookup finds no client, a second lookup tells a deleted deployment (`invalid_client`) from a live one that is no longer a client (`invalid_grant`). That's RFC 6749 §5.2's line: the latter still authenticated, and what was revoked is its grant.
3. Does a sign-in row `(keycloak_sid, deployment_id)` exist with the token's `sid`?
4. For a `listed` client: is the subject still the owner or on the list?
5. Is it before the absolute expiry?

Check 3 is the key one. `endSession` already removes the row when the browser's Keycloak session ends, and the retention job removes it after 30 days. Both cut off refresh with no new code path.

Check 3 needs the Keycloak session ID, which the stored code didn't carry: `app_auth_oidc_code` held only the app-facing `sid`, a one-way derivation. A nullable `keycloak_sid` column carries it from code issuance to redemption, so check 3 is a primary-key lookup. A code issued without it, during the rollout, yields no refresh token.

Check 4 requires the access list entry the sign-in bound. An unbound entry with the same email is someone removed and added back, who signs in again (issuing the code binds it).

- **Why compare the `sid` too:** it guards against a row recreated for the same Keycloak session. The `sid` is stable per pair today, so this costs nothing.
- **Alternative rejected: asking Keycloak whether the session is still alive** (token introspection or the admin API on each refresh). It adds a Keycloak round trip to every refresh, plus a privileged client, and still wouldn't see idle expiry any sooner than D4 does.

### D3. Refresh tokens are replaced on every refresh, and old ones keep working

Each refresh returns a new refresh token with a fresh idle window and the same absolute expiry. Earlier tokens stay valid until their own idle window ends.

- **Why replace them:** the new token carries the sliding idle window (D4). A stateless token can only slide by being re-issued.
- **Why no reuse detection:**
  - Every client of this provider is confidential: the token endpoint always demands the derived client secret.
  - RFC 9700 §4.14.2 asks for rotation with reuse detection, or sender-constraining, for **public** clients. For confidential clients, client authentication is what binds the token.
  - A stolen refresh token is useless without the client secret, and a stolen client secret already means the app is compromised.
- **Client behavior:** Hermes keeps the new token when given one and falls back to the previous one otherwise (`refresh_token_from`), so both work. A client that never stores the new token works until the first token's idle window ends.

### D4. Lifetimes mirror Keycloak's session settings

- **Idle window:** the seal TTL is the realm's `sso_session_idle_timeout` (168 h).
- **Absolute expiry:** carried in the grant as `auth_time + sso_session_max_lifespan` (720 h).

Both are constants next to `signInRetention` in `store.go`, which already mirrors the realm's maximum lifespan and names `realm.tf` as its source. A realm change updates them together. Keycloak doesn't send logout tokens when a session expires idle, so without D4 a refresh token would outlive an idle-expired browser session by up to 23 days.

- **The remaining gap:** a refresh never touches Keycloak, so an app in active use keeps refreshing after its Keycloak session expired idle, up to the absolute expiry. Signing out of the dashboard afterwards ends a newer session and doesn't reach the old sign-in record. Apps that keep their own sessions behave the same today, and back-channel logout doesn't fire for an expired session either.

### D5. ID tokens on refresh

The refreshed ID token is built by the same signer from the grant's claims, with:
- `iat` set to now;
- `exp` set to now + 300 s;
- `auth_time` from the grant;
- no `nonce`, per OIDC Core §12.2 ("SHOULD NOT have a nonce Claim").

The handle stays as it was at sign-in, because consent covered exactly those claims. The same goes for email and name, which keeps the refreshed token identical in identity to the original, as §12.2 asks for `sub`. A user who changes their email sees it in apps after their next full sign-in, the same as today.

### D6. `offline_access` is ignored, not rejected

An authorization request that includes `offline_access` proceeds without it.
- **Why:** rejecting it would break clients that always ask for it. That's common in libraries configured for providers like Auth0 and Okta, which require it to issue refresh tokens.
- **Spec basis:** OIDC Core §11 lets a provider ignore the scope, and the online refresh token they get is what they actually need.

### D7. Issued to every client, no per-template opt-in

- **Why:** RFC 6749 makes the field optional for clients, so issuing it can't break a compliant client, and an opt-in flag would be a bespoke knob each product chart has to learn.
- **The risk it brings:** a product whose OIDC library starts refreshing changes behavior. The tasks check every SSO product on dev before prod.

## Risks / Trade-offs

- **[Risk] A product starts refreshing and acts on a refresh failure differently than on a missing token.** For example, it signs the user out on `invalid_grant` after they sign out of Freepod. → That's the intended outcome, and matches back-channel logout. Each SSO product is checked on dev (sign in, wait past 5 minutes, use the app, sign out of the dashboard).
- **[Risk] Stateless tokens can't be revoked one at a time.** → They're revoked by their sign-in row (sign-out, ended session, deployment deletion), by the access list and by the deployment's eligibility. That covers every revocation the platform offers today.
- **[Risk] A leaked refresh token plus a leaked client secret gives up to 7 days of identity tokens per refresh window.** → Both are needed. The client secret lives in the deployment's Kubernetes secret, and either signing out or leaving the access list ends it.
- **[Trade-off] Email and name don't update until the next sign-in.** → Same as apps that keep their own sessions today, and §12.2 keeps the identity stable.
- **[Risk] The sign-in row lookup adds a database read to each refresh.** → One primary-key lookup. Refreshes happen at most every ~5 minutes per active browser.

## Migration Plan

1. Ship app-auth with the refresh grant. The very first response that carries a refresh token is the first change any client can observe. Existing sign-ins have no refresh token and simply keep working as before until their next sign-in.
2. Roll out to dev and check each SSO product, plus a Hermes Agent instance using self-hosted OIDC.
3. Roll out to prod.
4. **Rollback:** redeploy the previous app-auth. Clients holding refresh tokens get `unsupported_grant_type` on their next refresh, and must handle that as an expired session (a full sign-in round trip). That's what they did before the change.
