# Design

This document is written to be audited. It states every trust boundary the change moves, every check in the order it runs, what each component believes and why, and how each existing spec still holds. The *why* is in proposal.md. The normative behavior is in `specs/platform-authentication/spec.md` and the deltas beside it; this document refers to those requirements by name, in italics.

## Context

### The edge today (`tf/app/login/main.tf`, `tf/app/caelus/ingress.tf`)

- **oauth2-proxy 7.x (chart 10.7.4)** runs in the `login` / `login-dev` namespace as Traefik forward-auth (`forward-auth` Middleware → `http://oauth2-proxy…:8080/oauth2/auth`). It authenticates against Keycloak client `freepod-prod` / `freepod-dev` with PKCE.
  - Its session is the host-only `__Host-freepod_platform` cookie, refreshed against Keycloak every minute (`cookie_refresh = 1m`, client access-token lifespan 60 s).
  - It accepts Keycloak JWTs as bearer credentials (`skip-jwt-bearer-tokens`, `bearer-token-login-fallback = false`) with audience = its own client ID.
  - In development it requires the `freepod-dev` group (`allowed_groups`).
  - Its `skip_auth_routes` (method + regex) let public API reads through anonymously. On those routes it neither injects nor strips identity headers.
- **The forward-auth Middleware** sends `Cookie` and `Authorization` to oauth2-proxy (`authRequestHeaders`). It copies back `X-Auth-Request-User` (subject), `X-Auth-Request-Email` and `Authorization` (`authResponseHeaders`). Because Traefik deletes every listed header before copying, and oauth2-proxy never returns `Authorization`, that list strips the client's token. **It sets `trustForwardHeader = true`.**
- **Routes on the apex** (`${var.domain}`):

  | Route | Middlewares | Backend |
  |---|---|---|
  | `/api` (Ingress `caelus-ingress`) | `forward-auth`, `apex-headers` | API |
  | `/api/webhooks` (Ingress `caelus-webhooks-ingress`) | `apex-headers` | API |
  | `/oauth2` (IngressRoute `oauth2-endpoints`, priority 100) | `apex-headers` | oauth2-proxy |
  | `/` (Ingress `caelus-ui-ingress`) | `apex-headers`, `strip-cookie` | UI (nginx) |

  `/api/registry/token` is reached through `/api` and is let through by two `skip_auth_routes` entries. Its caller, the node's container runtime, sends `Authorization: Basic …`. That route is the registry's token realm, `https://<domain>/api/registry/token` (`tf/app/main.tf`).
- **The API** (`api/app/deps.py`) resolves the caller from `X-Auth-Request-User` (subject, the join key) and `X-Auth-Request-Email` under *caller-identity-resolution*. Without an email header it raises `404 Not authenticated`. `get_optional_user` returns `None` instead. NetworkPolicy `caelus-api-ingress` admits only Traefik.
- **The SPA:**
  - It decides between landing page and dashboard from `GET /api/me` (401 → landing).
  - It starts sign-in at `/oauth2/start?rd=<absolute URL>` (`useStartSignup.tsx`) and signs out at `/oauth2/sign_out?rd=…` (`AppShell.tsx`).
  - API requests send `Accept: application/json`.
  - In local development (no `VITE_KEYCLOAK_ACCOUNT_URL`) it stores `{"X-Auth-Request-Email": …}` in localStorage and sends it itself (`useAuthEmail.ts`).

### app-auth today (`daemons/app-auth/`, archived designs `2026-09-28-app-authentication`, `2026-10-16-app-auth-owner-and-preview`, app-sign-out)

- **One Go process with two listeners.**
  - `:8080` is the verifier, reachable in-cluster only and used as forward-auth by every auth-enabled tenant app.
  - `:8081` is the broker and OpenID Provider, public at `login.<domain>`.
- **Verifier per request** (`verify.go` `ServeHTTP`):
  1. It reads host, URI and method from Traefik's `X-Forwarded-*`. The chart leaves `trustForwardHeader` unset, so those values are Traefik's own (app-authentication D4).
  2. `/.freepod/auth/{login,logout,callback}` are answered here.
  3. It opens `__Host-freepod_session`. The session is valid only if the sealed `Host` equals the request host and the session has not expired (7 days, not sliding).
  4. If the session names a Keycloak session (`ksid`), that session must not be ended; until the ended-sessions table has been read once, the answer is `503`.
  5. A state-changing request, or a WebSocket handshake, that another origin's page started is treated as anonymous.
  6. `l=1` applies the access list.
  7. With a session, or on a path matching the `p=` patterns: `200`, with identity headers and the request's cookies minus `__Host-freepod_*`.
  8. Otherwise a navigation gets a `302` to sign-in (nonce cookie plus `login.<domain>/start`), and anything else gets `401`.
- **Broker:**
  1. `/start` checks `eligible(host)`: a DB lookup of a live deployment with header auth on its applied release, or a `preview-` alias of one.
  2. It seals a flow cookie and sends the browser to Keycloak (`freepod-apps-<env>`, PKCE S256, nonce, signed `freepod_app` branding).
  3. `/callback` verifies the ID token, requires `email_verified` and `sid`, re-checks eligibility, applies the access list, reads the handle by subject, then checks consent (show the page or skip).
  4. `issueCode`: a 256-bit random code, stored as SHA-256 with host, identity, `ksid`, return path and the nonce digest, valid 60 s, single use. The browser is redirected to `https://<host>/.freepod/auth/callback?code=…`.
  5. The verifier redeems the code only if it is unused, fresh, issued for this host and matches the nonce cookie. It then seals the session.
- **Sign-out:** `/.freepod/auth/logout` → broker `/logout` (host re-checked) → Keycloak end-session (it asks the user to confirm, since no `id_token_hint` is sent) → broker `/signed-out` (sealed state) → app host. Keycloak's back-channel logout (`POST /backchannel-logout`) records ended `sid`s. Verifiers read them every 5 s, and every session from that `sid` dies.
- **Keyring:** `APP_AUTH_SESSION_KEYS` (`k1` today) seals sessions, flows, consent and logout state, each under its own purpose label. It is a Kubernetes Secret in the login namespace.
- **Configuration already present:** `APP_AUTH_PLATFORM_URL=https://<domain>` (used for icons only, optional), `APP_AUTH_TENANT_DOMAIN`, `APP_AUTH_LOGIN_URL`, `APP_AUTH_OIDC_ISSUER`, `APP_AUTH_OIDC_CLIENT_ID/SECRET`. Replicas: 1. No egress NetworkPolicy.

### Facts verified for this design

- **The shape of a CLI access token**, checked by decoding a `freepod-cli-dev` access token issued through the CLI's own refresh path; only claim names and values were printed. The header has `alg: RS256`. The claims are:
  - `iss: https://keycloak.freepod.eu/realms/freepod`
  - `typ: "Bearer"`
  - `aud: "freepod-dev"` (a single string, not an array)
  - `azp: "freepod-cli-dev"`
  - `email_verified: true`
  - `groups: ["freepod-dev", …]`
  - `sid`, `sub`, `email`, `name` and `preferred_username` are all present.

  The cached refresh tokens are `alg: HS512`, `typ: "Offline"`.
