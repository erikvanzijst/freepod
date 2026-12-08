# Proposal

## Why

A deployment can act on its owner's behalf (`deployment-credentials`), and it reaches
only the deployments in its selection (`deployment-selection`). Neither is visible in
the web UI. An owner cannot see what App Studio may do, which apps it can see or
control, or which SSH keys it added. Handing it an existing app takes the API or an
operator. This change gives the owner one place to see and change that.

## What Changes

- **Settings › API access.** A new settings section listing every deployment that acts
  on the owner's behalf. Each row shows what it can do, how many apps it can see or
  control, and how many SSH keys it added.
- **A page per delegate**, at `/settings/api-access/<deployment id>`:
  - what it can do, in plain language, from its grant;
  - a warning when the app is shared, since everyone who can open it acts with its
    access;
  - "Apps it can see or control": its selection as a single list, each app removable;
  - "Add an app": a picker of the owner's other apps, then a step stating what the
    delegate will be able to do to the chosen app, then straight back to the page;
  - the SSH keys it added, each removable.
- **`?add=<name>`** on a delegate's page opens the add dialog with the owner's app of
  that name preselected.
- **Dashboard:** a row whose deployment acts on the owner's behalf offers an
  "API access" action, which opens its page.
- **Dashboard:** the "Access" action and dialog, which manage who can sign in to an
  app, are renamed "Share".
- **Settings › SSH keys:** keys a delegate added are grouped under it, apart from the
  owner's own keys, with a link to its page.
- **API:**
  - a deployment's read model carries its grant, `api_scopes`;
  - `GET /api/users/{user_id}/delegations` returns every delegate of the account
    with its selection, in one request.

## Capabilities

### New Capabilities

- `api-access-ui`: the settings section, the delegate page and its add dialog, and the
  `?add=<name>` link.

### Modified Capabilities

- `deployment-credentials`: a deployment's read model carries its effective grant.
- `deployment-selection`: the owner lists every delegate with its selection in one
  request, and `caelus delegation list` without a delegate does the same.
- `apps-dashboard`: an expanded row offers API access for a deployment that acts on the
  owner's behalf.
- `app-access-dialog`: the Access action and dialog are named Share.
- `account-settings-ui`: the SSH keys panel groups keys a delegate added under that
  delegate.

## Impact

- **API:** `DeploymentRead.api_scopes`; a new read-only route in
  `api/app/api/delegation.py`, people only, like the existing selection routes.
- **UI:**
  - a new settings route and panel, with a delegate page and an add dialog;
  - a new action on `DeploymentRow`;
  - the Access button and `AccessDialog` title renamed;
  - `SshKeysPanel` grouping keys by `delegate`;
  - `types.ts` and `endpoints.ts` gain the new fields and routes.
- **No migration**, no new table, and no change to Terraform or the daemons.
- **Out of scope:** personal API tokens, which will later share the API access section;
  a record of whether an app joined a selection by creation or by the owner; granting
  "all apps"; any product-specific page.
