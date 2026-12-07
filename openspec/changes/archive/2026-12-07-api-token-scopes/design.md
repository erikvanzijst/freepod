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
- **SSH.** `user_ssh_key` holds an account's keys, unique on `(user_id, fingerprint)`.
  The resolver (`daemons/ssh-auth/resolve.go`) admits on one query over `deployment`
  and `user_ssh_key`, the only tables its role can read
  (`tf/app/caelus/ssh-resolver-bootstrap.sql`).
- **The CLI and 403.** The CLI tells the edge's `403` (an `insufficient_scope`
  challenge: "your account has no access to this environment") from the API's (JSON
  `detail`: a permission error) by the `WWW-Authenticate` header
  (`cli/src/freepod/api.py`).
- **Next changes.** A deployment-selection change will say which deployments a
  delegate reaches. `deployment-credentials` waits on both, and will issue the first
  restricted tokens.

## Goals / Non-Goals

**Goals:**

- Authorization looks at the caller's scopes, never at how the caller authenticated.
- A restricted caller cannot perform an action its grant does not name, including
  through a route added later.
- Scopes name actions only. No product, or other kind of resource, appears in them.
- Nobody's access changes. Every credential issued today is unrestricted.

**Non-Goals:**

- Issuing restricted tokens. The token endpoint and deployment credentials are
  `deployment-credentials`; user API tokens come later.
- Read-only or finer scopes. New names can be added without breaking anyone, because
  unknown names are ignored.
- Taking `admin` away from realm-issued CLI tokens. That is a separate decision; the
  operator tool `caelus` exists for administration either way.
- Limiting which deployments a caller reaches. That is a selection of resources, not
  an action, and belongs to its own change (D5).
- Interpreting an SSH key's stored scopes. Adding a key needs `deployments:write`, so
  every key opens every deployment of its account, as today.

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

### D3. Seven scopes: an area and an action

Every name is `<area>:read` or `<area>:write`, except `admin`. Write implies read.

| Route group | Needs |
|---|---|
| `GET /api/me`, `GET /api/me/handle`, `GET /api/me/tos-acceptance`; every anonymous route | nothing |
| `GET /api/users/{id}`, subscriptions (`GET`), usage | `account:read` |
| `DELETE /api/users/{id}`, `POST /api/me/handle`, `POST /api/me/tos-acceptance`, `PUT /api/subscriptions/{id}`, GitHub connect, disconnect and callback, `POST /api/feedback` | `account:write` |
| `GET /api/users/{id}/git`, GitHub installations, `GET` repositories | `git:read` |
| `POST` repositories, `POST` credentials | `git:write` |
| `GET` deployments (list, one), releases, builds, build logs, linked source; `GET /api/hostnames/{value}`; `GET` SSH keys | `deployments:read` |
| creating, updating, deleting, starting and stopping deployments; `POST` builds; `PUT` source (also `git:write`, below), `DELETE` source; `POST /api/artifacts`; `POST`/`DELETE` SSH keys; and, though they change nothing, vars (all methods), `/database`, `/bucket`, `/sftp`, `/log`, `/http-log`, `/access` (all methods) | `deployments:write` |
| every `require_admin` route, and the admin override everywhere (D4) | `admin` |

- **The action is part of every name from the start.** Scope names will be stored in
  templates and, later, in user API tokens. Adding `account:read` later beside a bare
  `account` would leave a name whose meaning has to be explained; renaming it would be a
  migration. Nothing is issued yet, so the names are cheap to get right now.
- **Read is what a dashboard shows.** A read scope opens descriptions of the account's
  resources and nothing that works as a credential or exposes someone else. Variables,
  database, bucket and SFTP credentials, application logs (anything the app prints,
  plus visitors' addresses) and access lists (other people's email addresses) need
  write. For an app built from source this costs nothing: whoever can deploy code to it
  can read its environment anyway.
- **Logs under write is a judgment call.** A future monitoring token could not tail
  logs. If that need appears, it gets its own `deployments:logs` scope rather than
  widening read.
