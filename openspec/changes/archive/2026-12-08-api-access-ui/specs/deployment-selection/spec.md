# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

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
