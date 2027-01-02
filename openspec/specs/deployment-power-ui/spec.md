# deployment-power-ui Specification

## Purpose

How the dashboard shows a deployment's power state and lets its owner stop and start it.

## Requirements

### Requirement: The status label reflects power

A `ready` deployment's status label SHALL be:
- **Maintenance** while its desired power is `stopped` with reason `maintenance`, whatever its applied power;
- otherwise **Stopped** when its desired and applied power are both `stopped`;
- **Stopping** while its desired power is `stopped` and its applied power is `running`;
- **Starting** while its desired power is `running` and its applied power is `stopped`.

Maintenance, Stopping and Starting SHALL show progress. Maintenance SHALL say that the app returns to how it was afterwards. Statuses other than `ready` SHALL keep their existing labels.

#### Scenario: A stopped app

- **WHEN** a deployment is `ready` with desired and applied power `stopped`
- **THEN** its row is labeled Stopped, without progress

#### Scenario: An app being stopped

- **WHEN** a deployment is `ready` with desired power `stopped` and applied power `running`
- **THEN** its row is labeled Stopping, with progress

#### Scenario: An app being started

- **WHEN** a deployment is `ready` with desired power `running` and applied power `stopped`
- **THEN** its row is labeled Starting, with progress

#### Scenario: An app under maintenance

- **WHEN** a deployment is `ready` with desired power `stopped` for `maintenance`
- **THEN** its row is labeled Maintenance, with progress

### Requirement: A running app can be stopped from its row

A `ready` deployment whose desired power is `running` SHALL offer a **Stop** action. Stop SHALL ask for confirmation, explaining that the app stops running, that its data is kept, that its storage still counts toward what the app costs, and that visitors see a "stopped" page until it is started again. Confirming SHALL request the stop.

#### Scenario: Stopping an app

- **WHEN** the owner chooses Stop on a running app and confirms
- **THEN** the stop is requested and the row shows Stopping

#### Scenario: Declining

- **WHEN** the owner chooses Stop and cancels the confirmation
- **THEN** nothing is requested

### Requirement: A stopped app can be started from its row

A `ready` deployment whose desired power is `stopped` SHALL offer a **Start** action in place of Stop, unless it was stopped for a reason the owner cannot lift. Start SHALL request the start without confirmation.

#### Scenario: Starting an app

- **WHEN** the owner chooses Start on a stopped app
- **THEN** the start is requested and the row shows Starting

#### Scenario: No action while failed

- **WHEN** a deployment's status is not `ready`
- **THEN** its row offers neither Stop nor Start

### Requirement: The dashboard follows power changes

While any listed deployment's desired and applied power differ, the dashboard SHALL refresh the listing on the same cadence it uses for other transitional states, and SHALL stop once they agree.

#### Scenario: Stopping completes

- **WHEN** the owner stops an app and the reconcile completes
- **THEN** the row changes from Stopping to Stopped without a manual reload

### Requirement: A refused power change is shown

When the platform refuses a Stop or Start, the dashboard SHALL show the refusal in the row and leave its state as the platform reports it.

#### Scenario: A rollout is in progress

- **WHEN** the platform refuses Stop with `409` because a reconcile is open
- **THEN** the row shows that the app is busy and to try again shortly

### Requirement: An app under maintenance offers no changes

A deployment whose desired power is `stopped` for `maintenance` SHALL offer neither Start, Stop nor Edit, whatever its status. Remove SHALL stay available. A start refused with code `under_maintenance` SHALL be explained as maintenance.

#### Scenario: The row of an app under maintenance

- **WHEN** the owner views an app held for maintenance
- **THEN** the row offers Remove only

#### Scenario: A failed app under maintenance

- **WHEN** an app held for maintenance has status `error`
- **THEN** its row offers no Edit

### Requirement: A held app says why and until when
The row of an app that is stopped because nothing pays for it SHALL read "Stopped until February 1", with the day it starts again, or "Stopped, credit used up". One that its owner had stopped, and that the allowance covers, SHALL read "Stopped". Expanded, it SHALL say when the app starts again by itself or can be started, or until when it is kept and how to keep using it. It SHALL offer no Start, and the other actions as usual.

#### Scenario: Until the next allowance
- **WHEN** an app is stopped because January's allowance is used up
- **THEN** its row reads "Stopped until February 1", and says that the data is safe and that the app starts again by itself

#### Scenario: Its owner had stopped it
- **WHEN** January's allowance is used up, and the owner had stopped the app before that
- **THEN** its row reads "Stopped", and says that the owner stopped it and can start it again from February 1

#### Scenario: The day has come
- **WHEN** it is February 1 and the app hasn't started yet
- **THEN** its row says that it starts again soon

#### Scenario: Without credit
- **WHEN** an app is stopped and kept until March 3
- **THEN** its row reads "Stopped, credit used up", and says that the data is safe and that the app is kept until March 3

#### Scenario: After the date
- **WHEN** it is March 10 and that app is still stopped
- **THEN** its row says that it was kept until March 3 and can be deleted

#### Scenario: Still stopping
- **WHEN** the stop hasn't been applied yet
- **THEN** the row is labeled Stopping, with progress
