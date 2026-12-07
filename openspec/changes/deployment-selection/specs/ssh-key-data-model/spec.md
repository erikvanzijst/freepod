# Spec Delta

## ADDED Requirements

### Requirement: A key records the delegate that added it

A key SHALL record the delegate of the caller that added it, or none when a person added
it. The record SHALL be set only when the key is added and SHALL NOT change afterwards.
Keys added before keys recorded a delegate SHALL have none.

#### Scenario: A key added by a studio's agent

- **WHEN** a caller acting through the studio `7c1e…` adds a key
- **THEN** the key records the delegate `deployment:7c1e…`

#### Scenario: A key added by the owner

- **WHEN** the owner adds a key with a session or with a CLI signed in through the
  browser
- **THEN** the key records no delegate

### Requirement: A delegate's keys are removed with the delegate

When a deployment is deleted, the keys added through it as a delegate SHALL be deleted
with it.

#### Scenario: The studio is deleted

- **WHEN** the owner deletes a studio whose agent registered a key
- **THEN** that key no longer exists, and the owner's own keys remain
