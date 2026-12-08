# Tasks

## 1. API

- [x] 1.1 Add `api_scopes: list[str]` to `DeploymentRead`, set in its model validator from `deployment_credentials.grant(desired_template.system_values_json)`, so every path that builds a read carries it (design D1). Verify with API tests: a studio's read and listing entry carry `["deployments:write", "git:write"]`, a Nextcloud carries `[]`, and a template version without `api.scopes` gives `[]`.
- [x] 1.2 Add `GET /api/users/{user_id}/delegations`, as design D2 describes:
  - on its own router in `app/api/delegation.py`;
  - with `requires(DEPLOYMENTS_READ)` and `require_self`;
  - `delegate_refused` for a caller acting through a delegate;
  - a service function returning the delegates, oldest first, each with its selection.

  Verify with API tests for:
  - two studios with different selections;
  - a deployment without a grant that holds delegation rows is left out;
  - a studio being deleted is left out, and so is one whose deletion failed (`deleted_at` set, status `error`);
  - a deleted app is skipped within a selection;
  - `403` for a delegate caller;
  - an administrator reading another account's delegations.
- [x] 1.3 Make `caelus delegation list`'s delegate argument optional: without it, print every delegate of the acting user with its selection as YAML, from the same service function as 1.2 (spec `deployment-selection`, AGENTS.md's CLI and REST lockstep). Verify with a parity test in `tests/test_delegation_cli.py` against the route's response, and that `list <delegate>` is unchanged.
- [x] 1.4 Pin the new route's declaration in `tests/test_route_scopes.py`, and run the full `api/` suite (`-n 8` at most). Verify it passes.

## 2. UI data

- [x] 2.1 In `ui/src/api/types.ts`, add `api_scopes: string[]` to `Deployment`, `delegate: string | null` to `SshKey`, and the delegations response type. In `endpoints.ts`, add `listDelegations`, `addToSelection` and `removeFromSelection`. Verify with `npm run build` in `ui`.
- [x] 2.2 Add the scope-to-words table and its helpers under `components/apiaccess/` (design D4). They cover the per-area labels, the row summary, and the consequence bullets for a chosen app. Verify with unit tests for `deployments:write git:write`, `deployments:read` alone, and an unknown scope, which appears only verbatim.

## 3. Settings › API access

- [x] 3.1 Add the `/settings/api-access` route and sidebar item, and the section component (spec `api-access-ui`). It lists the delegates `delegations` returns, oldest first, each with its name, product, date added, summary, app count and key count (no key pill when it has none), linking to its page (design D3, D4). Below the list it shows the explanation, which is also the empty state. Verify with component tests for:
  - a studio listed and a Nextcloud not;
  - "No apps yet";
  - a studio being deleted, and one whose deletion failed, left out;
  - the read-scope summary;
  - the empty state.
- [x] 3.2 Add the delegate page at `/settings/api-access/:deploymentId` as a component of its own, below the settings heading (design D6). In order, it shows:
  - a breadcrumb back to API access;
  - the header with "Open app";
  - the shared warning when the access list holds others (design D7), whose link opens the Share dialog;
  - "What it can do";
  - "Apps it can see or control";
  - "SSH keys it added", whose removal reuses the SSH keys panel's confirmation, with one short line when there are none;
  - the disconnect note;
  - the not-found state.

  Verify with component tests for:
  - each section's content for a studio shared with two people;
  - no warning when it isn't shared;
  - the not-found state for a Nextcloud's id, an unknown id, and a delegate whose deletion failed.
- [x] 3.3 Remove and Undo on "Apps it can see or control" (design D5). Remove sends `DELETE` at once and dims the row with Undo, which sends `PUT`. Verify with component tests that Remove sends `DELETE`, Undo sends `PUT`, and the footer note is shown.
- [x] 3.4 The add dialog, as its own component:
  - titled "Grant <delegate> access to an app";
  - the picker excludes the delegate itself, its selection and deployments being deleted, and searches by name or address;
  - Continue is enabled only once an app is chosen;
  - the consequence step opens "<delegate> will be able to:", lists design D4's bullets for the grant, and has the shared line when the access list holds others (design D7);
  - confirming sends `PUT`, closes the dialog and refreshes the page; a `404` keeps the dialog open with an inline error;
  - Back returns to the picker.

  Verify with component tests for:
  - the exclusions;
  - the no-match message;
  - the consequence text for `deployments:write` with two people shared, and for `deployments:read` alone;
  - confirm, a `404` on confirm, and Back.
- [x] 3.5 `?add=<name>` (design D6). It opens the dialog, preselects the offered app whose name matches case-insensitively (otherwise it searches for the name with nothing selected), and removes the parameter with `replace`. Verify with component tests for a known name, an unknown name, a name already in the selection (searched, not selected), and that nothing is sent before confirming.

## 4. Dashboard and SSH keys

- [x] 4.1 In `DeploymentRow`, add the "API access" action when `api_scopes` is non-empty, linking to the delegate's page. Rename the Access button and the `AccessDialog` title to "Share", keeping component names (design D8). Verify with component tests that a studio row offers API access and a Nextcloud row doesn't, and that the existing access-dialog tests read "Share".
- [x] 4.2 In `SshKeysPanel`, split keys into "Your keys" and one group per delegate (design D9). Each group is headed by the delegate's name, from the listing for the ids `delegations` returns, its app count and a link to its page, and its keys stay removable. Verify with component tests for owner keys only (no group), and for an owner key plus a studio key, grouped and linked.

## 5. Docs and checks

- [x] 5.1 Update the user docs:
  - replace **Access** with **Share** in `ui/docs/apps/products/{immich,nextcloud,photoprism,bookstack,matrix}.mdx`, leaving blog posts as published;
  - in `ui/docs/apps/products/appstudio.mdx`, say where the owner sees what the studio can do and adds or removes apps (Settings › API access, or API access on its row);
  - add a short API access section to `ui/docs/apps/your-account.md`.

  Verify `npm run build` passes in `ui/docs`.
- [x] 5.2 Run `npm run lint`, `npm test` and `npm run build` in `ui`. Verify all pass.
- [x] 5.3 On dev, as a user with a studio, check against the mockups:
  - the section and the studio's page show its grant, apps and key;
  - adding an app through the dialog makes the studio's `freepod status` list it;
  - removing it makes the studio's next request for it answer `404`;
  - `?add=<name>` preselects;
  - the dashboard row offers Share and API access;
  - the SSH keys panel groups the studio's key.

## Workflow follow-up

- Review, then archive the change and sync its delta specs.
- Production: roll out the API, then the UI.
- Suggest a Freepod News post about seeing and changing what App Studio can reach.
