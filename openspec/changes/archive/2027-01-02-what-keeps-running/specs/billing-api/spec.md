# billing-api

## MODIFIED Requirements

### Requirement: The administrators' overview
`GET /api/billing` SHALL give administrators the totals of the last closed month's bills, how many bills are still missing and which usage is behind, and for every account its number of running and stopped apps, what it used this month and the credit it has left. It SHALL list the apps that were kept past their date, each with its owner, since when it is stopped, until when it was kept, what it stores, and when its owner was last reminded about that date. It SHALL need the `admin` scope.

#### Scenario: A month in progress
- **WHEN** 18 of 20 bills for January have been made
- **THEN** the overview has the totals of those 18 and says that 2 are missing

#### Scenario: No month closed yet
- **WHEN** billing started this month
- **THEN** the overview has the accounts, and no last month

#### Scenario: An app kept past its date
- **WHEN** it is March 10 and an app was kept until March 3
- **THEN** the overview lists it, with the day its owner last got a reminder

#### Scenario: An app that is still kept
- **WHEN** an app is kept until March 3 and it is March 2
- **THEN** the overview doesn't list it

### Requirement: The command line does the same
`caelus` SHALL offer `get-billing`, `list-bills`, `grant-credit` and `get-billing-overview`, with the same results and the same rules on who may use them as the API, and `billing-worker`, which makes the bills, stops and starts apps, and sends the reminders.

#### Scenario: Granting credit on the command line
- **WHEN** an administrator runs `caelus grant-credit 12 --amount-cents 500 --reason "Sorry for the outage"`
- **THEN** account 12 gets €5.00 credit, an audit log entry and an email, as through the API

#### Scenario: One pass
- **WHEN** an operator runs `caelus billing-worker --once`
- **THEN** it makes the bills that are due, stops and starts what has to, prints what it did, and exits

## ADDED Requirements

### Requirement: This month so far says what may run
`GET /api/users/{user_id}/billing` SHALL also return which apps may run: all, those the allowance covers, or none. It SHALL return whether 80% of the allowance or of the credit is used, by the same rule as the emails, the number of apps, and the most the account can have, or null without a maximum.

#### Scenario: The credit is used up
- **WHEN** an account has no credit left and some of its allowance
- **THEN** the response says that the apps the allowance covers may run

#### Scenario: Nearly used
- **WHEN** an account without credit has used €81.20 of its €100.00 allowance
- **THEN** the response says that the allowance is nearly used
