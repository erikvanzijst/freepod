# deployment-power-api Specification

## Purpose

Stopping and starting a deployment on request: the REST endpoints and their `caelus` equivalents, who may call them, when they are accepted, and what they answer. Also how the platform holds a deployment stopped, for maintenance or while nothing pays for it.

## Requirements

### Requirement: A deployment can be stopped

`POST /api/users/{user_id}/deployments/{deployment_id}/stop` SHALL stop the deployment: in one transaction it SHALL record a `stopped` power row with reason `manual`, point the deployment's desired power at it, and enqueue a reconcile. It SHALL answer with the deployment read.

#### Scenario: Stopping a running deployment

- **WHEN** the owner stops a running, `ready` deployment
- **THEN** the response is the deployment, with desired power `stopped` and applied power `running`
- **AND** a reconcile is queued for it

### Requirement: A deployment can be started

`POST /api/users/{user_id}/deployments/{deployment_id}/start` SHALL start a stopped deployment: in one transaction it SHALL record a `running` power row with reason `manual`, point the desired power at it, and enqueue a reconcile. It SHALL answer with the deployment read.

#### Scenario: Starting a stopped deployment

- **WHEN** the owner starts a stopped, `ready` deployment
- **THEN** the response is the deployment, with desired power `running` and applied power `stopped`
- **AND** a reconcile is queued for it

### Requirement: Power changes require a ready deployment

Stop and start SHALL be accepted only for a deployment whose status is `ready`. Any other status SHALL be refused with `409` and code `deployment_not_ready`, and SHALL record nothing. A failed deployment's state is uncertain, and re-applying it with a different power would make the outcome unpredictable.

#### Scenario: A failed deployment cannot be stopped

- **WHEN** the owner stops a deployment whose status is `error`
- **THEN** the request is refused with `409` and code `deployment_not_ready`
- **AND** no power row is recorded and no reconcile is queued

#### Scenario: A deployment still provisioning cannot be stopped

- **WHEN** the owner stops a deployment whose status is `provisioning`
- **THEN** the request is refused with `409` and code `deployment_not_ready`

### Requirement: A power change refused by an open reconcile records nothing

When a reconcile for the deployment is already queued or running, stop and start SHALL be refused with `409`, as every other deployment write is, and the transaction SHALL be rolled back so that no power row remains.

#### Scenario: Stopping while a reconcile is running

- **WHEN** a deployment's reconcile is running and the owner sends stop or start
- **THEN** the request is refused with `409`
- **AND** no power row is recorded

### Requirement: Power requests are idempotent

A stop for a deployment whose desired power is already `stopped`, or a start for one whose desired power is already `running`, SHALL record nothing, enqueue nothing and answer with the deployment read, whether or not the earlier change has been applied yet.

#### Scenario: Stopping twice

- **WHEN** the owner stops a deployment that is already stopped or stopping
- **THEN** the response is the deployment as it stands
- **AND** no power row is recorded and no reconcile is queued

#### Scenario: Starting a running deployment

- **WHEN** the owner starts a deployment whose desired power is `running`
- **THEN** the response is the deployment as it stands, and nothing is recorded

### Requirement: Start lifts only stops the caller may lift

Start SHALL run a deployment whose desired power is `stopped` with reason `manual`. A deployment held for maintenance SHALL be refused with `409` and code `under_maintenance`, whatever its status, and SHALL record nothing. A deployment stopped for any other reason, such as `payment`, SHALL be refused with `409` and code `not_startable`, and SHALL record nothing.

#### Scenario: A deployment stopped for payment

- **WHEN** the owner starts a deployment stopped for payment
- **THEN** the request is refused with `409` and code `not_startable`

#### Scenario: A deployment held for maintenance

- **WHEN** the owner or an administrator starts a deployment held for maintenance
- **THEN** the request is refused with `409` and code `under_maintenance`, even if the deployment is `error`

### Requirement: Power endpoints are owner-authorized

Stop and start SHALL be authorized as every other deployment write: the deployment's owner, or an administrator, MAY call them; anyone else SHALL receive `403`. A deployment that does not exist under the given user SHALL answer `404`. The power row SHALL record the caller as its actor.

#### Scenario: An administrator stops someone else's deployment

- **WHEN** an administrator stops another user's deployment
- **THEN** the deployment is stopped and the power row records the administrator as actor

#### Scenario: Another user is refused

- **WHEN** a non-administrator stops a deployment they do not own
- **THEN** the request is refused with `403`

### Requirement: The operator CLI has stop and start

`caelus` SHALL offer `stop-deployment` and `start-deployment`, taking the owner's user id and the deployment id, with the same preconditions, idempotence and errors as the REST endpoints. A power row recorded through `caelus` SHALL have no actor, marking it as a platform action.

#### Scenario: An operator stops a deployment

