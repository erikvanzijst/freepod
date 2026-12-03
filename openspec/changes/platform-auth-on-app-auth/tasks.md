# Tasks

## 1. Edge preparation, inert (tf/app, dev then prod)

- [ ] 1.1 Move the `apex-headers` Middleware from `tf/app/login` into `tf/app/caelus` (same name and namespace semantics) and repoint its references. Verify `terraform plan` shows a move or recreate with no route losing the middleware, and that `curl -sI https://dev.freepod.eu/` still carries `X-Frame-Options: SAMEORIGIN`
- [ ] 1.2 Add the `strip-identity` headers Middleware (D8 list: every `X-Freepod-*` identity header, `X-Freepod-Jwt`, `Remote-User`, `X-Forwarded-User`, `X-Forwarded-Email`, `X-Forwarded-Preferred-Username`, `X-Freepod-Credential`, `X-Freepod-Scope`, `X-Auth-Request-User`, `X-Auth-Request-Email`) and put it first in the chain on `caelus-ingress` and `caelus-webhooks-ingress`. Verify on dev: an anonymous `GET /api/products` with an admin's spoofed `X-Auth-Request-Email`/`-User` returns the anonymous listing
- [ ] 1.3 Add `caelus-registry-token-ingress` (`Exact` path `/api/registry/token`, middlewares `strip-identity`, `apex-headers`, no forward-auth), with an in-line comment on why it bypasses authentication. Verify on dev that a tenant pod restart pulls its image, and that the API's access log shows the token request answered `200`
- [ ] 1.4 Update the comments in `tf/app/caelus/networkpolicy-api.tf` and `ingress.tf` to describe the routes as they now are (no change history). Verify `terraform fmt -check` and `terraform validate` pass
- [ ] 1.5 Apply 1.1–1.4 to `prod` after dev is verified, and confirm the 1.2 and 1.3 checks there

## 2. app-auth: the platform host (daemons/app-auth)

- [ ] 2.1 Make `APP_AUTH_PLATFORM_URL` required and derive the lowercased platform host. Add `APP_AUTH_API_AUDIENCE` (required) and `APP_AUTH_PLATFORM_GROUP` (optional). Verify `loadConfig` tests cover missing and malformed values
- [ ] 2.2 Broker: `eligible` checks the platform host before any store lookup and returns a platform marker (no preview fallback). Verify tests: platform host proceeds with a store that fails every query; another environment's apex is refused; a store row with the apex hostname is never consulted
- [ ] 2.3 Broker: for the platform host, send no `freepod_app` branding on `/start` and `/logout`, skip consent and the access list in `/callback`, and still read the handle and issue the code. Verify tests: no consent page and no consent row for the apex; the code record's host is the apex; the Keycloak auth URL has no branding parameter
- [ ] 2.4 Broker: read `groups` from the verified ID token into `identity`. For the platform host with a configured group, refuse non-members (missing, non-array or non-string entries count as not a member) with a `403` refusal page that names the environment and links to sign-out, issuing no code. Verify tests for member, non-member, no claim, malformed claim, and no group configured (production)
- [ ] 2.5 Verifier: the platform branch per D6. The canonical-path check gates public matching. `l` is ignored. The session path is reused, except that `callback` seals a platform-host session with a 12-hour TTL (seal expiry and cookie `Max-Age`) while tenant hosts keep 7 days (D4). A platform-host `401` carries `WWW-Authenticate: Bearer realm="freepod"`. Verify tests: a platform session 12 h + 1 min old is refused, a tenant session of the same age is accepted, and the cookie's `Max-Age` is 43200 on the apex. Verify table-driven tests for every row of the D5 outcome table and every scenario in *platform-authentication* that concerns the verifier, including `/api/static/../me` and `/api/static%2F..%2Fme` anonymous → `401`
- [ ] 2.6 Verifier: bearer verification per D5 steps 1–10. RS256-only allowlist, an 8 KiB cap, JWKS cache with a single-flight refetch throttled to 30 s, `503` while keys were never obtained, `typ`, `email_verified`, `sub`, audience string or array, group. Verify unit tests with a local RSA key served as JWKS: an HS512 refresh token, a `typ: ID` token, a `typ: Offline` token, the `account`-only audience, the other environment's audience, an expired token, `nbf` in the future, an unknown `kid` (single refetch, then `401`), random `kid`s within 30 s (one fetch), an unreachable JWKS (`503`), a group-denied token (`403`), a cookie plus a bad token (`401`), a cookie plus a valid token for another user (that user). Every refusal asserts its `WWW-Authenticate` value: `error="invalid_token"` on `401`, `error="insufficient_scope"` on `403`, none for no credential
- [ ] 2.7 Verifier: map claims to headers (D5 table, `PathEscape` name with the `preferred_username` fallback, no handle headers), set `X-Freepod-Credential` (`bearer` here, `session` on the cookie path, absent when anonymous, never on tenant hosts) and return the filtered `Cookie`. Verify `Authorization` and `X-Freepod-Scope` are never set in the response (tests assert their absence), and an extended `traefik_test.go` case shows Traefik deletes the client's `Authorization` on a platform-auth middleware
- [ ] 2.8 Verifier: tenant hosts stay byte-for-byte unchanged. A tenant request carrying a valid Freepod bearer token and no session is unauthenticated, and its `Authorization` header is left for the app. Verify a regression test plus the existing verifier test suite passing unchanged
- [ ] 2.9 Logging: refusals log a reason name, `azp` and `sub` only. Verify a test that captures log output for a refused token and asserts no part of the token, cookie or `kid` appears
- [ ] 2.10 Update `daemons/app-auth/README.md` (platform host, bearer path, new configuration, spec links). Verify `go test ./...` and `go vet ./...` pass in `daemons/app-auth`

