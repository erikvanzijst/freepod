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

## MODIFIED Requirements

### Requirement: An SSH key belongs to an account, not to a deployment
An SSH key MUST be owned by exactly one user. A key a person added MUST NOT be scoped to, or reference, any deployment, and applies uniformly to every deployment that user owns, including deployments created after the key was registered; it MUST stop applying to deployments the user ceases to own. A key added through a delegate MUST reference that delegate and applies only to the deployments in its selection (`deployment-selection`).

Registering a key MUST NOT require the user to own any deployment.

#### Scenario: Key applies to a later deployment
- **WHEN** a user registers a key and afterwards creates a new deployment
- **THEN** the key is among that user's registered keys with no further action

#### Scenario: Key may be registered with no deployments
- **WHEN** a user who owns no deployments registers a key
- **THEN** the key is accepted and stored

#### Scenario: A delegate's key
- **WHEN** a caller acting through a studio registers a key
- **THEN** the key references the studio, and applies only to the deployments in the studio's selection
