# Design

## Context

- **The edge says how a caller authenticated, not what it may do.** `app-auth` admits a
  platform request with `X-Freepod-Credential: session` or `bearer`
  (`daemons/app-auth/platform.go`, `admit`). `X-Freepod-Scope` is already stripped from
  client requests and listed in the API ingress's `authResponseHeaders`
  (`tf/app/caelus/ingress.tf`). The verifier never sets it, and the API never reads it
  (`platform-authentication`: the scope header is reserved).
- **The API authorizes on identity alone.**
  - `get_current_user` resolves the caller; `require_self` and `require_admin` guard
    routes (`api/app/deps.py`).
  - Several handlers read `current_user.is_admin` inline: `releases`, `access`,
    `subscriptions`, `hostnames`, `products` (hidden products) and `vars`.
- **The routes.** The API has 88 routes:
  - 15 resolve no caller (catalog reads, webhooks, the registry token, `/api/ssh`);
  - 1 resolves one optionally (`GET /api/products`);
  - 17 go through `require_admin`;
  - 37 go through `require_self`;
  - 18 call `get_current_user` and check ownership in the handler, if at all.

  FastAPI here wraps included routers in `_IncludedRouter`, so a route walk has to
  descend into `original_router.routes`.
- **"Custom" is a product slug.** Nothing in the API special-cases it. The CLI's
  `freepod deploy` finds it by slug (`CUSTOM_PRODUCT_SLUG = "custom"`). A deployment
  reaches its product through `desired_template_id` → `product_template_version.product_id`
  → `product.slug`.
- **SSH.** `user_ssh_key` holds an account's keys, unique on `(user_id, fingerprint)`.
  The resolver (`daemons/ssh-auth/resolve.go`) admits on one query over `deployment`
  and `user_ssh_key`, the only tables its role can read
  (`tf/app/caelus/ssh-resolver-bootstrap.sql`).
- **The CLI and 403.** The CLI tells the edge's `403` (an `insufficient_scope`
  challenge: "your account has no access to this environment") from the API's (JSON
  `detail`: a permission error) by the `WWW-Authenticate` header
  (`cli/src/freepod/api.py`).
- **Next change.** `deployment-credentials` is waiting on this one. It will issue the
  first restricted tokens.

## Goals / Non-Goals

**Goals:**

- Authorization looks at the caller's scopes, never at how the caller authenticated.
- A restricted caller cannot reach anything its grant does not name, including through
  a route added later or an SSH key it registers.
- Nobody's access changes. Every credential issued today is unrestricted.

**Non-Goals:**

- Issuing restricted tokens. The token endpoint and deployment credentials are
  `deployment-credentials`; user API tokens come later.
- Read-only or finer scopes. New names can be added without breaking anyone, because
  unknown names are ignored.
- Taking `admin` away from realm-issued CLI tokens. That is a separate decision; the
  operator tool `caelus` exists for administration either way.
- Restricting SFTP or shells beyond which deployments a key opens.

## Decisions

### D1. Two credential kinds, and scopes for authorization

`X-Freepod-Credential` stays `session` or `bearer`. It keeps answering the transport
questions it exists for, such as the cross-origin rule that applies only to cookies.
Every authorization decision reads the scopes. A token the platform issues later is a
`bearer` like any other, and differs only in its grant.

*Alternative: a credential kind per issuer (`deployment`, later `api-token`).* Every new
delegate would then be a new kind, with authorization branching on each. That is the
shape this change exists to avoid.

### D2. `*` means unrestricted, and only the verifier says so

- **The header.** The verifier sets `X-Freepod-Scope: *` for sessions and realm-issued
  tokens. For a token of another issuer, it copies the token's `scope` claim after
  checking its syntax (`[a-z][a-z0-9:_-]*`, space-separated). A token claiming `*` is
  invalid.
- **Why `*` rather than the full list.** Spelling out every scope would make the
  verifier part of the vocabulary: a scope added to the API would be missing for every
  human until app-auth learned it. With `*`, the vocabulary lives in the API alone and
  the verifier only checks syntax.
- **Missing means none.** The API reads a missing or empty header as no scopes. If a
  verifier or ingress bug drops the header, people are locked out loudly rather than
  restricted callers gaining access quietly.