## 3. API identity contract (api/)

- [ ] 3.1 Before rolling any API image from this group to an environment, confirm `strip-identity` is first in the live middleware chain of `caelus-ingress`, `caelus-webhooks-ingress` and `caelus-registry-token-ingress` (`kubectl get ingress -o yaml`) in that environment. Verify by recording the annotation values in the PR description
- [ ] 3.2 `deps.py`: read `X-Freepod-User`/`X-Freepod-Email`, falling back to the `X-Auth-Request-*` pair only when `X-Freepod-Email` is absent and never mixing the sets. Accept the `X-Freepod-*` identity only with `X-Freepod-Credential` of `session` or `bearer`, keep the kind on the request for dependencies, and read the `X-Auth-Request-*` fallback as `session`. Add `get_caller_name` (`urllib.parse.unquote`, not `unquote_plus`; capped at 200 characters; `None` when absent). Verify unit tests for each set, for identity without or with an unknown credential kind (anonymous), for mixed sets (new set wins whole), for `%2B` versus a literal `+`, and for UTF-8 names
- [ ] 3.3 Switch `api/tests/conftest.py`'s header helper and the test modules that spell the old names to `X-Freepod-*`, keeping one test module for the transition fallback. Verify the full `api/` suite passes (`-n 8`)
- [ ] 3.4 Add the public-path drift test (D9): walk the route table, find routes with no `get_current_user`/`require_*` dependency outside `/api/webhooks` and `/api/registry/token`, and assert each is matched by the public-path fixture that `tf/app` reads. Verify that removing a pattern from the fixture makes it fail
- [ ] 3.5 Update `api/README.md` "Public endpoints" to name the new list location and drop the skip-auth footgun text. Verify the README links resolve

## 4. app-auth deployment (tf/app/app-auth)

- [ ] 4.1 Pass `APP_AUTH_API_AUDIENCE` (`freepod-prod` / `freepod-dev` by workspace) and `APP_AUTH_PLATFORM_GROUP` (`freepod-dev` in `default` only). Verify `terraform plan` in both workspaces shows only the env additions
- [ ] 4.2 Add the platform-auth middleware definition (D8: `?p=` from `local.platform_public_paths`, `authResponseHeaders` = `Cookie` + `identityHeaders` + `X-Freepod-Credential` + `X-Freepod-Scope` + `Authorization`, `trustForwardHeader` unset, `authRequestHeaders` unset) and the `local.platform_public_paths` list converted from `skip_auth_routes` (method dropped, `/oauth2` and registry-token entries removed). Keep the fixture from 3.4 in sync. Verify a `terraform plan` snapshot of the rendered address decodes to the expected list
- [ ] 4.3 Build and publish a new app-auth image with a bumped version (never re-push a tag) and roll it to dev with the new configuration. Verify the pod is Ready and `curl https://login.dev.freepod.eu/healthz` answers `ok`
- [ ] 4.4 Check node pod capacity (max-pods per node in the current topology) and, if there is room, raise app-auth to 2 replicas with a PodDisruptionBudget (`minAvailable: 1`). Otherwise record in the PR that it stays at 1. Verify `kubectl get pdb,deploy -n login-dev`
- [ ] 4.5 Update `tf/app/README.md` for app-auth's new role on the apex. Verify `terraform validate`

