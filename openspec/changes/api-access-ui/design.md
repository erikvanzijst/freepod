# Design

## Context

- **Grants:** a deployment acts on its owner's behalf when its desired template's system
  values grant scopes. `deployment_credentials.grant()` computes the effective grant from
  the template's `system_values_json`, with the ceiling applied. Neither it nor
  `api_scopes` is on the deployment read model today.
- **Selections:** the API serves one delegate's selection at a time
  (`GET /api/users/{user_id}/deployments/{deployment_id}/delegation`, people only). It
  adds and removes one app per `PUT` and `DELETE`. Reading a selection skips deleted
  deployments and returns an empty list for a delegate being deleted.
- **SSH keys:** a key's read model already carries `delegate` (`deployment:<id>` or
  `null`). The UI's `SshKey` type does not declare it.
- **Sharing:** the read model's `auth.listed_count` already says how many people besides
  the owner are on a deployment's access list. The dashboard's Access action
  (`DeploymentRow`) opens `AccessDialog`.
- **Settings:** `pages/Settings.tsx` composes panels behind `SectionSidebar`, one nested
  route each. The sidebar uses `NavLink`, so a nested path keeps its section
  highlighted.
- **Names:** display names are unique per account, case-insensitively
  (`uq_deployment_display_name`), so `?add=<name>` names at most one app.
- **Mockups:** the agreed screens are on the canvas "API access — UI mockups".

## Goals / Non-Goals

**Goals:**

- The owner sees every delegate, what it can do, the apps it can see or control and the
  keys it added, and adds or removes apps, without the API or an operator.
- The UI never decides what a grant is. It shows what the API computed.

**Non-Goals:**

- Personal API tokens. The section's wording leaves room for them; no placeholder ships.
- Recording or showing whether an app joined a selection by creation or by the owner.
- Changing a delegate's grant from the UI. The grant belongs to the product's template.
- Any page specific to App Studio.

## Decisions

### D1. `api_scopes` on the read model, computed from the desired template

- **Where:** `DeploymentRead`'s model validator sets
  `api_scopes = deployment_credentials.grant(desired_template.system_values_json)`, so
  every path that builds a read carries it: the single read, both listings, create,
  update and power changes among them. Every read already serializes
  `desired_template`, so this adds no query.
- **Why the desired template:** the token endpoint reads the grant from it, so the UI
  shows what a token issued now would carry.
- **Alternative: the UI reads `desired_template.system_values_json.api.scopes`.**
  Rejected. The UI would have to repeat the ceiling and know the layout of system
  values, and the two could drift.

### D2. `GET /api/users/{user_id}/delegations`

- **Response:** `{"delegates": [{"deployment_id": "<uuid>", "deployments": ["<uuid>", …]}]}`.
  - Delegates are the account's deployments with a non-empty grant (D1), not `deleted`
    or `deleting` and with no `deleted_at`, oldest first.
  - Each selection is what `list_selection` returns for that delegate.
  - It takes one query for the account's deployments with their desired templates, and
    one for the delegation rows of those delegates joined to their targets' status.
- **Rules:** the same as the selection read:
  - `deployments:read`;
  - `require_self`, so an administrator may read any account's;
  - a caller acting through a delegate gets `403 delegate_refused`.
- **Placement:** in `app/api/delegation.py`, on a second router without
  `require_in_selection`, because the path names no deployment.
  `tests/test_route_scopes.py` pins its declaration.
- **Why one endpoint:** the API access section needs every delegate's count, and the
  SSH keys panel needs every delegate's count too. Without it, each would need one
  request per delegate.
- **Alternative: add `selection` to each deployment in the listing.** Rejected. It puts
  delegation data on every read of every deployment, including reads by delegates, who
  must not read selections.

### D3. UI data comes from three queries the app already has, plus one

- **Who is a delegate:** `delegations` alone decides. It applies the API's liveness
  test, which `deleted_at` is part of. The read model has no `deleted_at`, so a
  delegate whose deletion failed looks like any app in `error` there. This holds for
  the section's list, the page's found or not-found state, and the SSH key group
  names.
- **Details:** the owner's deployment listing (`listDeployments`) supplies names,
  addresses, products, dates, `api_scopes` and `auth` for those ids. `ssh-keys`
  supplies key counts.
- **Order:** the section lists delegates oldest first, sorting on `created_at`, since
  the listing has no defined order.
- **Add dialog:** the listing, minus the delegate, minus its selection, minus
  deployments being deleted. A target whose deletion failed can still be offered; its
  `PUT` answers `404`, which the dialog shows inline.
