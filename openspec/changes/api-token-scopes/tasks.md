# Tasks

## 1. app-auth states the scopes

- [ ] 1.1 In `admit`, set `X-Freepod-Scope: *` for sessions and realm-issued bearer tokens, and nothing for anonymous requests (design D2). Add the claim parser for tokens of other issuers: their `scope` claim, checked for the syntax `[a-z][a-z0-9:_-]*`, space-separated, refusing a missing, non-string or `*` claim with `invalid_token`. It is unit-tested here and not yet called from `admit`, because no second issuer exists until `deployment-credentials` wires one in. Update the existing tests that assert no scope header on a valid bearer (`platform_verify_test.go`, `traefik_test.go`). Verify with Go tests: a session and a realm token each get `*`, a realm token's own `scope` claim is ignored, an anonymous public request gets no header, and the claim parser accepts `deployments:custom git` and refuses `*`, `Admin` and a non-string.
- [ ] 1.2 Update `daemons/app-auth/README.md` (the reserved-header paragraph) `tf/app/README.md` (the `authResponseHeaders` note) and the comment in `tf/app/caelus/ingress.tf` that says the verifier never sets `X-Freepod-Scope`, to say the verifier sets the scope header. Verify that neither still calls it reserved or never set.

## 2. Caller scopes and route declarations in the API

- [ ] 2.1 In `api/app/deps.py`, parse `X-Freepod-Scope` into the caller's scopes (`*` = unrestricted, missing or empty = none, unknown names ignored), keep them on `request.state`, and add the effective-admin helper (design D2, D4). Verify with deps tests for each header form, and that the helper never writes `is_admin`.
- [ ] 2.2 Add the route declaration and enforce it in `get_current_user`: refuse with `403` and a `detail` naming the missing scope(s), without `WWW-Authenticate`; undeclared routes admit only `*` (spec `api-scopes`, design D4, D7). Publish each declaration in the OpenAPI document. Verify with tests for a declared route refused and admitted, an undeclared route refusing a caller with every named scope, and the refusal's body and headers.
- [ ] 2.3 Declare every authenticated route per design D3's table, write implying read, with the secret-bearing reads (vars, database, bucket, SFTP, logs, access) under write, and `PUT /source` also needing `git:write` (declarations are conjunctions of alternatives, design D4). Verify with a convention test that walks every route (descending into `_IncludedRouter.original_router`), fails on an authenticated route without a declaration, and pins the D3 classification of each route so a change to it is deliberate.
- [ ] 2.4 Route `require_admin`, `require_self` and every inline `current_user.is_admin` in `app/api` (releases, access, subscriptions, hostnames, products, vars) through the effective-admin helper (spec `authorization-guards`). Report the effective status as `is_admin` in `GET /api/me`. Verify with tests for an administrator with `*`, with only `deployments:write`, with only `admin` (admin routes open, another account's deployment `403`), with `admin deployments:read` (another account's deployment readable), `GET /api/me`'s `is_admin` for each, and `GET /api/products` hidden products; and with a test that fails on `.is_admin` read in `app/api` outside the helper.
- [ ] 2.5 Send `X-Freepod-Scope: *` from the test helpers in `api/tests/conftest.py`, and add it to the curl example in `.claude/skills/api-on-dev-db/SKILL.md`. Verify the existing authorization test matrix passes unchanged.

## 3. The custom deployment restriction

- [ ] 3.1 Add the dependency that loads the deployment named by `{deployment_id}` with its product, and attach it to every route with `{deployment_id}` (design D5). A caller holding neither `deployments:read` nor `deployments:write` gets `404` for a non-`custom` deployment. Otherwise the route's scope check runs against the product, a `deployments:custom` scope counting only for `custom`, and refuses with `403` naming the unrestricted scope. Verify with tests across the deployment routes (read, update, delete, builds, vars, logs, access, source, stop):
  - with only `deployments:custom:write`: a `custom` deployment is admitted, and a Nextcloud gets `404`;
  - with `deployments:read deployments:custom:write`: a Nextcloud read is admitted, and a stop gets `403` naming `deployments:write`;
  - linking a source with `deployments:custom:write` alone gets `403` naming `git:write`, and succeeds with `git:write` added;
  - a convention test requires the dependency on every such route.
