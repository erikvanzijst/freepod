# deployment-power-api

## ADDED Requirements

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
