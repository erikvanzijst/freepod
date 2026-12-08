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
