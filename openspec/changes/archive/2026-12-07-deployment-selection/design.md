# Design

## Context

- **Scopes name actions only** (`api-scopes`). `deployments:write` reaches every
  deployment of the account, which is right for a person and too much for a delegate.
- **The first delegate is a deployment's credential** (`deployment-credentials`, not yet
  implemented). Its access token carries `azp` `deployment:<id>`, the scopes the
  template grants, and the owner as `sub`. App Studio is granted
  `deployments:write git:write`.
- **The edge** sets `X-Freepod-Scope` from a non-realm token's `scope` claim through a
  parser that `deployment-credentials` wires in (`daemons/app-auth/scope.go`). Identity
  headers a client sends are stripped on every API route (`tf/app/caelus/ingress.tf`,
  `local.identity_headers`); the verifier's are passed through `authResponseHeaders`.
- **The API** resolves the caller in `get_current_user` (`api/app/deps.py`) and checks
  route scopes there. 27 routes carry `{deployment_id}`, 30 with this change's three. Deployments are listed by
  `list_deployments`, created by `create_deployment` and marked `deleting` by
  `delete_deployment` (`api/app/services/deployments.py`); rows are never removed.
- **SSH.** `user_ssh_key` belongs to an account and records the adding caller's scopes.
  The resolver (`daemons/ssh-auth/resolve.go`) admits on one query over `deployment` and
  `user_ssh_key`, the only tables its role reads.

## Goals / Non-Goals

**Goals:**

- A delegate reaches only deployments it created or the owner handed it.
- The selection is data the owner controls, effective on the next request and
  connection, never baked into a token or copied into a key.
- People see no change.

**Non-Goals:**

- A UI for a delegate's selection. The endpoints come now; the dashboard follows.
- Selecting Git repositories. The owner's GitHub installation already chooses which
  repositories the platform reaches.
- Delegates other than a deployment's credential, such as user API tokens. The
  delegate's `<kind>:<id>` form leaves room for them.
