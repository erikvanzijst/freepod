# Tasks

## 1. API

- [ ] 1.1 Add `api_scopes: list[str]` to `DeploymentRead`, set from `deployment_credentials.grant(desired_template.system_values_json)` wherever a read is built: the single read, the owner's listing and the admin listing (design D1). Verify with API tests: a studio's read and listing entry carry `["deployments:write", "git:write"]`, a Nextcloud carries `[]`, and a template version without `api.scopes` gives `[]`.
- [ ] 1.2 Add `GET /api/users/{user_id}/delegations`, as design D2 describes:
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
- [ ] 1.3 Pin the new route's declaration in `tests/test_route_scopes.py`, and run the full `api/` suite (`-n 8` at most). Verify it passes.

## 2. UI data

- [ ] 2.1 In `ui/src/api/types.ts`, add `api_scopes: string[]` to `Deployment`, `delegate: string | null` to `SshKey`, and the delegations response type. In `endpoints.ts`, add `listDelegations`, `addToSelection` and `removeFromSelection`. Verify with `npm run build` in `ui`.
- [ ] 2.2 Add the scope-to-words table and its helpers under `components/apiaccess/` (design D4). They cover the per-area labels, the row summary, and the consequence bullets for a chosen app. Verify with unit tests for `deployments:write git:write`, `deployments:read` alone, and an unknown scope, which appears only verbatim.

## 3. Settings › API access

- [ ] 3.1 Add the `/settings/api-access` route and sidebar item, and the section component (spec `api-access-ui`). It lists live deployments with a non-empty `api_scopes`, each with its name, product, date added, summary, app count and key count, linking to its page. Below the list it shows the explanation, which is also the empty state. Verify with component tests for:
  - a studio listed and a Nextcloud not;
  - "No apps yet";
  - a studio being deleted left out;
  - the empty state.
- [ ] 3.2 Add the delegate page at `/settings/api-access/:deploymentId` as a component of its own. In order, it shows:
  - the header with "Open app";
  - the shared warning when `auth.listed_count > 0`, whose link opens the Share dialog;
  - "What it can do";
  - "Apps it can see or control";
  - "SSH keys it added", whose removal reuses the SSH keys panel's confirmation;
  - the disconnect note;
  - the not-found state.

  Verify with component tests for:
  - each section's content for a studio shared with two people;
  - no warning when it isn't shared;
  - the not-found state for a Nextcloud's id and for an unknown id.
- [ ] 3.3 Remove and Undo on "Apps it can see or control" (design D5). Remove sends `DELETE` at once and dims the row with Undo, which sends `PUT`. Verify with component tests that Remove sends `DELETE`, Undo sends `PUT`, and the footer note is shown.
- [ ] 3.4 The add dialog, as its own component:
  - titled "Grant <delegate> access to an app";
  - the picker excludes the delegate itself, its selection and deployments being deleted, and searches by name or address;
  - Continue is enabled only once an app is chosen;
  - the consequence step has the shared line when it applies;
  - confirming sends `PUT`, closes the dialog and refreshes the page;
  - Back returns to the picker.

  Verify with component tests for:
  - the exclusions;
  - the no-match message;
  - the consequence text for `deployments:write` with two people shared;
  - confirm and Back.
- [ ] 3.5 `?add=<name>` (design D6). It opens the dialog, preselects the offered app whose name matches case-insensitively (otherwise it searches for the name with nothing selected), and removes the parameter with `replace`. Verify with component tests for a known name, an unknown name, a name already in the selection (searched, not selected), and that nothing is sent before confirming.

## 4. Dashboard and SSH keys

- [ ] 4.1 In `DeploymentRow`, add the "API access" action when `api_scopes` is non-empty, linking to the delegate's page. Rename the Access button and the `AccessDialog` title to "Share", keeping component names (design D7). Verify with component tests that a studio row offers API access and a Nextcloud row doesn't, and that the existing access-dialog tests read "Share".
- [ ] 4.2 In `SshKeysPanel`, split keys into "Your keys" and one group per delegate (design D8). Each group is headed by the delegate's name, its app count and a link to its page, and its keys stay removable. Verify with component tests for owner keys only (no group), and for an owner key plus a studio key, grouped and linked.

## 5. Docs and checks

- [ ] 5.1 Update the user docs:
  - replace **Access** with **Share** in `ui/docs/apps/products/{immich,nextcloud,photoprism,bookstack,matrix}.mdx`, leaving blog posts as published;
  - in `ui/docs/apps/products/appstudio.mdx`, say where the owner sees what the studio can do and adds or removes apps (Settings › API access, or API access on its row);
  - add a short API access section to `ui/docs/apps/your-account.md`.

  Verify `npm run build` passes in `ui/docs`.
- [ ] 5.2 Run `npm run lint`, `npm test` and `npm run build` in `ui`. Verify all pass.
- [ ] 5.3 On dev, as a user with a studio, check against the mockups:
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
