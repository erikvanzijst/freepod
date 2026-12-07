# Spec Delta

## ADDED Requirements

### Requirement: A key keeps the scopes of the credential that added it

A key SHALL store, unchanged, the scopes of the caller that added it: `*` for an
unrestricted caller, otherwise the caller's scope list, including names that do not
concern SSH and names the platform does not know. The scopes SHALL be set only when the
key is added and SHALL NOT change afterwards; widening them means deleting the key and
adding it again with a broader caller. A key SHALL NOT be stored without scopes.

#### Scenario: A key added by a studio's agent

- **WHEN** a caller with `deployments:custom:write git:write` adds a key
- **THEN** the stored key's scopes are `deployments:custom:write git:write`

#### Scenario: A key added by the owner

- **WHEN** the owner adds a key with a session or with a CLI signed in through the browser
- **THEN** the stored key's scopes are `*`

#### Scenario: Existing keys

- **WHEN** keys registered before keys stored scopes are read
- **THEN** their scopes are `*`

### Requirement: A key's scopes decide which deployments it opens

A key SHALL open a deployment of its account when its scopes are `*` or include
`deployments:write`, or when they include `deployments:custom:write` and the deployment's
product is `custom`. Read scopes SHALL NOT open anything over SSH, because a shell can
change what it reaches. Other scopes, and names the platform does not know, SHALL be
ignored.

#### Scenario: A studio's key

- **WHEN** a key with scopes `deployments:custom:write git:write` is offered for the
  owner's `custom` app and for the owner's Nextcloud
- **THEN** it opens the `custom` app and not the Nextcloud

#### Scenario: A read scope

- **WHEN** a key with scopes `deployments:read deployments:custom:write` is offered for
  the owner's Nextcloud
- **THEN** it does not open it
