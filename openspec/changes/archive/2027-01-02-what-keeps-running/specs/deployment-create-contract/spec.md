# deployment-create-contract

## ADDED Requirements

### Requirement: Deployment create is refused when nothing pays for the app
Creating a deployment of a product that the account may not run SHALL be refused with `409` and code `nothing_pays`, whoever asks. The detail SHALL say what is used up, in words that a customer understands, and when it can be added if that is known.

#### Scenario: No credit for a product that the allowance doesn't cover
- **WHEN** an account without credit creates a deployment of such a product
- **THEN** it is refused with `409` and code `nothing_pays`, and nothing is created

#### Scenario: The allowance is used up
- **WHEN** an account without credit has used up January's allowance and creates a deployment of a product that it covers
- **THEN** it is refused, and the detail says that it can be added from February 1

#### Scenario: Covered by the allowance
- **WHEN** an account without credit has allowance left and creates a deployment of a product that it covers
- **THEN** it is created

### Requirement: Deployment create is refused at the maximum number of apps
Creating a deployment for an account that has the most it can have SHALL be refused with `409` and code `too_many_apps`, whoever asks. The detail SHALL give that number. A deployment that is being deleted SHALL NOT count.

#### Scenario: At the maximum
- **WHEN** the maximum is 3 and an account with 3 deployments creates a fourth
- **THEN** it is refused with `409` and code `too_many_apps`, and nothing is created