- **WHEN** an operator runs `caelus stop-deployment` for a `ready` deployment
- **THEN** the deployment is stopped exactly as through the API
- **AND** the power row records no actor

#### Scenario: The same refusal through either surface

- **WHEN** an operator runs `caelus start-deployment` for a deployment whose status is `error`
- **THEN** the command fails with the same `deployment_not_ready` refusal the API gives

### Requirement: An operator holds a deployment for maintenance

Operators SHALL be able to hold a deployment for maintenance, in-process and not over HTTP. Holding SHALL record a `stopped` row with reason `maintenance` and no actor, point the desired power at it and enqueue a reconcile, in one transaction. It SHALL be accepted only for a `ready` deployment, whatever its power (code `deployment_not_ready` otherwise), and refused while a reconcile is open. Holding a held deployment SHALL change nothing.

#### Scenario: Holding a running deployment

- **WHEN** an operator holds a ready, running deployment
- **THEN** a `stopped` row with reason `maintenance` and no actor is recorded, and a reconcile is queued

### Requirement: Releasing maintenance restores the power before it

Releasing SHALL record a row with the state and reason of the newest row outside maintenance that was applied without error, or `running` with reason `manual` when there is none. It SHALL have no actor and SHALL enqueue a reconcile. It SHALL be accepted for a `ready` or `error` deployment. Releasing a deployment that is not held SHALL change nothing.

#### Scenario: Releasing restores the owner's own stop

- **WHEN** a deployment its owner had stopped is held and then released
- **THEN** the release records `stopped` with reason `manual`, and the deployment stays stopped

#### Scenario: Releasing restores a payment stop

- **WHEN** a deployment stopped for payment is held and then released
- **THEN** it is stopped for payment again

#### Scenario: A deployment that never changed power

- **WHEN** a deployment with no earlier power row is held and released
- **THEN** the release records `running` with reason `manual`

#### Scenario: Failed and superseded rows are skipped

- **WHEN** the newest rows before the hold are a start that failed and a start that was never applied
- **THEN** releasing restores the stop applied before them

#### Scenario: Releasing a failed deployment

- **WHEN** a held deployment's last reconcile failed
- **THEN** releasing it is accepted

### Requirement: A deployment held for maintenance accepts no release

Updating a deployment held for maintenance SHALL be refused with `409` and code `under_maintenance`, and SHALL create no release, change no status and enqueue nothing. The refusal SHALL hold even when the hold lands between the request's checks and its write. Stop SHALL change nothing, as for any stopped deployment. Delete SHALL be accepted.

#### Scenario: An update during maintenance

- **WHEN** the owner, an administrator or the upgrader updates a held deployment
- **THEN** the request is refused with `409` and code `under_maintenance`, and the deployment's desired release is unchanged

#### Scenario: Updating after maintenance

- **WHEN** the deployment has been released from maintenance and the reconcile has finished
- **THEN** an update is accepted again

### Requirement: The platform holds a deployment when nothing pays for it
The platform SHALL be able to hold a deployment that may not run, in-process and not over HTTP. Holding SHALL record a `stopped` row with reason `payment` and no actor, point the desired power at it and enqueue a reconcile, in one transaction. It SHALL apply to a deployment that is `ready`, or in `error` with an applied release, whatever its power. It SHALL NOT apply to a deployment under maintenance or with an open reconcile.

#### Scenario: Holding a running deployment
- **WHEN** the platform holds a `ready`, running deployment
- **THEN** a `stopped` row with reason `payment` and no actor is recorded, and a reconcile is queued

#### Scenario: Holding a failed deployment
- **WHEN** the platform holds a deployment in `error` whose previous release still runs
- **THEN** it gets a new release with the same values, which is applied stopped, and the failed release keeps its outcome

#### Scenario: Holding a deployment whose values would be refused now
- **WHEN** the platform holds such a deployment and its own domain no longer points to the platform
- **THEN** it is held all the same

#### Scenario: Starting a held deployment
- **WHEN** its owner or an administrator starts a held deployment
- **THEN** the request is refused with `409` and code `not_startable`

### Requirement: Releasing a held deployment restores what its owner chose
Releasing SHALL record a row with reason `manual`, no actor, and the state of the newest `manual` row that was applied without error, or `running` when there is none, and SHALL enqueue a reconcile. It SHALL apply only to a deployment that is `ready`, or in `error` with an applied release, and whose desired power is `stopped` with reason `payment`.

#### Scenario: It was running
- **WHEN** a deployment that ran before the hold is released
- **THEN** the release records `running`, and the deployment starts

#### Scenario: Its owner had stopped it
- **WHEN** a deployment that its owner had stopped is held and then released
- **THEN** the release records `stopped` with reason `manual`, and its owner can start it

#### Scenario: Starting fails
- **WHEN** a released deployment fails to start
- **THEN** it is held as before, with the same dates, and its status is `error`
