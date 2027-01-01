# deployment-power-ui Specification

## MODIFIED Requirements

### Requirement: A running app can be stopped from its row

A `ready` deployment whose desired power is `running` SHALL offer a **Stop** action. Stop SHALL ask for confirmation, explaining that the app stops running, that its data is kept, that its storage still counts toward what the app costs, and that visitors see a "stopped" page until it is started again. Confirming SHALL request the stop.

#### Scenario: Stopping an app

- **WHEN** the owner chooses Stop on a running app and confirms
- **THEN** the stop is requested and the row shows Stopping

#### Scenario: Declining

- **WHEN** the owner chooses Stop and cancels the confirmation
- **THEN** nothing is requested
