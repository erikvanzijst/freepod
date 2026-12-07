# Spec Delta

## ADDED Requirements

### Requirement: A key keeps the scopes of the credential that added it

A key SHALL store, unchanged, the scopes of the caller that added it, so that what a
key may do can be derived from the grant it was added under: `*` for an
unrestricted caller, otherwise the caller's scope list, including names that do not
concern SSH and names the platform does not know. The scopes SHALL be set only when the
key is added and SHALL NOT change afterwards; widening them means deleting the key and
adding it again with a broader caller. A key SHALL NOT be stored without scopes.

#### Scenario: A key added by a scoped caller

- **WHEN** a caller with `deployments:write git:write` adds a key
- **THEN** the stored key's scopes are `deployments:write git:write`

#### Scenario: A key added by the owner

- **WHEN** the owner adds a key with a session or with a CLI signed in through the browser
- **THEN** the stored key's scopes are `*`

#### Scenario: Existing keys

- **WHEN** keys registered before keys stored scopes are read
- **THEN** their scopes are `*`