- **Writes:** the existing `PUT` and `DELETE` on `.../delegation/{target_id}`, then
  invalidate `delegations`. Removing a key reuses the SSH keys panel's mutation and
  confirmation.

### D4. Plain-language grant from a fixed table

A module in `components/apiaccess/` maps the ceiling's four scopes to two areas:

| Area | write | read | neither |
|---|---|---|---|
| Apps | "Create apps. Change, stop and delete the apps listed below, and read their settings, secrets and logs." Read and write | "See the apps listed below: their settings, releases, builds and build logs, and their source." Read only | No access |
| GitHub | "List and create repositories in your connected GitHub, and push code to them." Read and write | "List repositories in your connected GitHub." Read only | No access |

- **Your account** is always "No access". The ceiling makes that a fact, not a
  default.
- **The consequence step** opens "<delegate> will be able to:", with no mention of an
  agent, since the dialog is the same for every product. It uses the same table for
  the chosen app:
  - with `deployments:write`, the delegate can change its code and settings, stop it
    and delete it, read its settings, secrets, database password and logs, and open a
    shell and its files with SSH keys it adds;
  - with `deployments:read` only, it can see its settings, releases, builds and build
    logs, and its source.
- **The row summary** on the section is derived the same way. Apps read "Manages apps"
  for write and "Sees apps" for read; GitHub reads "Uses your GitHub" for write and
  "Reads your GitHub" for read. Areas are joined with "·", and an area without access
  is left out.
- **An unknown scope name** appears only in the verbatim scope line.

### D5. Remove acts at once; Undo adds back

Remove calls `DELETE` immediately and dims the row with Undo, which calls `PUT`.

**Alternative: an undo window before the request.** Rejected. During the window the
owner would believe the access was gone while the delegate still had it.

### D6. Routes

- `/settings/api-access` is the section, and `/settings/api-access/:deploymentId` is a
  delegate's page. Both are nested under `Settings`, beside the other panels.
- **Heading:** the settings page keeps its heading above every panel, the delegate page
  included. The page starts with a breadcrumb back to API access, inside the panel.
- `?add=<name>` is read once on mount. The page opens the dialog, then removes the
  parameter with `replace`, so a reload or a back navigation does not reopen it.

### D7. The shared warning follows the access list only

The warning and the consequence step's shared line appear when `auth.access` is
`listed` and `listed_count > 0`: "<delegate> is shared with N others, and everyone who
can open it acts with this access.", with the link to the Share dialog.

Products that grant scopes are curated by Freepod, and none will be open beyond its
access list. App Studio pins `listed`. The UI therefore has no wording for `anyone` or
for auth disabled.

### D8. Share is a relabel

- **Changes:** the dashboard button's label and the dialog's title become "Share". The
  delegate page's warning opens the same dialog.
- **Stays:** component, hook and file names (`AccessDialog`, `useAccessList`), because
  "access list" remains the API's and the spec's term for the data.

### D9. SSH keys grouped by `delegate`

- **Type:** `SshKey` gains `delegate: string | null`.
- **Grouping:** the panel puts keys with `delegate === null` under "Your keys", and the
  rest in groups keyed by the delegate's id, named from the deployment listing. The
  group header's app count comes from `delegations`.
- **The existing "Scopes:" line** stays on delegate keys. It is the scopes the key was
  added with, which may differ from the delegate's current grant.
- **A key whose delegate `delegations` does not return:** this can only happen
  briefly, because deleting a delegate deletes its keys. Such a key groups under its
  raw `deployment:<id>`.

## Risks / Trade-offs

- [`api_scopes` reflects the template even where an environment has no credential
  keyring, so the UI can show a delegate that holds no credential] → Both environments
  have keys. On an environment without them, the page is accurate about what the
  template would grant.
- [Granting an app to a shared studio extends it to everyone the studio is shared
  with] → The page's warning and the consequence step both say so before anything is
  granted.
- [A selection can hold another delegate, such as a studio the first studio created.
  Would `deployments:write` over it let the first studio act with the second's
  access?] → No. The second studio's credential is mounted only in its `opencode`
  container. Its SSH sidecar sees only the workspace's `apps` subdirectory, and the pod
  does not share a process namespace. Changing the second studio's values cannot reveal
  the credential.
- [A deployment being deleted keeps its place in selections until it is gone
  (`deployment-selection`)] → The delegate page shows its status, as the dashboard
  does.

## Migration Plan

- **Rollout:** ship the API first: `api_scopes` and the new route are additive. Then
  ship the UI.
- **Rollback:** revert the UI. The API additions are harmless without it.
