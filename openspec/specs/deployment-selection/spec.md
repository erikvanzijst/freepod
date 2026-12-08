# deployment-selection Specification

## Purpose
Which of an account's deployments a caller reaches. A person reaches all of them. A
delegate, software the owner set up to act for them, reaches only the deployments in
its selection. Scopes (`api-scopes`) say what a caller may do; the selection says
which deployments that applies to.

## Requirements

### Requirement: A caller acts either as a person or through a delegate

The API SHALL take a caller's delegate from `X-Freepod-Delegate`. A request without the
header SHALL be a person's, and SHALL reach every deployment its account may use, as
before this change. The value SHALL have the form `<kind>:<id>`; the only kind SHALL be
`deployment`, naming the deployment whose credential the caller holds.

#### Scenario: A person

- **WHEN** a request carries no `X-Freepod-Delegate`
- **THEN** every deployment of the caller's account is reachable, subject to scopes

#### Scenario: A deployment's credential

- **WHEN** a request carries `X-Freepod-Delegate: deployment:7c1e…`
- **THEN** the caller acts through the deployment `7c1e…` and reaches only its
  selection

### Requirement: A delegate that is not a live deployment of the account is refused

The API SHALL refuse with `403` every authenticated request whose delegate is empty,
malformed, of an unknown kind, not a deployment of the caller's account, or a
deployment being deleted or deleted.

#### Scenario: The studio was deleted

- **WHEN** a studio is deleted while a token it obtained is still valid, and the token
  is used
- **THEN** every request with it receives `403`

#### Scenario: An unknown kind

- **WHEN** a request carries `X-Freepod-Delegate: token:42`
- **THEN** it receives `403`

### Requirement: A delegate reaches only the deployments in its selection

A delegate's selection SHALL be a set of deployments of the same account. For a caller
acting through a delegate, a deployment outside the selection SHALL be treated as
nonexistent: every route that names it SHALL answer `404`, as for a deployment that
does not exist, and every listing SHALL omit it. A selection SHALL never mean every
deployment.

#### Scenario: Another of the owner's apps

- **WHEN** the owner runs a Nextcloud, and a caller acting through their studio reads,
  stops or deletes it
- **THEN** each request receives `404`

#### Scenario: The listing

- **WHEN** a caller acting through a studio whose selection holds `blog` lists the
  owner's deployments
- **THEN** the listing holds `blog` only

#### Scenario: Scopes still apply

- **WHEN** a caller acting through a delegate with only `deployments:read` stops a
  deployment in its selection
- **THEN** it receives `403` naming `deployments:write`

### Requirement: A delegate's own deployment is never in its selection

A delegate SHALL NOT reach the deployment it acts for, and no request SHALL add that
deployment to its own selection.

#### Scenario: A studio reads itself

- **WHEN** a caller acting through a studio reads the studio's own deployment, its
  variables or its access list
- **THEN** each request receives `404`

#### Scenario: The owner selects the studio for itself

- **WHEN** the owner adds a studio to its own selection
- **THEN** the request is refused with `422`

### Requirement: What a delegate creates joins its selection

When a caller acting through a delegate creates a deployment, the deployment SHALL join
the delegate's selection in the same transaction that creates it.

#### Scenario: The agent deploys an app

- **WHEN** a caller acting through a studio creates the deployment `blog`
- **THEN** `blog` is in the studio's selection, and the caller can read, build, stop and
  delete it

#### Scenario: A new studio

- **WHEN** a studio has just been created
- **THEN** its selection is empty

### Requirement: The owner changes a delegate's selection

The API SHALL let a person, and only a person, read a delegate's selection, add one of
the account's other deployments to it, and remove one from it, under
`/api/users/{user_id}/deployments/{deployment_id}/delegation`, where `{deployment_id}`
names the delegate. Reading SHALL need `deployments:read` and changing
`deployments:write`. A change SHALL take effect on the delegate's next request and its
keys' next connection.

#### Scenario: The owner hands an app to their studio

- **WHEN** the owner adds their existing deployment `shop` to their studio's selection
- **THEN** a caller acting through the studio can read and change `shop`

#### Scenario: The owner takes it back

- **WHEN** the owner removes `shop` from the studio's selection
- **THEN** the studio's next request naming `shop` receives `404`

#### Scenario: Reading the selection

- **WHEN** the owner reads a studio's selection
- **THEN** the response lists the selected deployments by id