## 5. Keycloak (tf/deps/keycloak-config)

- [ ] 5.1 Add the `groups` default scope to `freepod-apps-dev` only, and update the `scopes.tf` comment on the app-auth scope set to explain the dev difference. Verify with `kcadm get clients/<id>/default-client-scopes` that dev lists `groups` and prod does not, and that a fresh dev sign-in's ID token carries `groups` (via a broker debug test, or by decoding in a unit test fixture captured from dev)
- [ ] 5.2 Apply 5.1 in `tf/deps`. Verify a dev app sign-in and a prod app sign-in both still complete
- [ ] 5.3 Assert that no Freepod client (`freepod-apps-*`, `freepod-cli-*`) has a pairwise subject mapper. Verify with `kcadm` and record the output in the PR
- [ ] 5.4 Pin *Only the audience scopes put an API audience into a token*: every realm client keeps `full_scope_allowed = false` in `clients.tf`, with a comment saying the edge's audience check depends on it, and `freepod-prod`/`freepod-dev` define no client roles. Verify with `kcadm get clients` (fullScopeAllowed false everywhere) and `kcadm get clients/<id>/roles` (empty for both), and by decoding a dev `freepod-apps-dev` access token from a broker sign-in: its `aud` names neither API audience

## 6. UI (ui/)

- [ ] 6.1 Set the `freepod.auth.signedIn` localStorage flag on every successful `GET /api/me` (only when behind the platform edge), and release this on its own while oauth2-proxy is still in front. Verify a unit test for the flag, and that the flag appears in the browser on dev after signing in
- [ ] 6.2 Sign-in: `useStartSignup` (and any other `/oauth2/start` caller, such as `Landing.tsx`) navigates to `/.freepod/auth/login?rd=<encoded same-host path>`. Sign-out: `AppShell` navigates to `/.freepod/auth/logout?rd=/`. Verify unit tests assert the exact URLs, and `rd` is a path, never an absolute URL
- [ ] 6.3 401 recovery in the request layer per D11: clear the flag before navigating, navigate once, otherwise propagate. Verify tests: flag set + 401 → one navigation with the current path; flag absent + 401 → no navigation; a second 401 after a fresh load → no navigation
- [ ] 6.4 Review every UI consumer of `GET /api/products` for the admin-listing change (D9, R11). Where admins should still see the storefront view, filter out `visibility: admin`. Verify the gallery and catalog tests with an admin user fixture
- [ ] 6.5 Local development: `useAuthEmail` stores and sends `X-Freepod-Email`, and the comments in `AuthContext.tsx`, `client.ts` and `Landing.tsx` describe the platform edge, not oauth2-proxy. Verify `useAuthEmail.test.ts` passes and `npm run build` succeeds

## 7. Cutover and verification (dev, then prod)