- [ ] 3.2 Filter the deployment listing by the same visibility rule, and refuse creating a deployment of another product without `deployments:write` with `403` naming it (spec `api-scopes`). Verify with tests for the filtered listing and both creation outcomes.

## 4. Restricted SSH keys

- [ ] 4.1 Add the Alembic migration for `user_ssh_key.scopes` (`Text`): add it nullable, backfill `*`, then set `NOT NULL`, with no default. Add the model field and `scopes` in `SshKeyRead` (spec `ssh-key-data-model`, `ssh-key-api`, design D6). Verify with a `tests/test_migration_*.py` test for upgrade and downgrade, that existing keys read `*`, and that inserting a key without scopes fails.
- [ ] 4.2 Add the key-reach rule in the API (design D6) and a shared test table (scopes, product slug or none, expected answer) that both the API and ssh-auth test suites read. Verify the API's implementation against every row, including `*`, `deployments:write`, `deployments:custom:write` on `custom` and on another product, read scopes only, unknown names, and no product.
- [ ] 4.3 Store the caller's scopes when a key is added, refuse a submitted `scopes` field, hide keys that reach beyond `custom` from callers holding neither `deployments:read` nor `deployments:write`, and require `deployments:write` to delete such a key: `403` naming it when the caller can see the key, not-found when it cannot (spec `ssh-key-api`). Verify with API tests:
  - a `deployments:custom:write git:write` add stores exactly that, and a `*` add stores `*`;
  - a duplicate of a key with scopes `*` is refused, and the existing key keeps `*`;
  - with only `deployments:custom:write`, deleting a `*` key answers not-found and keeps it;
  - with `deployments:read deployments:custom:write`, the listing holds every key, deleting a `*` key gets `403` naming `deployments:write`, and deleting a custom-scoped key succeeds.
- [ ] 4.4 In `ssh-resolver-bootstrap.sql`, grant `SELECT (id, product_id)` on `product_template_version` and `SELECT (id, slug)` on `product`. Extend `resolveQuery` with the outer joins, return `k.scopes` and `p.slug`, apply the key-reach rule in Go, and add the `key_out_of_scope` cause (spec `ssh-auth-resolver`). Verify:
  - with `role_test.go`, that the grant allows exactly those columns;
  - the Go rule against every row of the shared table;
  - with resolver tests, that a custom-scoped key is admitted to a `custom` deployment, refused on another product and on a NULL product with cause `key_out_of_scope`, and that `*` keys behave as before.
- [ ] 4.5 Update `daemons/ssh-auth/README.md` (the role's grants and the shared rule) and show a key's scopes in `ui/src/components/SshKeysPanel.tsx` when they are not `*`. Verify with a UI test for both cases, and `npm run lint` and `npm test` in `ui/`.

## 5. Specs, docs and verification

- [ ] 5.1 Update the root `AGENTS.md` authentication bullet: the API authorizes on `X-Freepod-Scope`, routes declare their scopes, and undeclared routes admit only unrestricted callers. Verify by reading it against design D4.
- [ ] 5.2 Run the full `api/` suite (`-n 8` at most), `go test ./...` in `daemons/app-auth` and `daemons/ssh-auth`, and verify all pass.
- [ ] 5.3 On dev, after rolling out app-auth, then the API, then ssh-auth:
  - verify that the UI, `freepod status`, `freepod deploy` and `freepod shell` work as before;
  - verify that an administrator still sees the admin pages;
  - verify, with a request that sends `X-Freepod-Scope: deployments:custom:write` to the API pod directly (port-forward, bypassing the edge), that a Nextcloud answers `404` and `/api/me/tos-acceptance` refuses a POST with `403`.

## Workflow follow-up

- Review, then archive the change and sync its delta specs.
- Production rollout in the same order as dev (design Migration Plan).
- `deployment-credentials` is written against this change and ships after it.
