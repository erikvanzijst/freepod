# Spec Delta

## ADDED Requirements

### Requirement: A delegate sees and deletes only the keys it added

For a caller acting through a delegate, the account's key collection SHALL hold only the
keys added through that delegate. Reading or deleting any other key SHALL be answered as
for a key that does not exist. Reads SHALL show each key's delegate, or none.

#### Scenario: The studio lists keys

- **WHEN** the owner has a laptop key, and a caller acting through their studio lists
  the account's keys
- **THEN** the listing holds only the keys the studio added

#### Scenario: The studio deletes the owner's key

- **WHEN** a caller acting through a studio deletes the owner's laptop key
- **THEN** it is answered as for a key that does not exist, and the key remains

#### Scenario: The owner sees whose key it is

- **WHEN** the owner lists their keys
- **THEN** each key the studio added shows the studio's delegate, and their own keys show
  none

#### Scenario: A key the owner already registered

- **WHEN** a caller acting through a studio adds a key the account already holds
- **THEN** it is refused as a duplicate without naming the existing key's label, and the
  existing key keeps its delegate
