# Spec Delta

## ADDED Requirements

### Requirement: A delegate's key opens only the deployments in its selection

A key that records a delegate SHALL open a deployment only when that deployment is in the
delegate's selection at the time of the connection and the delegate is neither being
deleted nor deleted. A key without a delegate SHALL open every deployment of its
account, as before. A refusal SHALL be as uniform as every other, and SHALL be logged
with the cause `key_out_of_selection`.

#### Scenario: An app the studio built

- **WHEN** the studio's key connects to a deployment the studio created
- **THEN** it is admitted

#### Scenario: The owner's other app

- **WHEN** the studio's key connects to the owner's Nextcloud, outside the studio's
  selection
- **THEN** it is refused, and the log names `key_out_of_selection`

#### Scenario: A selection changed

- **WHEN** the owner removes an app from the studio's selection, and the studio's key
  connects to it again
- **THEN** the connection is refused, with nothing to refresh

#### Scenario: The owner's key

- **WHEN** a key the owner added connects to any of their deployments
- **THEN** it is admitted as before