- Limiting account-area reads (subscriptions, usage) that mention deployments. No
  delegate is granted an `account` scope (`deployment-credentials`' ceiling).

## Decisions

### D1. The delegate travels in its own header, from the token's `azp`

- **The verifier** sets `X-Freepod-Delegate` to a non-realm token's `azp`, after
  checking the form `deployment:<uuid>`. A missing or malformed `azp` makes the token
  invalid. Like the scope claim parser, the `azp` parser is added and unit-tested here
  and wired into the bearer path by `deployment-credentials`, which adds the issuer.
- **The edge** adds the header to `local.identity_headers` (stripped on every API
  route) and to `authResponseHeaders`.
- **Why a header and not a claim in the scope list.** A delegate is an identity, not a
  permission. Mixing them would make a scope name carry a resource, which `api-scopes`
  rules out.
- **Why `azp`.** It is the OAuth claim for the party a token was issued to, and
  `deployment-credentials`' token endpoint sets it to `deployment:<id>`.

### D2. The API resolves the delegate once, and fails closed

`get_current_user` parses the header after resolving the account. It loads the named
deployment and requires it to belong to the caller's account and not be `deleting` or
`deleted`; anything else is `403` on every route. The delegate's deployment id is kept
on `request.state`. A request without the header is a person's.

- **Why `403` and not an empty selection.** A token outlives its studio by up to five
  minutes. An empty selection would still let it create deployments, which would then
  belong to no live delegate.

### D3. Storage: a delegation table and a key column

- `deployment_delegation`:
  - `delegate_id` and `deployment_id`, both UUID foreign keys to `deployment`;
  - `created_at`;
  - primary key `(delegate_id, deployment_id)`;
  - `CHECK (delegate_id <> deployment_id)`.

  That both rows belong to one account is checked by the API on every insert. A
  composite foreign key would need a new unique constraint on `deployment` for one rule.
  Both foreign keys are `ON DELETE CASCADE`, like every other reference to
  `deployment.id`, so a removed deployment row (tests remove them) takes its rows along.
- `user_ssh_key.delegate_id`: nullable UUID foreign key to `deployment`,
  `ON DELETE CASCADE`. `NULL` means a
  person added the key; existing keys get `NULL`, which is what they are. Reads show it
  as `delegate`: `deployment:<id>` or `null`.
- **Typed storage, extensible wire form.** The header's `<kind>` prefix lets a later
  delegate kind exist without changing what an old API accepts. In the database, a new
  kind gets its own table and column with real foreign keys.

### D4. One dependency on every route that names a deployment

- A dependency on every route with `{deployment_id}` answers `404` when the caller has a
  delegate and `(delegate, deployment_id)` is not in `deployment_delegation`. For a
  person it does nothing. A convention test requires it on every such route, as the
  scope declaration test does for declarations.
- **Listing:** `list_deployments` takes the delegate and joins the delegation table.
  The same applies to the admin listing for uniformity, though no delegate can hold
  `admin`.
- **Creating:** `create_deployment` takes the delegate and inserts the delegation row
  in its own transaction.
- **The hostname check** applies the same test to its `deployment` parameter.
- **`404`, not `403`,** as everywhere a caller may not know a resource exists.

### D5. The owner's endpoints

| Route | Scope | Effect |
|---|---|---|
| `GET /api/users/{user_id}/deployments/{deployment_id}/delegation` | `deployments:read` | `{"deployments": [<id>, …]}`, the live selected deployments |
| `PUT …/delegation/{target_id}` | `deployments:write` | adds `target_id`; `204` |
| `DELETE …/delegation/{target_id}` | `deployments:write` | removes it; `204` |

- **People only.** The routes carry the D4 dependency like every `{deployment_id}`
  route, so a delegate gets `404` for its own selection. For a deployment it reaches,
  such as a studio it created, the handler refuses a caller with a delegate with `403`.
  Otherwise a delegate could create a studio and hand it the owner's other apps.
- **Target rules:** for `PUT`, both the delegate and `target_id` must be live
  deployments of the same account (`404` otherwise), so no row is added after D6's
  cleanup; `target_id` must not be `deployment_id` itself (`422`). `DELETE` is `204`
  whatever the target's state, as removal is idempotent. Any deployment can have a
  selection; it matters only once the deployment holds a credential.
- **Operator CLI parity:** `caelus delegation list|add|rm`, as for SSH keys.
- **No tenant CLI or UI yet.** The owner of a studio can call the API with `curl` and a
  session or CLI token until the dashboard gains a control (Settings › API access).

### D6. Deletion cleans up when it is requested

`delete_deployment`, in the transaction that sets `deleting`:

- deletes the delegation rows whose delegate is the deployment, emptying its own
  selection;
- deletes SSH keys whose `delegate_id` is the deployment.

Rows that select the deployment stay. A delegate deleting an app follows the teardown
as a person does: `freepod delete` polls until `deleted` and treats `404` as done, so
dropping the row at once would report the deletion finished while the teardown, and
the hostname, are still held. Once the deployment is `deleted`, every route already
answers `404` and the listings skip it; reading a selection skips it too. The rows
left behind are inert, and the cascades (D3) take them with a removed deployment row.

The keys go rather than linger. A key whose delegate is gone opens nothing, and the
owner would only see it as clutter with a studio's scopes. The application does this,
because the API never removes deployment rows; the cascades (D3) cover rows removed
otherwise.

### D7. SSH keys follow their delegate's current selection

- **The API:** adding a key records the caller's delegate. A delegate's listing and
  lookups filter on `delegate_id` equal to its own, so another key is "not found" to
  it, and it cannot delete the owner's laptop key. A delegate's duplicate refusal
  omits the existing key's label.
- **Out of scope:** `account_has_ssh_key` on the SFTP read stays account-wide; only
  the UI reads it.
- **The resolver** gains one column in its query:

  ```sql
  (k.delegate_id IS NULL
   OR EXISTS (SELECT 1
                FROM deployment_delegation AS g
                JOIN deployment AS s ON s.id = g.delegate_id
               WHERE g.delegate_id = k.delegate_id
                 AND g.deployment_id = d.id
                 AND s.status NOT IN ('deleting', 'deleted'))) AS key_in_selection
  ```

  It refuses a registered key that is not in the selection with cause
  `key_out_of_selection`. The status check repeats D6's cleanup, so a missed cleanup
  still fails closed.
- **Its role** gains `SELECT (delegate_id, deployment_id)` on `deployment_delegation`.
  It already reads `deployment` and `user_ssh_key`, the new column included.
- **By reference, not by copy.** The key stores who added it, and the resolver reads
  that delegate's selection on every connection. A new app the studio builds opens to
  its key at once, and a removed one closes at once.

### D8. A delegate creating a delegate gains nothing

A studio's agent can create another studio. The new one's selection starts empty and
grows only with what it creates, and D5 stops the first studio from changing it. A
chain of delegates never reaches more than the owner handed out.

## Risks / Trade-offs

- [The delegation check misses a route, exposing a deployment to a delegate] → The
  convention test fails on a `{deployment_id}` route without the dependency. Listings
  and the hostname check have their own tests.
- [Routes that act on a deployment without naming it in the path] → Today these are the
  listing, creation and the hostname check, all covered. A new one would need its own
  check; the convention test cannot see it.
- [A delegate's token outlives its deletion by up to five minutes] → D2 refuses it on
  every request once the deployment is `deleting`.
- [An owner cannot manage a studio's selection without `curl`] → Acceptable until the
  dashboard control. A new studio needs no grant to work: it reaches what it builds.

## Migration Plan

1. **Terraform:** add `X-Freepod-Delegate` to the stripped and passed headers. Before
   the API reads it, a client-sent header is already gone.
2. **The API** with the migration (table, column), the delegate, the dependency,
   listing, creation, deletion, hostname check, key handling and the endpoints. With no
   delegate in existence, every request is a person's and nothing changes.
3. **ssh-auth:** the bootstrap with the new grant, then the resolver. It must follow
   step 2, because the query reads the new table and column.
4. **app-auth** with the `azp` parser, unwired, at any point.
5. **Rollback:** ssh-auth first, since its query reads the new objects. Then the API:
   `alembic downgrade -1` first, because the old image's init container refuses an
   unknown revision, then the image. Nothing issues delegate tokens before
   `deployment-credentials`, so no state is lost.
