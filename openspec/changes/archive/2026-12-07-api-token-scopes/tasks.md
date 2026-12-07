# Tasks

## 1. app-auth states the scopes

- [x] 1.1 In `admit`, set `X-Freepod-Scope: *` for sessions and realm-issued bearer tokens, and nothing for anonymous requests (design D2). Add the claim parser for tokens of other issuers: their `scope` claim, checked for the syntax `[a-z][a-z0-9:_-]*`, space-separated, refusing a missing, non-string or `*` claim with `invalid_token`. It is unit-tested here and not yet called from `admit`, because no second issuer exists until `deployment-credentials` wires one in. Update the existing tests that assert no scope header on a valid bearer (`platform_verify_test.go`, `traefik_test.go`). Verify with Go tests: a session and a realm token each get `*`, a realm token's own `scope` claim is ignored, an anonymous public request gets no header, and the claim parser accepts `deployments:write git:read` and refuses `*`, `Admin` and a non-string.
- [x] 1.2 Update `daemons/app-auth/README.md` (the reserved-header paragraph) `tf/app/README.md` (the `authResponseHeaders` note) and the comment in `tf/app/caelus/ingress.tf` that says the verifier never sets `X-Freepod-Scope`, to say the verifier sets the scope header. Verify that neither still calls it reserved or never set.

## 2. Caller scopes and route declarations in the API

- [x] 2.1 In `api/app/deps.py`, parse `X-Freepod-Scope` into the caller's scopes (`*` = unrestricted, missing or empty = none, unknown names ignored), keep them on `request.state`, and add the effective-admin helper (design D2, D4). Verify with deps tests for each header form, and that the helper never writes `is_admin`.
- [x] 2.2 Add the route declaration and enforce it in `get_current_user`: refuse with `403` and a `detail` naming the missing scope(s), without `WWW-Authenticate`; undeclared routes admit only `*` (spec `api-scopes`, design D4, D7). Publish each declaration in the OpenAPI document. Verify with tests for a declared route refused and admitted, an undeclared route refusing a caller with every named scope, and the refusal's body and headers.
- [x] 2.3 Declare every authenticated route per design D3's table, write implying read, with the secret-bearing reads (vars, database, bucket, SFTP, logs, access) under write, and `PUT /source` also needing `git:write` (declarations are conjunctions of alternatives, design D4). Verify with a convention test that walks every route (descending into `_IncludedRouter.original_router`), fails on an authenticated route without a declaration, and pins the D3 classification of each route so a change to it is deliberate.
- [x] 2.4 Route `require_admin`, `require_self` and every inline `current_user.is_admin` in `app/api` (releases, access, subscriptions, hostnames, products, vars) through the effective-admin helper (spec `authorization-guards`). Report the effective status as `is_admin` in `GET /api/me`. Verify with tests for an administrator with `*`, with only `deployments:write`, with only `admin` (admin routes open, another account's deployment `403`), with `admin deployments:read` (another account's deployment readable), `GET /api/me`'s `is_admin` for each, and `GET /api/products` hidden products; and with a test that fails on `.is_admin` read in `app/api` outside the helper.
- [x] 2.5 Send `X-Freepod-Scope: *` from the test helpers in `api/tests/conftest.py`, and add it to the curl example in `.claude/skills/api-on-dev-db/SKILL.md`. Verify the existing authorization test matrix passes unchanged.

## 3. Remove the product restriction

An earlier draft scoped deployments by product (`deployments:custom:*`). It was implemented, then dropped before commit (design D5); these tasks take it out.

- [x] 3.1 Remove `deployments:custom:read` and `deployments:custom:write` from the vocabulary in `api/app/scopes.py`, and declare every deployment route with `deployments:read` or `deployments:write` alone (`PUT /source`: `deployments:write` and `git:write`). Remove what existed only for the product restriction: `without_custom`, `key_opens`, `deployment_in_scope` and its convention test, `deployment_product_slug`, `deployment_visible`, `listed_product_slug`, `require_product_in_scope`, the `product_slug` filter of `list_deployments`, and the visibility check in `hostnames.py`. Keep a helper only where another task still calls it. Verify that `grep -rn custom api/app/scopes.py api/app/deps.py` finds nothing and that the pinned D3 classification in the route convention test names no product.
- [x] 3.2 Remove `api/tests/test_custom_scope.py`, and move any of its cases that test action scopes alone (a read-only caller refused a stop, linking a source without `git:write`) into `test_route_scopes.py` or `test_api_scopes.py`. Verify that a caller with `deployments:read` reads a deployment and gets `403` naming `deployments:write` on a stop, and that linking a source with `deployments:write` alone gets `403` naming `git:write`.

## 4. SSH keys record their scopes

- [x] 4.1 Add the Alembic migration for `user_ssh_key.scopes` (`Text`): add it nullable, backfill `*`, then set `NOT NULL`, with no default. Add the model field and `scopes` in `SshKeyRead` (spec `ssh-key-data-model`, `ssh-key-api`, design D6). Verify with a `tests/test_migration_*.py` test for upgrade and downgrade, that existing keys read `*`, and that inserting a key without scopes fails.
- [x] 4.2 Store the caller's scopes when a key is added, as now, and refuse a submitted `scopes` field. Remove the key-reach rule and everything that interprets stored scopes: `key_reaches_every_deployment`, the `every_key` filtering in the SSH key service and router, the `deployments:write` check on delete, and the shared table `daemons/ssh-auth/testdata/key-scopes.json` with the API test that reads it (spec `ssh-key-api`). Verify with API tests that a `deployments:write git:write` add stores exactly that, a `*` add stores `*`, a duplicate of a `*` key is refused and keeps `*`, and the listing returns every key with its scopes.
- [x] 4.3 Revert every change in `daemons/ssh-auth/` (`scopes.go`, the resolver query and `key_out_of_scope`, `role_test.go`, the shared fixtures, the README) and the new grants in `tf/app/caelus/ssh-resolver-bootstrap.sql`, except that `registerKey` in `fixtures_test.go` inserts `scopes = '*'`, which the `NOT NULL` column without a default requires. Verify that `git diff master -- daemons/ssh-auth tf/app/caelus/ssh-resolver-bootstrap.sql` shows only that insert, and that `go test ./...` passes there against a migrated test database.
- [x] 4.4 Show a key's scopes in `ui/src/components/SshKeysPanel.tsx` when they are not `*`. Verify with a UI test for both cases, and `npm run lint` and `npm test` in `ui/`.

## 5. Specs, docs and verification

- [x] 5.1 Update the root `AGENTS.md` authentication bullet: the API authorizes on `X-Freepod-Scope`, routes declare their scopes, and undeclared routes admit only unrestricted callers. Verify by reading it against design D4.
- [x] 5.2 Run the full `api/` suite (`-n 8` at most), `go test ./...` in `daemons/app-auth` and `daemons/ssh-auth`, and verify all pass.
- [x] 5.3 On dev, after rolling out app-auth, then the API:
  - verify that the UI, `freepod status`, `freepod deploy` and `freepod shell` work as before;
  - verify that an administrator still sees the admin pages;
  - verify, with requests that send `X-Freepod-Scope: deployments:read` to the API pod directly (port-forward, bypassing the edge), that a deployment reads, stopping it answers `403` naming `deployments:write`, and `/api/me/tos-acceptance` refuses a POST with `403`.

## Workflow follow-up

- Review, then archive the change and sync its delta specs.
- Production rollout in the same order as dev (design Migration Plan).
- A deployment-selection change limits which deployments a delegate reaches. `deployment-credentials` ships after both.