- **The `groups` mapper** (`tf/deps/keycloak-config/scopes.tf`) has `add_to_id_token = true` and `full_path = false`. Adding the `groups` scope to `freepod-apps-dev` therefore puts bare group names in the ID token the broker verifies.
- **The realm** does not override the access-token lifespan for the CLI clients (Keycloak's default, 5 minutes). Only `freepod-prod`/`freepod-dev` set 60 s.
- **Traefik forward-auth semantics** were verified for app-authentication (its design, Context) and are pinned by `daemons/app-auth/traefik_test.go`:
  - every `authResponseHeaders` entry is deleted, then copied from the auth response only if present there;
  - a non-2xx auth response is returned to the client with `Location` and every `Set-Cookie`;
  - a relative `Location` is resolved against the verifier's address;
  - with `trustForwardHeader` unset, `X-Forwarded-*` come from the real request;
  - without `authRequestHeaders`, every request header is sent to the auth server.
- **`url.PathEscape`** is what the verifier uses for `X-Freepod-Name`. It leaves `+` literal and encodes space as `%20`.
- **No WebSockets:** neither the API nor the CLI uses them. Log streaming is SSE over `GET` (`api/app/services/log_stream.py`).

## Goals / Non-Goals

**Goals:**

- One component decides who a browser or a CLI is, on the platform and on every tenant app.
- No new trust is extended:
  - a tenant app must not gain any way to obtain a credential that works on the platform;
  - a token or session for one environment must not work in the other;
  - the API must never see an identity the edge didn't set.
- No forced re-login for CLI users at cutover: they upgrade the CLI, and their stored credentials keep working. Browser users re-sign in once, silently while their Keycloak SSO session is alive.
- Access taken away at the identity provider (disabled user, removed from `freepod-dev`) ends platform access within 12 hours with no operator procedure, and within 10 seconds when the user's Keycloak sessions are ended.
- Leave room for scoped API tokens: the API knows how each caller authenticated, and the scope header is reserved at the edge.
- The API's view of identity stays a header contract, so local development, tests and the local-dev fallback keep working.

**Non-Goals:**

- Using `X-Freepod-Name` anywhere in the API (the "Name (email)" invitation). This change only delivers and decodes it.
- Sliding platform sessions. Decision 1: fixed 12-hour platform sessions (D4).
- Continuous group checks for browser sessions. Decision 3: at sign-in only, which the 12-hour lifetime bounds.
- A `suspended` flag on platform accounts. Wanted, enforced on every authentication path, but orthogonal to the edge; a separate change.
- Scoped API tokens themselves (D16 records what this change leaves ready).
- Gating tenant apps in development by `freepod-dev`. They are not gated today either.
- Moving SSE streams to re-check authentication mid-stream. A stream that began under a valid session runs until it closes, as today.
- Grafana, which keeps its own Keycloak client.

## Decisions

### D1: The platform host is a configured third kind of host inside app-auth

app-auth gains a notion of the **platform host**: the host part of `APP_AUTH_PLATFORM_URL`, lowercased. That variable becomes required (already set in `tf/app/app-auth`). The verifier and broker check `host == platformHost` **before** any database lookup, and take a separate branch when it matches.

- **Why configuration, not a database row:** the platform host must not depend on the tenant data model, and nothing a tenant controls may influence it. A deployment row with hostname `freepod.eu` cannot exist (the apex is a reserved hostname). Even if one did, the check order means the row is never consulted for that host. Traffic for the apex is routed by the platform's own Ingresses anyway, never by a tenant's.
- **Why inside app-auth, not a second service:** the platform needs exactly the session model app-auth already has (host-bound seals, code handoff, ended-session tracking, cookie stripping, cross-origin rule). A second service would duplicate the security-critical parts and split the keyring.
- **Alternatives rejected:**
  - (a) *Keep oauth2-proxy only for bearer tokens:* two components still decide identity on the same host, and the header contract stays split.
  - (b) *A `platform` pseudo-deployment row with `access: anyone` and a consent exemption:* it puts platform authentication at the mercy of data and migrations, and it would show up in every deployment query.
  - (c) *A dedicated `platform-auth` Go service sharing app-auth's library:* the same code in two processes, and two keyrings to rotate.

### D2: Browser sign-in reuses `freepod-apps-<env>` and the code handoff

The platform host signs in exactly like a header app (flow below). The only differences are in the broker's decisions, never in the cryptography or the handoff.

```
browser            Traefik (apex)          verifier :8080         broker login.<d>        Keycloak
  │ GET /.freepod/auth/login?rd=/x                                                          
  │──────────────────►│ forwardAuth ───────────►│ reserved(): set __Host-freepod_login=N    
  │◄──────────── 302 https://login.<d>/start?host=<apex>&rd=/x&n=H(N) ─────┘                
  │─────────────────────────────────────────────────────────────►│ eligible(): host==platformHost
  │                                                               │ seal flow cookie; authURL
  │◄────────────────────── 302 Keycloak /auth (no freepod_app) ───┘  (PKCE, nonce, state)
  │──────────────────────────────────────────────────────────────────────────────────►│ login/SSO
  │◄──────────────────────── 302 login.<d>/callback?code&state ───────────────────────┘
  │─────────────────────────────────────────────────────────────►│ open flow; exchange; verify
  │                                                               │ ID token (iss,aud,sig,nonce,
  │                                                               │ email_verified, sid)
  │                                                               │ eligible() again (platform)
  │                                                               │ group gate (if configured)
  │                                                               │ withHandle(sub)
  │                                                               │ NO consent, NO access list
  │                                                               │ issueCode(host=<apex>, …)
  │◄──────────── 302 https://<apex>/.freepod/auth/callback?code=C ┘
  │──────────────────►│ forwardAuth ───────────►│ redeem C: unused, ≤60 s, host==apex,
  │                   │                         │ nonce cookie matches → seal session
  │◄──────────── 302 https://<apex>/x  + Set-Cookie __Host-freepod_session ─┘
```

- **Why the existing client:**
  - Keycloak's SSO session is the one shared with every app sign-in. Signing out of the dashboard therefore signs the browser out of every app, and the other way round, as today.
  - Back-channel logout is already configured for that client, and the ended-session cache already applies to every session that carries `ksid`.
  - No new client, secret or redirect URI is needed.
- **Alternative rejected:** a second Keycloak client for the broker (`freepod-prod` with a `login.<d>/callback` redirect URI). It means two clients per environment for the same SSO session, a second back-channel registration, a second secret, and the broker choosing a client per host. Nothing is gained.
- **Branding:** none. The `freepod_app` parameter is omitted for the platform host (`authParams.brand` empty), so Keycloak shows its default Freepod pages. That is what the user sees today through oauth2-proxy.
- **The handle:** `withHandle` still runs (one indexed read by subject). The API ignores `X-Freepod-Username` (D10), so a missing or stale handle in a platform session is harmless.
- **Email verification:** the broker already refuses `email_verified: false`. *caller-identity-resolution* adoption relies on exactly that. oauth2-proxy enforced the same by default.

### D3: The platform host asks for no consent and applies no access list

The consent page exists because a tenant app is operated by someone other than Freepod (app-auth-broker *Consent before first disclosure*). The platform is Freepod, the first party, so the page would be misleading. `consented()` is not called and nothing is recorded in the consent table. The access list is a property of deployments; there is none here. The exemption is reachable only when the host string equals the configured platform host (D1). The host comes from the sealed flow (`f.Host`), which the broker sealed from the `host` query parameter it accepted, and again from the pending code's host when the verifier redeems it. A tenant cannot steer either into the platform branch without naming the platform host. A code for the platform host is only redeemable on the platform host (`rec.Host != host`).

### D4: Platform sessions are ordinary app-auth sessions that last 12 hours

There is no new session type. The platform session is `session{Sub, Email, Name, Handle, Host: <apex>, KeycloakSID}` sealed under the existing keyring with purpose `session`, a **12-hour TTL** (the seal's expiry and the cookie's `Max-Age` alike), host-only `__Host-` cookie, `SameSite=Lax`, `HttpOnly`, `Secure`, `Path=/`.

| Event | oauth2-proxy today | After this change |
|---|---|---|
| User signs out (dashboard or any app) | Dashboard: immediate (cookie cleared). Other browsers: ≤1 min (refresh fails) | Dashboard: immediate. Every session from that Keycloak session, any host: ≤10 s (back-channel + ended cache) |
| Operator "Sign out" of the user in Keycloak | ≤1 min | ≤10 s |
| User disabled in Keycloak, sessions left alone | ≤1 min (refresh fails) | **≤12 h**: the session expires and the silent sign-in that follows fails at Keycloak. Signing the user out makes it ≤10 s |
| Removed from `freepod-dev`, sessions left alone | Next request (oauth2-proxy re-checks the group in the stored session; refreshed claims within 1 min) | **≤12 h**: the broker refuses the next sign-in (decision 3). Signing the user out makes it ≤10 s |
| Keycloak session times out (SSO idle or max) | ≤1 min (refresh fails) | ≤12 h. Keycloak sends no back-channel logout for a timeout, so the platform session runs to its own expiry |
| Email or name changed in Keycloak | ≤1 min | At the next sign-in (≤12 h). The API resolves by subject, so the record is unaffected. Only the record's email update is delayed |
| Platform account deleted in the DB | API-side, immediate | Unchanged (API-side) |
| CLI credential revoked (offline session removed) | ≤ access-token lifetime (5 min) | Unchanged |

**Why 12 hours (decision 1).** With app-auth's tenant lifetime of 7 days, "sign the user out in Keycloak" would be the only way to take access away: off-boarding would be an operator procedure someone has to remember, and a user who is only disabled would keep the dashboard for up to a week. Back-channel logout doesn't close that gap, because Keycloak reports explicit sign-outs, not session timeouts. A shorter fixed lifetime costs almost nothing, because D11's lost-session recovery already re-signs the browser in through redirects alone while the Keycloak SSO session lives. Each renewal re-runs Keycloak's own checks (a disabled user cannot sign in) and the broker's group gate. 12 hours bounds revocation at the AAL2 re-authentication interval of NIST SP 800-63B (§4.2.3) and costs at most two silent round trips a day. The price is that an in-flight SPA action at the moment of expiry is not retried: the navigation to sign-in drops it, and the user repeats it.

- **Only the platform host changes.** The verifier picks the TTL by host when it seals the session in `callback`: 12 hours when `host == platformHost`, 7 days otherwise. Tenant sessions are untouched; app-auth-verifier *Session validity* already allows any lifetime up to 7 days.
- **Not sliding.** A sliding session would need a refresh-token store in app-auth (state, encryption at rest). A fixed lifetime plus silent sign-in gets the same re-check without it.
- **Immediate revocation** is still ending the user's Keycloak sessions (≤10 s through back-channel logout). The runbook entry is task 8.3. A `suspended` flag on platform accounts, enforced by every authentication path, is the intended next step and a separate change.

### D5: Bearer verification on the platform host

A new `bearerVerifier` in the verifier process. It applies **only** when `host == platformHost`. On any other host the verifier behaves exactly as today: it never reads `Authorization`, and the tenant chart's `authResponseHeaders` don't list it, so tenant apps keep receiving their own `Authorization` headers.

**Checks, in order. The first failure decides:**

1. `Authorization` is present → this request is decided by the bearer path (D6). Session cookies are not consulted.
2. The scheme is `Bearer` (case-insensitive) followed by one space and a token of at most 8 KiB, consisting of three base64url segments. Otherwise → **invalid**.
3. The header parses as JWS compact form with `alg` ∈ {`RS256`} (the realm's algorithm). Everything else is refused before any key lookup: `none`, every `HS*` (the realm's refresh tokens are HS512 and would otherwise be tried against nothing), `ES*`, `PS*`. The list is a constant, extended only by a code change.
4. The signature verifies against a key from the realm's JWKS, found by `kid`:
   - Keys are cached. An unknown `kid` triggers at most one JWKS refetch per 30 s (single-flight). After that the token is **invalid**.
   - If the keys have **never** been obtained (Keycloak unreachable since start), the answer is `503`, not invalid. A valid CLI credential is then not refreshed or discarded (*Signing keys that cannot be fetched are not a token failure*).
5. `iss` equals `APP_AUTH_OIDC_ISSUER` exactly (`https://keycloak.freepod.eu/realms/freepod`).
6. `aud`, whether a string or an array, contains `APP_AUTH_API_AUDIENCE` (`freepod-prod` / `freepod-dev`). Nothing else is accepted, `account` included (*Bearer tokens must name this environment's audience*).
7. `exp` is in the future, with no leeway. `nbf`, if present, is not in the future, with 60 s leeway for clock skew. `iat` is ignored.
8. `typ` equals `Bearer`. This rejects ID tokens (`typ: ID`), refresh and offline tokens (`Refresh` / `Offline`; already rejected at step 3), and logout tokens.
9. `sub` is non-empty, `email` is non-empty, and `email_verified` is boolean `true`. These are required for *caller-identity-resolution* adoption safety; *keycloak-user-realm* *Email verification gates record adoption*.
10. If `APP_AUTH_PLATFORM_GROUP` is set: `groups` is an array of strings containing it exactly. Otherwise → **group-denied**.

**Outcomes:**

| Path | Token verdict | Answer |
|---|---|---|
| protected | valid | `200`, identity headers from claims, `X-Freepod-Credential: bearer` |
| protected | invalid (steps 2–9) | `401`, `WWW-Authenticate: Bearer realm="freepod", error="invalid_token"`, `text/plain`, no `Location` |
| protected | group-denied (step 10) | `403`, `WWW-Authenticate: Bearer realm="freepod", error="insufficient_scope"`, `text/plain` naming the group |
| protected | keys never obtained | `503` |
| public (D9) | valid | `200`, identity headers, `X-Freepod-Credential: bearer` |
| public | invalid / group-denied | `200`, **no** identity headers |
| public | keys never obtained | `200`, no identity headers |

These are RFC 6750 §3's codes and challenges. oauth2-proxy answered the other way round (`403` for a bad token, `401` for the group), only because of how its JWT loader and group check were built (archived *add-oauth2-token-auth* D6). The CLI was written around that inversion and changes with this release (D15). A session-path `401` on the platform host carries `WWW-Authenticate: Bearer realm="freepod"` too, as RFC 9110 §11.6.1 requires of every `401`. Browsers show no prompt for the `Bearer` scheme. Tenant hosts' answers are unchanged.

**Claims to headers:**

| Header | Value |
|---|---|
| `X-Freepod-User`, `Remote-User`, `X-Forwarded-User` | `sub` |
| `X-Freepod-Email`, `X-Forwarded-Email` | `email` |
| `X-Freepod-Name` | `url.PathEscape(strings.TrimSpace(name))`, or `preferred_username` when `name` is empty, matching the broker's ID-token rule |

`X-Freepod-Username` and `X-Forwarded-Preferred-Username` are **not** set (the handle needs a DB read; the API doesn't use it). The `Cookie` returned is the filtered cookie set, as on the session path.

**Credential kind.** On the platform host the verifier also sets `X-Freepod-Credential`: `bearer` on this path, `session` on the cookie path, nothing when the request is anonymous. The API accepts an identity only together with it (D10), so every endpoint can tell how its caller authenticated. This is the hook scoped tokens need (D16). Tenant hosts don't get the header.

**Implementation:**
- `go-oidc` v3 is already a dependency: `oidc.NewRemoteKeySet` plus `IDTokenVerifier` with `Config{ClientID: <audience>, SupportedSigningAlgs: ["RS256"]}`. Its verification covers steps 3–7 (aud as string or array, issuer, expiry; `nbf` with leeway). Steps 2, 8–10 and the refetch throttle are ours.
- go-oidc's `RemoteKeySet` refetches on every unknown `kid` (concurrent fetches are deduplicated, not rate-limited). It is therefore wrapped by a `KeySet` that applies the 30 s throttle, or replaced by a small cache over the JWKS URL from discovery.
- Discovery is lazy and retried, as `oidcAuth.config` does for the broker.
- **No token, signature, `kid` or cookie value is ever logged.** Refusals log `reason` (step number name), `azp` and `sub` when parsed, never the header.

**Alternatives rejected:**
- *Token introspection at Keycloak per request:* revocation within seconds, but a Keycloak round-trip on every CLI request, Keycloak in the API's availability path, and an introspection credential. The 5-minute access-token lifetime is the accepted revocation window today and stays it.
- *Accept any realm token and check `azp` ∈ {`freepod-cli-<env>`}:* this replaces the designed audience binding (*oauth2-token-auth*) with a list that would have to track every client.
- *Also require `azp`:* considered as defense in depth. Rejected: the audience scope is assigned to the CLI clients only (*keycloak-user-realm* *Audience client scopes bind a token to one environment*, new scenario *No browser client receives an API audience*), so `aud` already implies the client set. Keycloak can also add a client to `aud` when a token carries that client's roles (the `roles` scope's audience resolution). That path is closed by two settings that are now requirements, not accidents (*keycloak-user-realm* *Only the audience scopes put an API audience into a token*): full scope is off on every client, and `freepod-prod`/`freepod-dev` define no roles. An `azp` list would be a second place to update when a third-party API client is registered, which *oauth2-token-auth* anticipates.

**What cannot pass as a platform bearer credential:**
- app-auth's own OIDC provider tokens: issuer `https://login.<d>`, signed with `APP_AUTH_OIDC_SIGNING_KEYS`. They fail at steps 4 and 5.
- Keycloak tokens issued to `freepod-apps-*`: no API audience, so they fail at step 6. They never leave the broker in any case.
- Grafana's tokens: audience `account` at most, so they fail at step 6.
- A token for the other environment: it fails at step 6.

### D6: Verifier decision order on the platform host

```
ServeHTTP(req):
  host, uri, method ← X-Forwarded-Host/-Uri/-Method        (Traefik-set; D8)
  if path under /.freepod/auth/          → reserved()      (unchanged; works for apex)
  if host == platformHost:
     public ← canonical(path, rawPath) && patterns.match(p, path)        (D9)
     if Authorization present:                                           (D5)
        verdict ← bearer.verify(header)
        switch:
          valid           → 200 + identity(claims) + X-Freepod-Credential: bearer + filtered Cookie
          public          → 200 + filtered Cookie (no identity)
          keys-unknown    → 503
          group-denied    → 403 insufficient_scope
          invalid         → 401 invalid_token
     sess, ok ← session(cookie, host)                                    (unchanged)
     if ok: ended/ready check (503 until first read; ended → !ok)        (unchanged)
     if ok && foreignInitiated(method, headers, host): ok ← false        (unchanged)
     # no `l` on the platform middleware; an `l` present is ignored here
     if ok || public → 200 (+ identity and X-Freepod-Credential: session if ok) + filtered Cookie
     navigation? → startLogin(host, rd) : 401 (WWW-Authenticate: Bearer realm="freepod")
  else: existing tenant path, byte-for-byte unchanged
```

**Notes for auditors:**
- The bearer branch skips the cross-origin rule on purpose. A bearer token is not ambient (the browser never attaches it), so a cross-origin page can only send one it already holds (*Bearer requests are exempt from the cross-origin rule*).
- The bearer branch skips the ended-session readiness gate. It does not depend on that cache.
- With both a cookie and `Authorization`, the cookie is ignored. This matches oauth2-proxy (*A bearer token takes precedence over the session cookie*) and removes any ambiguity about whose identity a request carries.
- The platform branch never honors `l`. The platform middleware is rendered by Terraform, not by a tenant chart, so `l` cannot appear unless the platform renders it. Ignoring it makes a mistake there harmless rather than fail-closed-for-everyone.

### D7: Development group gate

- **Configuration:** `APP_AUTH_PLATFORM_GROUP=freepod-dev` in the `default` workspace, unset in `prod`. It is read once at start.
- **Browser sessions:** in the broker's `/callback`, after the ID token verifies and before `issueCode`, the platform host requires `groups` ∋ group. On failure the broker renders the refusal page (status `403`), styled like the no-access page. It names the environment (`dev.freepod.eu`), shows the signed-in email and links to `/logout?host=<apex>&rd=/`, so the user can switch accounts. No code is issued and nothing is recorded.
- **Bearer:** D5 step 10, per request.
- **Missing claim:** Keycloak omits `groups` entirely for a user in no group. Absent, non-array or non-string entries all count as not a member (fail closed, as `allowed_groups` did).
- **Keycloak:** `freepod-apps-dev` gains the `groups` default scope. `freepod-apps-prod` does not; production has no gate, and the claim would be data the broker has no use for.
- **Privacy:** the ID token is consumed by the broker and discarded (app-auth-broker *Authentication against the identity provider*: tokens are never persisted or sent to apps). Tenant OIDC apps get ID tokens minted by app-auth's provider from its own claim set, which does not include `groups`. Tenant header apps get the fixed header set. Adding the claim to the dev client's ID token therefore discloses nothing to any tenant. The comment in `scopes.tf` ("no groups") is updated to say why dev differs.
- **Status codes:** group-denied bearer → `403` with `error="insufficient_scope"` (*cli-authentication* reads it as "valid credential, not permitted on this environment" and names the group). Invalid token → `401` with `error="invalid_token"`. Both are swapped from oauth2-proxy's (D5, D15).

### D8: Edge wiring on the apex (`tf/app/caelus/ingress.tf`)

**New Middlewares**, in the platform namespace:

1. **`strip-identity`** (`headers.customRequestHeaders`, each set to `""`), which removes:
   - `X-Freepod-User`, `X-Freepod-Email`, `X-Freepod-Name`, `X-Freepod-Jwt`, `X-Freepod-Username`;
   - `Remote-User`, `X-Forwarded-User`, `X-Forwarded-Email`, `X-Forwarded-Preferred-Username`;
   - `X-Freepod-Credential` (D5) and `X-Freepod-Scope` (reserved, D16);
   - `X-Auth-Request-User`, `X-Auth-Request-Email`.

   It is placed **first** on every route to the API, so client-supplied copies are gone before forward-auth runs. This does not rely on the forward-auth sanitizer (which covers only what it lists) and works on routes without forward-auth. The verifier needs none of these headers.
2. **`platform-auth`** (`forwardAuth`):
   - `address`: `http://app-auth.<login-ns>.svc.cluster.local:8080/verify?p=<P>`, where `<P>` is base64url without padding of the JSON array of public patterns (D9). That is the encoding the chart contract uses (`app-auth-chart-contract`), so the verifier's pattern cache is shared.
   - `authResponseHeaders`: `Cookie`, every header in `identityHeaders` (`daemons/app-auth/request.go`), `X-Freepod-Credential`, `X-Freepod-Scope` and `Authorization`. The verifier never sets `Authorization` or `X-Freepod-Scope`, so Traefik always deletes both on the way to the API. The two `X-Freepod-` additions are platform-only: they are not added to `identityHeaders`, so the tenant chart contract is unchanged.
   - `trustForwardHeader`: **unset (false)**. Security-critical: with `true`, a client's own `X-Forwarded-Host` would reach the verifier. Host binding of sessions and codes, and the `host == platformHost` branch, would then be decided by the client. The oauth2-proxy middleware this replaces has `true`; it must not be copied.
   - `authRequestHeaders`: **unset**, so every request header is forwarded. The verifier needs `Cookie`, `Authorization`, `Accept`, `Sec-Fetch-Mode`, `Sec-Fetch-Site`, `Origin` and `Sec-WebSocket-Key`. An allowlist here would silently break navigation detection or the cross-origin rule.

**Routes:**

| Route | Middlewares, in order | Backend | Why |
|---|---|---|---|
| `/api` (`caelus-ingress`) | `strip-identity`, `platform-auth`, `apex-headers` | API | authenticated API |
| `/.freepod/auth` (`caelus-ingress`, second path) | `strip-identity`, `platform-auth`, `apex-headers` | API (never reached: the verifier answers every reserved path with a non-2xx) | sign-in endpoints |
| `/api/webhooks` (`caelus-webhooks-ingress`) | `strip-identity`, `apex-headers` | API | callers authenticate in the request |
| `/api/registry/token` (new `caelus-registry-token-ingress`) | `strip-identity`, `apex-headers` | API | Basic credential must arrive intact; no session identity is used |
| `/` (`caelus-ui-ingress`) | `apex-headers`, `strip-cookie` | UI | unchanged |

- **Precedence:** Traefik's default router priority is rule length, so `PathPrefix(/api/registry/token)` beats `PathPrefix(/api)`, and `/.freepod/auth` beats `/`.
- `/api/registry/token` is an exact-path (`Exact`) Ingress path, so nothing else under `/api/registry/` escapes authentication.
- `caelus-api-ingress` (NetworkPolicy) still admits only Traefik, which is the sole client on all four API routes.
- **Removed:**
  - `tf/app/login/` entirely: the oauth2-proxy release, the `forward-auth`, `apex-headers` and `oauth-errors` Middlewares, and the `oauth2-endpoints` IngressRoute. `apex-headers` moves into `tf/app/caelus`, since it is shared by the apex routes and is not oauth2-specific.
  - The `module "oauth2-proxy"` block and its variables (`oauth2_proxy_client_ids`, `oauth2_proxy_client_secrets`, `oauth2_proxy_cookie_secret`).
- `ns_login` keeps naming the login namespace, which app-auth runs in.

### D9: Public paths

- **The list** is moved from `skip_auth_routes` to a Terraform local (`local.platform_public_paths`), method dropped. It keeps the same anchored patterns minus `^/oauth2/.*` and the two `/api/registry/token` entries, which become their own route.
- **Dropping the method** is safe: after the registry token moves, every entry was `GET` only. A non-`GET` request to a public path reaches the API anonymously and either matches no route (`405`) or hits an endpoint whose own dependency demands a caller (`404 Not authenticated`). The API's per-endpoint dependencies remain the authorization boundary (*The edge and the API agree on public paths*). The edge list is the first layer, not the only one.
- **Identity on public paths changes:**
  - A signed-in caller's public request now carries its identity. Before, oauth2-proxy neither injected nor stripped.
  - An anonymous one carries **none**: strip-identity runs first, and the verifier sets nothing. The old footgun (*Identity is never trusted on skipped routes*) is gone; `get_optional_user` becomes trustworthy on public routes.
  - One public endpoint already reads identity: `GET /api/products` uses `get_optional_user` and gives administrators the administrative listing, which includes `visibility: admin` products. Through oauth2-proxy's skip rule it never received an identity, so admins have always been served the public listing there. After the change a signed-in admin gets the administrative listing, as the endpoint documents. This is a visible change for admins only: the catalog and dashboard may list admin-visibility products for them. Task 6.4 checks every UI consumer of `GET /api/products` and filters by `visibility` wherever an admin should still see the storefront view. No other public endpoint depends on identity, and any that start to are now safe.
- **Canonical paths only** (*Only canonical paths can be public on the platform host*). Patterns are matched against the decoded `URL.Path`, but the API (Starlette) routes on its own decoding of the raw path. `^/api/static/.*` would match `/api/static/../me` or `/api/static%2F..%2Fme`.
  - Neither is exploitable today: Starlette does not resolve dot segments in routing, and `StaticFiles` refuses traversal.
  - The class of bug is removed rather than reasoned about, so the platform branch treats a non-canonical path as protected. A path is non-canonical if it contains:
    - a `.` or `..` segment;
    - an empty interior segment;
    - in `RawPath`, a percent-encoded `/` (`%2F`), `\` (`%5C`) or `.` (`%2E`), case-insensitive.
  - The tenant path is unchanged (its spec is untouched).
- **Drift:** the list is the second copy of a fact the API owns. It stays manual, as today, guarded by an API test. The test walks FastAPI's route table, finds every route with no `get_current_user`/`require_*` dependency outside `/api/webhooks` and `/api/registry/token`, and asserts each path is matched by a pattern in a fixture the Terraform list is checked against. `api/README.md` "Public endpoints" is updated to name the new location.

### D10: The API's identity contract and the transition

- **End state:** `get_current_user` / `get_optional_user` read `X-Freepod-User` (subject) and `X-Freepod-Email`, and accept them only with an `X-Freepod-Credential` of `session` or `bearer`; anything else is no identity. The credential kind is kept on the request (for example `request.state.credential`), where any dependency can read it. Nothing branches on it yet. A new `get_caller_name` dependency returns `urllib.parse.unquote(X-Freepod-Name)`. It must be `unquote`, **not** `unquote_plus`, because `PathEscape` leaves `+` literal. The result is truncated to 200 characters, and `None` is returned if the header is absent. `X-Freepod-Username` is not read: the API has the record and its handle. *caller-identity-resolution* is unchanged; only the header names change.
- **Transition (removed in phase 3):** read `X-Freepod-*` when `X-Freepod-Email` is present, else `X-Auth-Request-*`. Never mix one header from each set. The `X-Auth-Request-*` set carries no credential kind; it is read as `session`, since oauth2-proxy is what sets it until the cutover.
  - **This is safe only once `strip-identity` is live on every API route.** Before that, the oauth2-proxy middleware does not strip `X-Freepod-*`, and a client could send `X-Freepod-Email: <victim>` to a protected route. oauth2-proxy would authenticate the client as itself, and the API would prefer the spoofed header.
  - Hence migration step 1 (strip-identity) precedes step 4 (API), and task 3.1 checks for `strip-identity` in the live middleware chain before the API image is rolled.
- **Local development:** `useAuthEmail` stores and sends `X-Freepod-Email`. A stale localStorage entry with the old name just yields the email dialog again. Tests: `api/tests/conftest.py` builds the headers in one helper (`auth_headers`); it switches to the new names, and the 11 test modules that spell the old names are updated.

### D11: The SPA

- **Sign-in:** `useStartSignup` navigates to `/.freepod/auth/login?rd=${encodeURIComponent(path)}`, where `path` is a same-host path including query. The verifier's `safeReturnPath` rejects absolute URLs (they become `/`), which is what the code sends today.
- **Sign-out:** `AppShell` navigates to `/.freepod/auth/logout?rd=/`. Keycloak asks the user to confirm (branded, *keycloak-app-branding*), because the broker holds no `id_token_hint`. That is a visible change from oauth2-proxy's silent back-end logout.
- **Lost-session recovery** (decision 2, *The SPA recovers a lost session once*):
  - **The marker:** a localStorage flag `freepod.auth.signedIn` is set on every successful `GET /api/me`.
  - **On a `401`:** the request layer (`apiFetch`) checks for any `401` from an API request. If the flag is set, it removes the flag and calls `window.location.assign('/.freepod/auth/login?rd=' + current path)`. If not, it lets the error propagate as today (landing page).
  - **The loop guard:** the flag is removed *before* navigating and only set again by a successful `/api/me`. A sign-in that comes back without a working session therefore lands on the landing page, never in a loop.
  - **Local development** never sets the flag (no edge).
  - **First rollout:** the flag ships in phase 0 (task 6.1), while oauth2-proxy is still in front. Users with an open dashboard at cutover then get one silent re-sign-in instead of the landing page.
  - **Routine renewal:** with 12-hour sessions (D4), this is also how an expired platform session renews, at most twice a day for someone signed in all day. The navigation drops whatever request got the `401`; the user repeats it after landing back on the same path.
- `AuthContext`'s comment and `proxyAuth` naming are updated. The `VITE_KEYCLOAK_ACCOUNT_URL` switch keeps its meaning ("behind the platform edge").

### D12: Keycloak clients

- **`freepod-prod`/`freepod-dev` become audience-only:**
  - `standard_flow_enabled = false`;
  - `valid_redirect_uris = []`, `valid_post_logout_redirect_uris = []`;
  - `access_token_lifespan` reset (they issue none);
  - direct grants, service accounts and device grant stay off.

  They must keep existing, because the audience mapper (`included_client_audience`) names them and CLI tokens carry `aud: freepod-<env>`. **Keeping the audience string unchanged is what lets every CLI credential survive the cutover.** Renaming the audience would invalidate every stored refresh token's future access tokens until users re-run `freepod login`.
- The client secret becomes unused. It is rotated (regenerated) so the old one, which also sat in oauth2-proxy's environment, is dead, and it is removed from `tf/app` `secrets.auto.tfvars`.
- **`freepod-apps-dev`** gains `groups` (D7). `freepod-apps-prod` is unchanged.
- **Pinned, not new:** every client keeps `full_scope_allowed = false`, and `freepod-prod`/`freepod-dev` define no client roles. Both hold today (`clients.tf`). They become requirements because the edge's audience check depends on them (D5, *Only the audience scopes put an API audience into a token*).
- **Ordering:** the Keycloak changes for `freepod-prod`/`freepod-dev` (flow off) happen only in phase 3, after oauth2-proxy is gone. Disabling the flow earlier would break sign-in while oauth2-proxy still fronts the apex.

### D13: The verifier reads Keycloak's published keys

app-auth-broker *One login host per environment* said only the broker talks to the identity provider. The verifier now reads discovery and JWKS too: same process, same egress, same issuer URL, read-only, unauthenticated. The spec text is amended accordingly. app-auth has no egress NetworkPolicy, so nothing needs to open.

### D14: Availability

- **Before:** the dashboard, CLI and App Studio depend on oauth2-proxy (1 replica) and Keycloak (for refresh). Tenant header apps depend on app-auth (1 replica).
- **After:** all of them depend on app-auth. Keycloak is needed only for sign-in and for the first JWKS fetch.
- **Stateless replicas:** a pod's in-memory state is the pattern cache, the access-list cache (DB-backed), the ended-session cache (DB-backed), JWKS (re-fetchable) and lazy discovery. Codes, consent and ended sessions are in Postgres; flows, consent-in-progress and logout state are sealed into cookies or URLs.
- **Decision: run 2 replicas with a PodDisruptionBudget (`minAvailable: 1`)**, since app-auth now fronts the platform. The memory-noted max-pods constraint that kept it at 1 is re-checked before the cutover (task 4.4). If the nodes cannot take it, the change proceeds at 1 replica and the risk is recorded.

### D15: The CLI reads the RFC 6750 challenge

- **What changes in `cli/src/freepod/api.py`:** the status handling in `request()` and the streaming path decides by the `WWW-Authenticate` challenge (*cli-authentication* *The client acts correctly on the platform's status codes*):
  - `401` with `error="invalid_token"` → refresh once and retry (today's 403 path);
  - `401` without an error code → stop and say how to sign in;
  - `403` with `error="insufficient_scope"` → stop, name the group, no re-login (today's 401 message);
  - `403` with a JSON `detail` → the API's refusal, unchanged.
- **No transition logic.** The new CLI understands only the new contract, and everything ships in one go. Freepod has few CLI users, and they upgrade when asked.
- **Published at the prod cutover.** Dev is tested with the CLI built from the change's branch. App Studio's image installs the CLI from the repository's source, so a dev studio needs no published release either. The CLI is published (PyPI, then the Homebrew tap) just before the prod cutover apply, not earlier: the current CLI refreshes only on the edge's non-JSON `403`, the new one only on `401` with `invalid_token`, so a prod user who upgraded while oauth2-proxy still answers would fail once their five-minute access token expired. The API image rolled at each cutover raises `MIN_CLIENT_VERSION` (`api/app/client_version_gate.py`) to that release, and studios are moved to the App Studio template that carries it.
- **What an old CLI sees afterwards:** with a valid token, the API's `426` and its upgrade instructions. With an expired one, the edge's `401` stops it before the API, and it says to sign in. After signing in it gets the `426`. That one detour is accepted.

### D16: Room for scoped API tokens

Not in scope, but wanted: GitHub-style tokens narrowed to some deployments, endpoints or data. This change keeps that door open as follows.

- **Enforcement belongs in the API.** Whether a path names a deployment the token may touch is a data question the edge can't answer. Scopes would be a dependency beside `require_self`/`require_admin`, such as `require_scope("deployments:write", deployment_id)`. The verifier only carries what the credential says.
- **The API already knows the credential kind** (`X-Freepod-Credential`, D5, D10). A later change can require an explicit scope set on every `bearer` request, without "header absent means full access" ever being the rule.
- **`X-Freepod-Scope` is reserved now**: stripped first on every API route and listed in `authResponseHeaders` (D8). No client can forge it before anything reads it.
- **What the later change must decide:**
  - where tokens come from: Keycloak OAuth scopes, carried as the `scope` claim (RFC 9068 §2.2.3), which suit coarse scopes; or platform-issued tokens stored hashed with a resource list, which suit per-deployment scopes and user-managed tokens. The second needs a non-JWT branch in D5 step 2, which today refuses anything else as invalid;
  - optional-identity endpoints: `get_optional_user` hands a narrow token the full identity on public paths (for example the admin listing, D9), so scope checks must cover those too;
  - default deny: an endpoint that declares no scope must refuse scoped tokens, guarded by a route-table test like D9's drift test.

## Security analysis

The threats and their mitigations, with the requirement that pins each.

| # | Threat | Mitigation | Pinned by |
|---|---|---|---|
| S1 | **Identity header spoofing.** A client sends `X-Freepod-*` or `X-Auth-Request-*` to any API route | `strip-identity` first on all four API routes; `platform-auth` `authResponseHeaders` sanitizer; API reads one header set; tenant hostnames never reach API routes (parking guard) | *Client-supplied identity headers never reach the API*, *parking-page* |
| S2 | **Host spoofing**, to make a tenant request look like the platform host or vice versa | `trustForwardHeader` unset on `platform-auth`. Traefik sets `X-Forwarded-Host` from the routed request. Sessions and codes are sealed with their host and compared exactly | D8, *Browsers sign in to the platform through app authentication* |
| S3 | **A tenant obtains a platform credential** | Platform cookie is `__Host-`, host-only, on the apex. Tenant hosts are under `freepod.app` (another site) or custom domains, so the browser never sends it there; the verifier strips `__Host-freepod_*` on every host regardless. Keycloak tokens never reach apps. App-auth provider tokens fail bearer verification (issuer, keys). A tenant session is useless on the apex (host mismatch) | D5 "what cannot pass", *Bearer tokens are honored on the platform host only* |
| S4 | **Token type confusion** (ID, refresh, logout, provider, Grafana, other-environment tokens) | `alg` allowlist RS256; `typ == Bearer`; `iss` exact; `aud` ∋ env audience only; full scope off and no audience-client roles, so no other client's token gains the audience | D5 steps 3–8, *keycloak-user-realm* *Only the audience scopes put an API audience into a token* |
| S5 | **`alg` confusion / `none`** | Allowlist applied before key lookup; keys only from JWKS (asymmetric) | D5 step 3 |
| S6 | **Login CSRF / session fixation** on the apex | Unchanged mechanism: nonce cookie on the apex plus code bound to nonce digest and host, single use, 60 s | app-auth-verifier *Sign-in completes on the app's own host* |
| S7 | **Open redirect** via `rd` or `host` | `safeReturnPath` (same-host path only); broker eligibility before any redirect; platform host only from configuration | app-auth-verifier *Reserved sign-in paths*, app-auth-broker *Only deployments… are served* |
| S8 | **CSRF against the API** with a cookie session | `SameSite=Lax`; verifier's cross-origin rule (state-changing request from another origin's page → anonymous → `401`); the API's own `403` guard behind it | app-auth-verifier *Requests other origins' pages start are not identified*, platform-apex-edge |
| S9 | **Consent or access-list bypass** reaching tenant apps | The exemption keys on `host == platformHost`, checked before any DB lookup; a code for the apex is redeemable only on the apex | D1, D3 |
| S10 | **Dev gate bypass** | Session: checked at sign-in, from the verified ID token, missing claim = deny. Bearer: per request, same rule | D7 |
| S11 | **Raw token reaches the API** | `Authorization` in `authResponseHeaders`, never set by the verifier | *Bearer tokens and platform cookies never reach the API* |
| S12 | **Session cookie reaches the API or the UI** | Verifier cookie filter; UI route strips `Cookie` | same, *platform-apex-edge* |
| S13 | **Path confusion** on public patterns | Anchored patterns, path only (no query), canonical-path rule on the platform host | D9 |
| S14 | **JWKS amplification**: random `kid`s make the verifier hammer Keycloak | Refetch throttled to once per 30 s, single-flight | D5 step 4 |
| S15 | **Oversized or malformed `Authorization`** | 8 KiB cap and segment check before parsing | D5 step 2 |
| S16 | **Secrets in logs** | No token, cookie, code or `kid` logged; refusal reasons only | D5 |
| S17 | **Keyring compromise** (`APP_AUTH_SESSION_KEYS`) | The blast radius grows: sealing a session for the apex impersonates anyone on the platform. Before, the same power sat with oauth2-proxy's `cookieSecret`, a Secret in the same namespace. Net exposure is unchanged: one fewer secret, same location. Rotation procedure unchanged (add a key in front, drop the old one after 7 days) | Risks R3 |
| S18 | **app-auth DB role compromise** | A role that can insert `app_auth_code` rows with `host=<apex>` can mint platform sessions. The role is app-auth's least-privilege role (*app-auth-data-model*). Its write grant on codes is inherent to issuing them. This was previously limited to tenant apps | Risks R4 |
| S19 | **Revocation latency** | 12-hour platform sessions: a disabled or ungrouped user is out within 12 h unaided, within 10 s when signed out (D4 table) | D4, *Platform access is re-checked at every sign-in, at least every 12 hours*, runbook task 8.3 |
| S20 | **Verifier outage** | Fails closed on authenticated routes; webhooks, registry token and the UI keep working | *The platform fails closed* |

## Spec adherence

How each related spec holds after the change. Modified specs carry deltas in this change.

- **app-auth-verifier:** not modified. Every requirement applies to the apex as it does to a header app host: identity headers, client-supplied headers stripped, platform cookies stripped, session validity, public paths, unauthenticated requests, reserved paths, sign-in completion, fail closed, logout, cross-origin rule, ended sessions within 10 s. Two platform-only additions sit in *platform-authentication*, because they would change tenant behavior if stated in the verifier spec: the bearer branch, and canonical paths for public matching. *Allowed accounts* and *The no-access page* don't apply (no `l`).
- **app-auth-broker:** modified.
  - *One login host per environment*: JWKS reads by the verifier.
  - *Only deployments with authentication enabled are served*: platform host first.
  - *Any Freepod account may sign in*: dev gate.
  - *Consent before first disclosure*: platform exempt.

  The rest holds as written:
  - *Authentication against the identity provider*: PKCE, state, nonce, `email_verified`, `sid`, no token persisted.
  - *Single-use code handoff*.
  - *Session renewal without interaction*: an expired platform session re-signs silently when the SPA recovers (D11).
  - *Signing out at the identity provider*: the host check now admits the platform host through eligibility.
  - Preview and listed-entry requirements don't apply to the platform host.
- **app-sign-out:** *Ended sessions end header-app sessions* covers platform sessions; they are the same session type with `ksid`. Nothing new is sent to apps.
- **app-auth-data-model:** no schema change. *Sign-in code records* hold `host = <apex>` like any host. The consent table never gets platform rows. *Least-privilege database role* is unchanged: the platform branch reads only `user.handle` by subject, which `withHandle` already reads.
- **caller-identity-resolution:** unchanged behavior. Subject and verified email reach the API on both paths. Both the broker (ID token) and the bearer path (step 9) enforce `email_verified`, which keeps adoption by email safe.
- **cli-authentication:** modified (D15). The client decides by the RFC 6750 challenge:
  - `401` with `error="invalid_token"` means a bad token, so refresh and retry once.
  - `401` without an error code means no credential.
  - `403` with `error="insufficient_scope"` means a valid credential outside the group (message names the group).
  - `403` with JSON comes from the API.
  - `404` "not authenticated" can't occur through the edge.

  The spec's Purpose still says the statuses "do not follow the conventional reading"; that sentence is corrected when the delta is synced.

  *A credential problem surfaces on the first authenticated request* still holds: `/api/me` is protected.
- **oauth2-token-auth:** modified. Audience, clients, grants, device flow and offline access are unchanged. *Token errors are machine-readable* is replaced by *Token errors follow RFC 6750* (D5 table).
- **client-version-gate:** unchanged; only `MIN_CLIENT_VERSION` moves (D15).
- **keycloak-user-realm / keycloak-terraform-config / keycloak-google-identity-provider:** modified as described in D7 and D12. *Clients issue a public subject identifier* matters more now: the dashboard's subject comes from `freepod-apps-<env>` instead of `freepod-<env>`. With the realm's public subject type, a user's `sub` is their Keycloak user ID on every client, so records bound under oauth2-proxy keep matching. The apps clients have no pairwise mapper; task 5.3 asserts this.
- **platform-apex-edge:** framing headers cover `/.freepod/auth` (modified). *The API refuses state-changing requests other origins' pages start* still holds and now sits behind the verifier's equivalent rule. Requests from the trusted dev CORS origin go to a local API, never through this edge.
- **parking-page, mollie-webhook, authorization-guards, admin-list-deployments-endpoint, hostname-check-endpoint, garage-s3-edge, freepod-tls-termination:** header or route names updated. Behavior is unchanged.
- **registry-authorization:** unchanged. The token endpoint still receives the runtime's Basic credential, now through its own route.
- **Pre-existing spec defects:** `admin-list-deployments-endpoint`, `authorization-guards`, `logout-ui` and `mollie-webhook` main specs use a `## ADDED Requirements` header, which makes archive refuse deltas against them. They are normalized to `## Requirements` (plus a `## Purpose` where missing) before archiving (task 9.1).

## Risks / Trade-offs

- **R1. A disabled user keeps the dashboard for up to 12 hours** if only disabled. → The 12-hour lifetime bounds it without operator action (D4). For an immediate cut-off the runbook says "Sign out" of all the user's sessions in Keycloak, then disable (task 8.3). Test once on dev whether disabling a user in Keycloak 26 also sends back-channel logouts; if it does, the runbook says so (task 7.6). The `suspended` flag change will make this immediate on every path.
- **R2. Ordering hazard in the transition** (D10): an API that prefers `X-Freepod-*` behind an edge that doesn't strip it is an impersonation bug. → `strip-identity` ships first and is checked live before the API image (task 3.1). The API transition code is removed in phase 3.
- **R3. Keyring compromise now reaches the platform.** → Same exposure as oauth2-proxy's cookie secret today. Kept in a Secret in the login namespace; rotation procedure documented in `tf/app/app-auth/main.tf`.
- **R4. app-auth's DB role can mint platform sessions** through `app_auth_code`. → The role is least-privilege and used only by app-auth; the API's own role already implies full control. Acceptable; recorded for the audit.
- **R5. Single point of failure.** → 2 replicas + PDB (D14). Failure is closed for the API, open for the UI landing page and webhooks.
- **R6. A sign-out confirmation page appears on dashboard logout.** → Accepted UX change. The page is branded.
- **R7. Cutover signs every browser out once.** → Silent re-sign-in through the SPA marker (D11) while the Keycloak SSO session lives (idle 168 h). Users idle for longer see the landing page and sign in.
- **R8. The public-path list drifts** from the API. → API test (D9).
- **R9. Clock skew between the verifier and Keycloak** could refuse fresh tokens. → `exp` has no leeway, but tokens live for 5 minutes. `nbf` has 60 s leeway. Nodes run NTP.
- **R10. Stale name or email in platform sessions** for up to 12 hours. → The API resolves by subject. The name is display-only, and no consumer uses it yet.
- **R11. Admins see admin-visibility products on `GET /api/products`** once identity reaches public routes (D9). → Task 6.4 reviews the UI consumers before cutover.
- **R12. A request in flight when a platform session expires is dropped** by the SPA's re-sign-in navigation (D11), at most twice a day. → Accepted; the user lands back on the same path and repeats it.
- **R13. Old CLIs break at the cutover.** → Intended: one release, `MIN_CLIENT_VERSION` raised with it (D15). An old CLI with an expired token is told to sign in before it sees the upgrade notice.

## Migration Plan

Phases run on **dev first**, verified, then prod. Each tf step names its workspace (`default` = dev, `prod`). Dev can be cut over and verified completely without changing prod, provided the work reaches master in an order that keeps prod unaffected:

- **Master is prod's image source.** Prod runs `api:master` and `ui:master` with `imagePullPolicy: Always`, and every merge to master republishes those tags. A merged API or UI change therefore reaches prod at its next pod restart, whether or not anyone applies `prod`. Only changes that are harmless under oauth2-proxy are merged before the prod cutover. Dev runs the rest from images built from the change's branch (the `api_image`/`ui_image` overrides in the `default` workspace).
- **tf/deps is one state.** It has no workspaces and is applied from whatever checkout runs it. A Keycloak change applied from a branch is reverted by the next apply from master, so the Keycloak changes are merged first and applied from master. They are all harmless to prod (5.1 touches only `freepod-apps-dev`; 5.3 and 5.4 change nothing).
- **tf/app is shared code.** `prod` is applied only from master while the cutover wiring lives on the branch.
- **The CLI is published once, at the prod cutover** (D15). Until then dev is tested with the CLI built from the branch.

The phases below follow that order: everything in phase 0 merges to master and is inert on both environments; phase 1 runs on dev from the branch; phase 2 publishes the CLI, merges the branch and cuts prod over.

**Phase 0: inert preparation (no behavior change)**

1. **tf/app:**
   - add `strip-identity` and prepend it to `caelus-ingress` and `caelus-webhooks-ingress` (in front of oauth2-proxy's `forward-auth`);
   - add `caelus-registry-token-ingress` (`Exact /api/registry/token`, `strip-identity`, `apex-headers`).

   Verify:
   - an anonymous `GET /api/products` carrying an admin's spoofed `X-Auth-Request-Email` and `X-Auth-Request-User` returns exactly the anonymous listing (no `visibility: admin` products). The same check with `X-Freepod-*` is repeated after step 4, when the API reads them;
   - a tenant deployment's image pull (a pod restart on dev) still authenticates through the registry token endpoint.
2. **tf/deps:** `freepod-apps-dev` gains `groups`.
3. **app-auth image:**
   - platform branch (D1–D7);
   - new configuration `APP_AUTH_API_AUDIENCE`, `APP_AUTH_PLATFORM_GROUP` (dev);
   - `APP_AUTH_PLATFORM_URL` made required.

   Rolled with 2 replicas + PDB. Inert: no apex route reaches the verifier yet. The broker accepts `host=<apex>`, but the resulting callback lands on the UI, which ignores it.
4. **API image:** reads both header sets and the credential kind (D10). Merged only after step 1 is confirmed live in **both** environments, because the merge reaches prod's `api:master` at its next restart.
5. **UI image:** sets the signed-in marker (D11). URLs unchanged.

**Phase 1: dev cutover, from the branch**

6. Build the API and UI images and an App Studio image from the branch (the CLI is not published). Point the dev workspace's image overrides and App Studio's dev template at them. Then one `terraform apply` in `default`, from the branch, that:
   - switches `caelus-ingress` to `strip-identity, platform-auth, apex-headers`;
   - adds the `/.freepod/auth` path;
   - rolls the UI image with the new sign-in and sign-out URLs and 401 recovery;
   - rolls the API image with `MIN_CLIENT_VERSION` raised to the new CLI.

   Existing studios move to the App Studio template that carries the new CLI.

   oauth2-proxy stays deployed but unrouted for `/api`. `/oauth2/*` remains routed, so an old tab can still sign out.
7. **Verification checklist** (dev, then prod):
   - browser: anonymous landing; sign in; dashboard; deep link `rd`; sign out → landing; sign in as another user;
   - SPA 401 recovery after deleting the session cookie;
   - CLI (new release): `freepod whoami` with an existing stored credential (no re-login); an expired-token refresh path; a bad token → `401` with `error="invalid_token"`; no credential → `401` without an error code; an old CLI → `426`;
   - dev non-member: browser refusal page; CLI `403` with `error="insufficient_scope"` and the group message;
   - platform session older than 12 hours (a cookie sealed with a past issue time, or a shortened TTL on dev) → `401` and one silent re-sign-in;
   - prod non-member allowed;
   - App Studio agent calls the API;
   - registry pull;
   - Mollie test webhook (dev);
   - cross-origin `POST` with a cookie → `401`;
   - `/api/static/../me` anonymous → `401`;
   - Keycloak "sign out" of a user → dashboard `401` within 10 s.

**Phase 2: prod cutover, soon after dev is verified**

8. Publish the new CLI (PyPI, then the Homebrew tap). Point prod's App Studio template at the image from step 6.
9. Merge the branch. CI republishes `api:master`/`ui:master`; the `prod` apply from master (step 6's changes) rolls them. Remove the dev image overrides so dev follows `:latest` again.
10. Repeat the verification checklist (7) in `prod`.

**Phase 3: removal, after both environments have run a few days**

11. tf/app: delete `tf/app/login`, the oauth2-proxy variables and their tfvars entries.
12. tf/deps: `freepod-prod`/`freepod-dev` become audience-only (D12); rotate their secrets; update the `scopes.tf` and `clients.tf` comments.
13. API: drop the `X-Auth-Request-*` fallback.
14. Docs: `api/README.md`, `tf/*/README.md`, `daemons/app-auth/README.md`, `AGENTS.md`.

**Rollback:**
- *Phase 0:* revert the individual step; each is inert.
- *Phase 1–2:* re-apply with `caelus-ingress` pointing at oauth2-proxy's `forward-auth` and the previous UI image. The API reads both header sets, so no API rollback is needed. Users signed in through app-auth sign in once more through oauth2-proxy.
- *After phase 3:* rollback means re-creating `tf/app/login` from git and re-enabling the standard flow on `freepod-prod`/`freepod-dev`. Keep phase 3 until confidence is high.

## Open Questions

- Does Keycloak 26 send back-channel logouts when a user is disabled, without an explicit sign-out? This decides only the runbook wording (R1). The design and specs are the same either way.
  **Answered (dev, 2026-12-03):** no. A disabled user kept their Keycloak session and their platform session kept answering `200` for the whole 21 s observed; their CLI refresh token was refused at once. An admin "Sign out" ended the platform session in 1.35 s. The runbook therefore signs a user out before disabling them.
