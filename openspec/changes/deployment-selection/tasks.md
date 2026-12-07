# Tasks

## 1. The edge states the delegate

- [x] 1.1 Add `X-Freepod-Delegate` to `local.identity_headers` and to `authResponseHeaders` in `tf/app/caelus/ingress.tf`, and update the header notes in `tf/app/README.md` (design D1). Add it to the hand-built middleware configuration in `daemons/app-auth/traefik_test.go` and the header list in `platform_verify_test.go`, with a spoofed-delegate case beside the forged-scope one. Verify with `terraform validate`, a dev plan that changes only those two Middlewares, and `go test ./...` in `daemons/app-auth`.
- [x] 1.2 In `daemons/app-auth`, add the `azp` parser for tokens of other issuers: `deployment:<uuid>`, lowercase canonical UUID, refusing a missing, non-string or other value as `invalid_token`. Leave it unwired; `deployment-credentials` calls it next to the scope claim parser (spec `platform-authentication`). Update `daemons/app-auth/README.md`: the paragraph on identified requests and item 5 of the contract list (the platform's middlewares). Verify with Go tests that it accepts a canonical value and refuses `deployment:*`, an uppercase UUID, `token:42`, an empty string and a number.

## 2. Storage

- [x] 2.1 Add the Alembic migration: `deployment_delegation` (`delegate_id`, `deployment_id`, `created_at`, primary key on the pair, `CHECK (delegate_id <> deployment_id)`, both foreign keys to `deployment`) and nullable `user_ssh_key.delegate_id` with a foreign key to `deployment`, all three foreign keys `ON DELETE CASCADE` (design D3). Add the models, and `delegate` (`deployment:<id>` or `null`) to `SshKeyRead`. Verify with a `tests/test_migration_*.py` test for upgrade and downgrade, that existing keys read `delegate` `null`, and that the check refuses a self-delegation.

## 3. The caller's delegate in the API

- [x] 3.1 In `get_current_user`, parse `X-Freepod-Delegate`, load the named deployment, and refuse with `403` when the value is empty, malformed, of another kind, not of the caller's account, or `deleting` / `deleted`; keep the delegate's id on `request.state` (design D2, spec `deployment-selection`). Verify with deps tests for each refusal, for a live delegate, and that a request without the header is unaffected.
- [x] 3.2 Add the delegation dependency to every route with `{deployment_id}`, answering `404` outside the selection, and a convention test that fails on such a route without it (design D4). Verify with tests across read, update, delete, builds, vars, logs, access, source, stop and release routes: a delegate reaches a selected deployment, gets `404` for an unselected one and for its own deployment, and a person is unaffected.
- [x] 3.3 Filter `list_deployments` (user and admin listings) by the selection, and have `create_deployment` add the new deployment to the creating delegate's selection in the same transaction (design D4). Verify with tests: a delegate's listing holds only its selection; a deployment a delegate creates is then readable and deletable by it; a person's listing and creation are unchanged.
- [x] 3.4 Apply the selection to the hostname check's `deployment` parameter (spec `hostname-check-endpoint`). Verify a delegate gets `404` for an unselected deployment and an answer for a selected one.
- [x] 3.5 In `delete_deployment`, in the transaction that sets `deleting`, delete the delegation rows whose delegate it is and SSH keys whose `delegate_id` it is (design D6). Verify with tests that deleting a studio empties its selection, removes its keys and keeps the owner's.
- [x] 3.6 Keep a deployment being deleted in the selections that hold it: `forget` drops only the delegate side, and reading a selection (API and `caelus delegation list`) skips `deleted` deployments (spec `deployment-selection`, design D6). Verify with tests that a delegate deleting a selected app reads it as `deleting` and then gets `404` once it is marked `deleted`, that the selection still holds it while `deleting`, and that a `deleted` one is not listed.

## 4. SSH keys

- [x] 4.1 Record the caller's delegate when a key is added. For a caller with a delegate, list, read and delete only keys with that `delegate_id`; any other key is not found, and a duplicate refusal omits the existing key's label (spec `ssh-key-api`, `ssh-key-data-model`, design D7). Verify with API tests: a studio's add records its delegate and a person's records none; a studio's listing omits the owner's key; deleting the owner's key through a studio is not found and keeps it; a duplicate through a studio keeps its delegate and names no label.
- [x] 4.2 In `tf/app/caelus/ssh-resolver-bootstrap.sql`, grant `SELECT (delegate_id, deployment_id)` on `deployment_delegation`. Extend `resolveQuery` with `key_in_selection` and refuse with the new cause `key_out_of_selection` (spec `ssh-auth-resolver`, design D7). Update `daemons/ssh-auth/README.md`. Verify:
  - with `role_test.go`, that the grant allows exactly those columns;
  - with resolver tests, that a delegate's key is admitted to a selected deployment, refused on an unselected one and after removal from the selection, refused once the delegate is `deleting`, and that a key without a delegate behaves as before.

## 5. The owner's endpoints

- [x] 5.1 Add `GET`, `PUT` and `DELETE` under `/api/users/{user_id}/deployments/{deployment_id}/delegation[/{target_id}]` with the D5 scopes, refusing a caller with a delegate with `403`, a `PUT` whose delegate or target is not live or not the account's with `404`, and the deployment itself with `422`; `PUT` and `DELETE` are idempotent, and `DELETE` is `204` whatever the target's state (spec `deployment-selection`, design D5). Verify with API tests for each outcome, including a studio that created a second studio and cannot widen its selection, a `PUT` on a `deleting` studio, and that a grant is effective on the delegate's next request.
- [x] 5.2 Add `caelus delegation list|add|rm` with the same rules, through the same service (spec `deployment-selection`). Verify with CLI tests for each command and a refused self-delegation.

## 6. Verification

- [x] 6.1 Run the full `api/` suite (`-n 8` at most), and `go test ./...` in `daemons/app-auth` and `daemons/ssh-auth`, and verify all pass.
- [x] 6.2 On dev, after Terraform, the API and ssh-auth:
  - verify the UI, `freepod status`, `freepod deploy` and `freepod shell` work as before;
  - with requests sent to the API pod directly (port-forward), carrying `X-Freepod-Scope: deployments:write` and `X-Freepod-Delegate: deployment:<a studio's id>`, verify that the owner's other apps answer `404`, a deployment created this way is then listed, and the studio itself answers `404`;
  - verify that a client-sent `X-Freepod-Delegate` through the edge does not reach the API (a session request still lists every deployment).

## Workflow follow-up

- Review, then archive the change and sync its delta specs.
- Production rollout in the design's order.
- `deployment-credentials` wires the `azp` parser and ships after this change.
- Later: a dashboard control for a delegate's selection.