- **The identity reads need no scope.** Without them, a client cannot even report whom
  it acts for. `freepod deploy` reads the handle (for the hostname) and the
  terms-of-service status (to stop before a deploy the API would refuse).
- **A deployment's linked source** (`/deployments/{id}/source`) belongs to the
  deployment, but linking one (`PUT`) also needs `git:write`. Otherwise a caller with
  only `deployments:write` could link any repository the owner's GitHub
  installation covers, build it, and read the code through the running app, a shell or
  SFTP: read access to every private repository, which the `git` scopes exist to gate.
  `git:write` is the scope that already reaches code, through minted credentials.
  Reading and unlinking a source need the deployment scope alone.

### D4. Routes declare their scopes, and undeclared means unrestricted callers only

- **Declaring.** Each route that resolves a caller declares the scopes that open it, or
  that it needs none, on the route itself. A declaration is a conjunction of
  alternatives; `PUT /source` needs `deployments:write` and `git:write`. The form is left to the implementation, as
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

### D5. Scopes name actions; which deployments a caller reaches is separate

An earlier draft had `deployments:custom:read|write`, scopes that reached only
deployments of the `custom` product. They were dropped before implementation was
committed:

- **Products are the platform's abstraction**, and the draft put one catalog product
  into the scope vocabulary, the API's authorization code and the SSH resolver.
- **Product is the wrong axis for a blast radius.** It hid an owner's Matrix server
  from a delegate, but exposed every `custom` app the owner deployed from anywhere,
  which deserves no less protection.

The direction instead follows fine-grained tokens elsewhere (GitHub's, for one):
permissions per area, plus a separate selection of resources. A later change adds a
deployment selection: all deployments for people, a chosen set for delegates, with a
delegate's own creations joining its set. Scopes stay as this change defines them, and
the selection decides which deployments they apply to.

### D6. SSH keys record the scopes of the credential that added them

- **Storage.** `user_ssh_key.scopes`, `Text`, `NOT NULL`, no default, in the
  `X-Freepod-Scope` format: `*`, or a space-separated list. The API writes the caller's
  scopes unchanged when the key is added, including scopes that mean nothing over SSH
  (`git:write`) and names it does not know. A submission cannot supply them.
- **Why record them now, when nothing reads them.** A key is a credential minted by
  another credential, and should inherit its grant without loss. Recording the grant
  from the first restricted caller on means the deployment-selection change can decide
  what such a key opens without guessing about keys added before it.
- **What a key opens is unchanged.** Adding a key needs `deployments:write`, so every
  key opens every deployment of its account, and the resolver does not change.
- **The migration** adds the column nullable, backfills `*` (every key so far was
  added by an unrestricted caller), then sets `NOT NULL`. With no default, a code path
  that forgets to set the scopes fails instead of storing an unrestricted key.
- **Uniqueness** stays `(user_id, fingerprint)`, so a key the account already holds is a
  duplicate whichever caller adds it.
- **The UI** shows a key's scopes in `SshKeysPanel` when they are not `*`, as stored,
  without interpreting them.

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
- [`deployments:write` alone reaches every deployment of the account] → True until
  the deployment-selection change. Nothing issues a restricted token before then, and
  `deployment-credentials` waits for it.

## Migration Plan

1. **app-auth:** set `X-Freepod-Scope: *` for sessions and realm tokens. The API
   ignores the header until step 2.
2. **The API:**
   - the migration adding `user_ssh_key.scopes`, backfilled with `*`. The init
     container migrates before the new pods replace the old ones, so for the length of
     the rollout, old pods answer `500` to adding an SSH key: their inserts omit the
     column, which has no default. That window is accepted.
   - scope enforcement, the effective admin check, and storing a key's scopes.

   Verify on dev with a session and a CLI token that nothing changed.
3. **Rollback:**
   - Rolling back the API: downgrade the migration first (`alembic downgrade -1`,
     which drops the column and the keys' stored scopes), then roll back the image.
     The old image's init container refuses an unknown revision, and old code cannot
     insert into a `NOT NULL` column it does not know.
