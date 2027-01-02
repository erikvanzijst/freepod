# deployment-power-data-model

## MODIFIED Requirements

### Requirement: The reason is one of a closed set

A power row's reason SHALL be one of `manual`, `payment` or `maintenance`, enforced by the database.
- `manual` covers an owner, administrator or operator action, and the platform putting back what one of them chose.
- `payment` is a stop the platform holds while nothing pays for the deployment.
- `maintenance` is a stop the platform holds while an operator works on the deployment.

Only the platform records and lifts the last two.

#### Scenario: An unknown reason is rejected

- **WHEN** a power row is written with a reason other than `manual`, `payment` or `maintenance`
- **THEN** the database rejects the write

#### Scenario: A maintenance stop is accepted

- **WHEN** a power row is written with reason `maintenance`
- **THEN** the database accepts it

## ADDED Requirements

### Requirement: Deployment reads say when a held deployment runs again

Every deployment read, single and listed, SHALL say for a deployment whose desired power is `stopped` with reason `payment` one date, and for any other none. Dates SHALL be days in UTC. For a product that the allowance covers, it SHALL be the 1st of the month after the desired power row was recorded: when the deployment starts again by itself, or, if its owner had stopped it, when they can start it. For any other product, it SHALL be the 60th day after that row, until when it is kept.

#### Scenario: Held until the next allowance

- **WHEN** a deployment that the allowance covers is held in January
- **THEN** its read says that it starts again on February 1, and has no date until which it is kept

#### Scenario: Held after its owner had stopped it

- **WHEN** that deployment had been stopped by its owner before it was held
- **THEN** its read says that it can be started from February 1, and not that it starts again

#### Scenario: Held without credit

- **WHEN** a deployment that the allowance doesn't cover was held on January 2
- **THEN** its read says that it is kept until March 3, and not when it starts again

#### Scenario: Just after midnight

- **WHEN** it is February 1, 00:10 UTC, and that deployment hasn't been released yet
- **THEN** its read still says February 1, and not March 1

#### Scenario: Stopped by its owner

- **WHEN** a deployment is stopped with reason `manual`
- **THEN** its read has neither date