- **The realm's own `scope` claim is ignored.** It holds OIDC scopes (`openid email
  profile`), not grants. Realm tokens are unrestricted because a person obtained them
  in the browser.

### D3. Nine scopes: an area and an action

Every name is `<area>:read` or `<area>:write`, except `admin`. Write implies read.

| Route group | Needs |
|---|---|
| `GET /api/me`, `GET /api/me/handle`, `GET /api/me/tos-acceptance`; every anonymous route | nothing |
| `GET /api/users/{id}`, subscriptions (`GET`), usage | `account:read` |
| `DELETE /api/users/{id}`, `POST /api/me/handle`, `POST /api/me/tos-acceptance`, `PUT /api/subscriptions/{id}`, GitHub connect, disconnect and callback, `POST /api/feedback` | `account:write` |
| `GET /api/users/{id}/git`, GitHub installations, `GET` repositories | `git:read` |
| `POST` repositories, `POST` credentials | `git:write` |
| `GET` deployments (list, one), releases, builds, build logs, linked source; `GET /api/hostnames/{value}`; `GET` SSH keys | `deployments:read` or `deployments:custom:read` |
| creating, updating, deleting, starting and stopping deployments; `POST` builds; `PUT` source (also `git:write`, below), `DELETE` source; `POST /api/artifacts`; `POST`/`DELETE` SSH keys; and, though they change nothing, vars (all methods), `/database`, `/bucket`, `/sftp`, `/log`, `/http-log`, `/access` (all methods) | `deployments:write` or `deployments:custom:write` |
| every `require_admin` route, and the admin override everywhere (D4) | `admin` |

- **The action is part of every name from the start.** Scope names will be stored in
  templates and, later, in user API tokens. Adding `account:read` later beside a bare
  `account` would leave a name whose meaning has to be explained; renaming it would be a
  migration. Nothing is issued yet, so the names are cheap to get right now.
- **Read is what a dashboard shows.** A read scope opens descriptions of the account's
  resources and nothing that works as a credential or exposes someone else. Variables,
  database, bucket and SFTP credentials, application logs (anything the app prints,
  plus visitors' addresses) and access lists (other people's email addresses) need
  write. For `custom` this costs nothing: whoever can deploy code to an app can read
  its environment anyway.
- **Logs under write is a judgment call.** A future monitoring token could not tail
  logs. If that need appears, it gets its own `deployments:logs` scope rather than
  widening read.
- **The identity reads need no scope.** Without them, a client cannot even report whom
  it acts for. `freepod deploy` reads the handle (for the hostname) and the
  terms-of-service status (to stop before a deploy the API would refuse).
- **A deployment's linked source** (`/deployments/{id}/source`) belongs to the
  deployment, but linking one (`PUT`) also needs `git:write`. Otherwise a caller with
  only `deployments:custom:write` could link any repository the owner's GitHub
  installation covers, build it, and read the code through the running app, a shell or
  SFTP: read access to every private repository, which the `git` scopes exist to gate.
  `git:write` is the scope that already reaches code, through minted credentials.
  Reading and unlinking a source need the deployment scope alone.
- **The product sits in the area, not in a separate claim.** That way read and write
  can cover different deployments, as in `deployments:read deployments:custom:write`:
  read everything, change only `custom`. The pattern extends to
  `deployments:<product slug>:<action>`; only `custom` exists for now.

### D4. Routes declare their scopes, and undeclared means unrestricted callers only

- **Declaring.** Each route that resolves a caller declares the scopes that open it, or
  that it needs none, on the route itself. A declaration is a conjunction of
  alternatives: `PUT /source` needs (`deployments:write` or `deployments:custom:write`)
  and `git:write`. The form is left to the implementation, as
  long as two conditions hold: `get_current_user` can read the declaration from the
  matched route (`request.scope["route"]`), and the declaration appears in the OpenAPI
  document.
- **Enforcing.** `get_current_user` reads the caller's scopes, compares them with the
  matched route's declaration, and refuses before any handler runs. A route without a
  declaration admits only `*`. So a route added and forgotten fails closed for
  restricted callers and still works for people.
- **A convention test** walks every API route and fails when one that resolves a
  caller has no declaration. It names the route, so the person adding it decides.
- **The effective admin check.** The caller is an administrator only if
  `user.is_admin` holds and the scopes include `admin` (or are `*`). That covers:
  - `require_admin` and `require_self`;
  - every inline `current_user.is_admin` in the routers, which goes through one helper.

  A test fails on an `.is_admin` read in `app/api` outside that helper. The helper must
  never assign to the ORM field, which would be flushed to the database.
- **`admin` adds, it does not replace.** `admin` alone opens the `require_admin` routes.
  Acting on another account's resources needs `admin` and the area scope the route
  needs, e.g. `admin deployments:read` to read another account's deployment. The admin
  override in `require_self` is checked after the route's area scope.
- **`GET /api/me` reports the effective status.** Its `is_admin` is the effective check,
  so a client never offers administration that the API would then refuse. With `*`, the
  only caller the UI uses, nothing changes.

### D5. The custom scopes are a resource restriction, enforced in one place per route

- **Visibility comes from read access.** A caller holding neither `deployments:read`
  nor `deployments:write` sees only `custom` deployments. Everyone else sees every
  deployment of the account.
- **One dependency** loads the deployment named by `{deployment_id}` and its product.
  - If the caller cannot see it, the answer is `404`.
  - Otherwise the route's scope check decides, against the product. A
    `deployments:custom` scope counts only for a `custom` deployment, so a refusal is a
    `403` naming the unrestricted scope.
  - With `deployments:read deployments:custom:write`, a Nextcloud can be read, and
    stopping it is a `403` naming `deployments:write`.

  The convention test requires this dependency on every route whose path holds
  `{deployment_id}`.
- **Listing** follows the same visibility rule.
- **Creating** checks the product of the requested template.
- **Upgrading** cannot change product (`DETAIL_CROSS_PRODUCT`), so update needs no extra
  check.
- **`404`, not `403`.** It matches the listing that omits the deployment, and does not
  confirm to a delegate which other apps the owner runs.
- **A slug, not a product flag.** There is one such product, and the CLI already keys on
  its slug. The key's restriction column stores a slug, so a future
  `deployments:<slug>:<action>` family would need no new storage meaning.
- **Billing.** A `custom` deployment on a paid plan leads to the owner's checkout, in
  the browser, as today. No scope can complete a payment.

### D6. SSH keys carry the restriction of the caller that added them

- **Storage.** A nullable `product_restriction` (`String(64)`) on `user_ssh_key`, set
  once from the caller's scopes when the key is added:
  - `custom` when the caller holds `deployments:custom:write` without `deployments:write`;
  - null otherwise.

  Uniqueness stays `(user_id, fingerprint)`, so a key the account already holds is a
  duplicate whichever caller adds it.
- **Visibility.** A caller without `deployments:read` or `deployments:write` sees only
  restricted keys. Deleting an unrestricted key needs `deployments:write`, so a delegate
  cannot remove the owner's laptop key.
- **The resolver** extends its query with two outer joins: `deployment` →
  `product_template_version` → `product`. It returns `k.product_restriction` and
  `p.slug`, and refuses with a new cause, `key_restricted`, when the restriction is
  set and `IS DISTINCT FROM` the slug, so a product that cannot be found refuses
  rather than admits.
- **Its role** gains column-level grants only: `SELECT (id, product_id)` on
  `product_template_version` and `SELECT (id, slug)` on `product`. That keeps the
  public-port service's reach as narrow as it is today. `role_test.go` exercises the
  same file.
- **Where the UI shows it.** `SshKeysPanel` marks restricted keys ("custom apps only"),
  so the owner can tell a studio's key from their own.

### D7. A missing scope is a plain API 403

The body is `{"detail": "This credential lacks the 'account:write' scope"}` (naming every
alternative when there are several), with no `WWW-Authenticate` header. An
`insufficient_scope` challenge from the API would make the CLI tell the user that
their account has no access to the environment. That message belongs to the edge's
group gate.

## Risks / Trade-offs

- [The header goes missing after a rollout, and everyone's requests are refused] →
  - Roll out app-auth before the API (Migration Plan).
  - The API rollout is verified with a session and a CLI token.
  - Failing closed is the intended direction.
- [Local development and tests call the API without the edge] →
  - The test helpers send `X-Freepod-Scope: *`.
  - The `api-on-dev-db` skill's curl example gains the header.
  - Tests for restricted callers send explicit lists.
- [A route classified too generously] → The D3 table is reviewed in this change, and
  the convention test keeps each classification next to its route.
- [`deployments:custom:write` is still broad: deleting the owner's `custom`
  deployments, reading their variables] → That is what a deploying agent needs. Finer
  scopes can be added as new names.
- [Keys that existing studios registered through a full login stay unrestricted] →
  Nothing restricted exists until `deployment-credentials`. That change decides how
  studios' old keys are retired.
- [A product slug renamed by an administrator changes which deployments a restricted
  key opens] → The `custom` slug is relied on by the CLI already; renaming it would
  break deploys first.

## Migration Plan

1. **app-auth:** set `X-Freepod-Scope: *` for sessions and realm tokens. The API
   ignores the header until step 2.
2. **The API:**
   - the migration adding `user_ssh_key.product_restriction`, nullable, no backfill;
   - scope enforcement, the effective admin check, the deployment restriction and the
     key restriction.

   Verify on dev with a session and a CLI token that nothing changed.
3. **ssh-auth:** the bootstrap with the new grants, then the resolver with the new
   query. It must follow step 2, because the query reads the new column.
4. **Rollback:**
   - Rolling back the API: it ignores the header again, and the column stays harmless.
   - Rolling back ssh-auth: it ignores restrictions. That is safe while no restricted
     key exists, which holds until `deployment-credentials` ships.