### Requirement: Changing a selection is idempotent

Adding a deployment already in a selection, or removing one not in it, SHALL succeed
without change. Removing a deployment that is being deleted, deleted or unknown SHALL
succeed the same way.

#### Scenario: Adding twice

- **WHEN** the owner adds `shop` to their studio's selection twice
- **THEN** both requests succeed, and the selection holds `shop` once

### Requirement: Only a live deployment gains a selection or joins one

Adding to a selection SHALL answer `404` when the delegate or the deployment to add is
not a live deployment of the account: unknown, being deleted, or deleted. Reading the
selection of a delegate being deleted SHALL return an empty selection.

#### Scenario: A studio being deleted

- **WHEN** the owner adds an app to a studio that is being deleted
- **THEN** it receives `404`, and the studio's selection stays empty

### Requirement: The operator CLI manages selections

The operator CLI SHALL read a delegate's selection, add a deployment to it and remove one
from it, under the same rules as the API, as `caelus delegation list`,
`caelus delegation add` and `caelus delegation rm`. `caelus delegation list` without a
delegate SHALL list every delegate of the acting user with its selection, as
`GET /api/users/{user_id}/delegations` does.

#### Scenario: An operator hands an app to a studio

- **WHEN** an operator runs `caelus delegation add <studio id> <app id>` for one account's
  deployments
- **THEN** the app is in the studio's selection, as if the owner had added it

#### Scenario: An operator lists an account's delegates

- **WHEN** an operator runs `caelus --as-user <owner> delegation list` with no delegate
- **THEN** it prints each of the owner's delegates with its selection, the same as the
  owner's `GET /api/users/{user_id}/delegations`

### Requirement: A delegate cannot read or change any selection

A caller acting through a delegate SHALL NOT read, add to or remove from any selection;
its own listing already says what it reaches. A request for the selection of a
deployment it reaches SHALL receive `403`; one
naming any other deployment, its own included, SHALL receive `404` like every route
naming a deployment outside its selection.

#### Scenario: A studio the agent created

- **WHEN** a caller acting through studio A, which created studio B, adds the owner's
  Nextcloud to B's selection
- **THEN** it receives `403`, and B's selection is unchanged

#### Scenario: A studio widens its own selection

- **WHEN** a caller acting through a studio adds the owner's Nextcloud to the studio's
  own selection
- **THEN** it receives `404`, and the selection is unchanged

### Requirement: A deleted delegate's selection is emptied at once

When deleting a deployment is requested, its own selection SHALL be emptied in the same
transaction.

#### Scenario: A studio is deleted

- **WHEN** the owner deletes a studio whose selection holds `blog`
- **THEN** the studio's selection is empty, and `blog` is unaffected

### Requirement: A delegate follows the deletion of a selected deployment

A deployment being deleted SHALL stay in the selections that hold it, so a delegate sees
it as `deleting` until its teardown completes, exactly as a person does. Once it is
deleted, it SHALL be absent from every selection a caller reads.

#### Scenario: The agent deletes an app it built

- **WHEN** a caller acting through a studio deletes `blog` and then reads it until the
  teardown completes
- **THEN** it reads `blog` as `deleting`, and then receives `404` once `blog` is deleted

#### Scenario: The owner reads the selection after a deletion

- **WHEN** `blog` in a studio's selection has been deleted, and the owner reads the
  studio's selection
- **THEN** the selection does not list `blog`

### Requirement: The owner lists every delegate with its selection

`GET /api/users/{user_id}/delegations` SHALL return, in one response, each of the
account's deployments that acts on the owner's behalf and is not being deleted, oldest
first, each with its selection as the selection read gives it. It SHALL need
`deployments:read` and be open to a person only, as reading one selection is; a caller
acting through a delegate SHALL receive `403`.

#### Scenario: Two studios

- **WHEN** the owner of two studios, one holding `blog` and `shop` and the other
  nothing, lists their delegations
- **THEN** the response holds both studios, the first with `blog` and `shop` by id and
  the second with none

#### Scenario: Deployments that do not act on the owner's behalf

- **WHEN** the owner's Nextcloud has no grant
- **THEN** it is not in the response, whatever selection rows name it as a delegate

#### Scenario: A delegate asks

- **WHEN** a caller acting through a studio lists the account's delegations
- **THEN** it receives `403`

#### Scenario: An administrator

- **WHEN** an administrator lists another account's delegations
- **THEN** the response is the same as the owner's
