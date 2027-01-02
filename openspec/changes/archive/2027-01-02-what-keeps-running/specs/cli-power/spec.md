# cli-power

## MODIFIED Requirements

### Requirement: Refusals are explained in the user's terms

The client SHALL turn the platform's refusals into actionable messages. A deployment that is not `ready` SHALL be reported with its status and how to fix it. A deployment with a rollout in progress SHALL be reported as busy, with the advice to retry. A stop the user cannot lift SHALL be reported as such, naming its reason. For one because nothing pays for the deployment, that is what is used up, and when it runs again or until when it is kept.

#### Scenario: A failed deployment

- **WHEN** the platform refuses with code `deployment_not_ready` for a deployment in `error`
- **THEN** the client says the deployment is failed and that a successful `freepod deploy` is needed first

#### Scenario: A deployment stopped for payment

- **WHEN** the platform refuses start with code `not_startable`
- **THEN** the client says that the credit is used up, until when the deployment is kept, and where to read more

#### Scenario: A deployment stopped until the next allowance

- **WHEN** the platform refuses start for a deployment that the allowance covers, in January
- **THEN** the client says that this month's free allowance is used up and that the deployment starts again by itself on February 1

#### Scenario: A deployment that its owner had stopped

- **WHEN** the platform refuses start for such a deployment, and its owner had stopped it before the allowance was used up
- **THEN** the client says that they can start it again from February 1, and not that it starts again by itself

#### Scenario: A deployment held for maintenance

- **WHEN** the platform refuses start with code `under_maintenance`
- **THEN** the client says the deployment is stopped for platform maintenance, returns to how it was once that ends, and can be retried later

### Requirement: Deploying to a stopped deployment says it stays stopped

When `freepod deploy` completes a rollout to a deployment whose desired power is `stopped`, the client SHALL say that the deployment remains stopped and that `freepod start` runs it, or, when nothing pays for it, why and when it runs again. It SHALL NOT start the deployment itself.

#### Scenario: Deploying while stopped

- **WHEN** `freepod deploy` rolls out to a stopped deployment
- **THEN** the rollout completes, the deployment stays stopped, and the client points at `freepod start`

#### Scenario: Deploying while nothing pays for it

- **WHEN** `freepod deploy` rolls out to a deployment that is stopped until February 1
- **THEN** the client says so, and doesn't point at `freepod start`