- [ ] 7.1 Dev: after 10.3 (CLI published, App Studio image built), one `terraform apply` switching `caelus-ingress` to `strip-identity, platform-auth, apex-headers`, adding the `/.freepod/auth` path, rolling the UI image from group 6 and the API image from 10.4. Verify `kubectl get ingress caelus-ingress -n <ns> -o yaml` shows the chain, and `curl -sI https://dev.freepod.eu/.freepod/auth/login` answers `302` to `login.dev.freepod.eu/start`
- [ ] 7.2 Dev browser checks: anonymous landing; sign in; deep-link `rd`; sign out with Keycloak confirmation → landing; sign in as a second user; delete the session cookie and trigger an API call → one silent re-sign-in; a platform session past 12 hours (temporarily shortened TTL on dev) → one silent re-sign-in; non-member of `freepod-dev` → refusal page. Verify each with a screenshot in `var/`
- [ ] 7.3 Dev CLI checks with the new CLI: `freepod --env dev whoami` with the existing stored credential (no re-login); a forced refresh; `curl -H 'Authorization: Bearer garbage'` → `401` with `WWW-Authenticate: Bearer realm="freepod", error="invalid_token"` and a plain-text body; no credential → `401` without an error code; a non-member's token → `403` with `error="insufficient_scope"` and the CLI's group message; the previous CLI release → `426` with upgrade instructions. Verify by pasting the outputs into the PR
- [ ] 7.4 Dev integration checks: App Studio agent can call the API; tenant image pull through the registry token; Mollie test webhook; anonymous `GET /api/products` with spoofed `X-Freepod-Email`/`-User` of an admin → anonymous listing; cross-origin `POST` with a session cookie → `401`; `/api/static/../me` anonymous → `401`. Verify each response is recorded in the PR
- [ ] 7.5 Dev revocation check: Keycloak admin "Sign out" for the test user → their dashboard API calls get `401` within 10 s. Verify with timestamps
- [ ] 7.6 Dev: disable a test user in Keycloak without signing them out, and observe whether their platform session ends (back-channel) within 10 s. Verify the result is recorded in the runbook entry of 8.3 and the design's Open Questions answer
- [ ] 7.7 Prod, soon after dev passes (the new CLI meets oauth2-proxy's old codes on prod until then): repeat 1.5 (if not done), 4.3 and 7.1, then 7.2 (non-member check replaced by "any account is admitted"), 7.3 (with `--env prod`) and 7.4 (no Mollie webhook test). Verify the same evidence is recorded for prod

## 8. Removal and documentation

- [ ] 8.1 After both environments have run on app-auth for at least three days: delete `tf/app/login/`, the `module "oauth2-proxy"` block, and the `oauth2_proxy_*` variables and their `secrets.auto.tfvars` entries. Verify `terraform plan` in both workspaces destroys only oauth2-proxy resources, and `kubectl get deploy -n login` no longer lists oauth2-proxy after apply
- [ ] 8.2 `tf/deps`: make `freepod-prod`/`freepod-dev` audience-only (D12), regenerate their client secrets, and update the comments in `clients.tf` and `scopes.tf`. Verify an authorization request with `client_id=freepod-prod` is refused, and `freepod whoami` still works in both environments
- [ ] 8.3 Write the off-boarding runbook entry (disabling a user or removing them from `freepod-dev` ends platform access within 12 hours by itself; for an immediate cut-off, "Sign out" all of the user's Keycloak sessions first, then disable or remove) in the ansible runbooks repo or `tf/deps/README.md`, whichever already documents Keycloak user administration, including the 7.6 result. Verify a teammate can follow it on dev
- [ ] 8.4 API: remove the `X-Auth-Request-*` fallback and its test module. Verify the full `api/` suite passes and a request carrying only `X-Auth-Request-Email` is unauthenticated
- [ ] 8.5 Update `AGENTS.md`, `tf/README.md`, `tf/deps/README.md` and `tf/app/README.md` so no document describes oauth2-proxy as current. Verify `grep -rn "oauth2-proxy\|X-Auth-Request" --exclude-dir=archive AGENTS.md api/README.md tf/*/README.md daemons ui/src` returns nothing outside history

## 9. Spec housekeeping

- [ ] 9.1 Normalize the main specs `admin-list-deployments-endpoint`, `authorization-guards`, `logout-ui` and `mollie-webhook`: replace the stray `## ADDED Requirements` header with `## Requirements`, and add a `## Purpose` where missing. Verify `openspec validate platform-auth-on-app-auth --strict` reports no "archive would refuse" notes

## 10. CLI (cli/)

- [ ] 10.1 `cli/src/freepod/api.py`: decide refusals by the `WWW-Authenticate` challenge per *cli-authentication* (D15): `401` + `invalid_token` → refresh once and retry; `401` without an error code → stop with the sign-in command; `403` + `insufficient_scope` → stop with the group message, no re-login; `403` with JSON → the API's permission error. Same in the streaming path. No handling of the old inverted codes. Verify unit tests for each case, including a second `invalid_token` after refreshing → stop
- [ ] 10.2 Update the CLI's docs and the `cli-authentication` wording it quotes (README/DEVELOPMENT, docs portal pages on authentication errors), and bump the CLI version. Verify `pytest` in `cli/` passes and `grep -rn "403 from the edge\|invert" cli/ ui/docs` finds nothing stale
- [ ] 10.3 Publish the release (PyPI and the Homebrew tap) and build App Studio's image with it. Verify `freepod --version` from a fresh install and inside a new studio
- [ ] 10.4 API: raise `MIN_CLIENT_VERSION` in `api/app/client_version_gate.py` to the 10.3 release, in the API image rolled by 7.1. Move existing studios to the App Studio template from 10.3. Verify the gate's tests and a request with the previous version's `User-Agent` → `426`

## Workflow follow-up

- Archive with spec sync (`/opsx:archive`) once groups 1–9 are complete.
- Follow-up change: name the owner as "Name (email)" in access-list invitations, using `get_caller_name`.
- Follow-up change: a `suspended` flag on platform accounts, enforced on every authentication path (edge sessions, bearer tokens, SSH, registry, App Studio).
- Follow-up change: scoped API tokens on top of `X-Freepod-Credential` and the reserved `X-Freepod-Scope` (design D16).
