# billing-api Specification

## Purpose

Lets people read what they owe and why, and lets administrators see every account's billing and grant credit, through the REST API and the `caelus` command line alike.

## Requirements

### Requirement: Reading this month so far
`GET /api/users/{user_id}/billing` SHALL return the current month's lines, as a bill would list them if the month ended now, their total, the monthly allowance and what is left of it, whether the allowance covers every product, the credit left, and up to when usage is recorded. Amounts SHALL be integer euro cents excluding VAT.

#### Scenario: Within the allowance
- **WHEN** an account's covered apps cost €4.61 this month and the allowance is €100
- **THEN** the response has a line per app, a "Free allowance" line of −461, a total of 0, and 9539 left of 10000

#### Scenario: Nothing used yet
- **WHEN** an account has no usage this month
- **THEN** the response has no lines and the full allowance

#### Scenario: Last month isn't billed yet
- **WHEN** it is February 1, January's bill hasn't been made, and January used €3 of the account's €5 credit
- **THEN** the lines contain only February's usage, and the credit left is €2 minus what February used

### Requirement: Reading bills
`GET /api/users/{user_id}/bills` SHALL return the account's bills, newest first, each with the end of its period, its lines and its total.

#### Scenario: Two bills
- **WHEN** an account has bills for January and February
- **THEN** February's comes first

#### Scenario: No bills
- **WHEN** an account has no bills yet
- **THEN** the response is an empty list

### Requirement: Only the owner and administrators read an account's billing
Reading an account's billing or bills SHALL need the `account:read` scope and SHALL be refused for anyone but the account itself and administrators.

#### Scenario: Another account
- **WHEN** a user who isn't an administrator reads another account's bills
- **THEN** the request is refused with 403

### Requirement: Granting credit through the API
`POST /api/users/{user_id}/credit` SHALL grant credit for administrators, with the `admin` scope, given `amount_cents` and `reason`, and SHALL return the credit left afterwards.

#### Scenario: Unknown account
- **WHEN** an administrator grants credit to an account that doesn't exist or was deleted
- **THEN** the request is refused with 404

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

### Requirement: Reading billing is fast
Reading one account's billing, and the overview of all accounts, SHALL be calculated from daily totals, so that it doesn't get slower as usage samples add up.

#### Scenario: Long history
- **WHEN** the ledger holds years of hourly samples
- **THEN** reading an account's billing takes about as long as with one month of them

### Requirement: The command line does the same
`caelus` SHALL offer `get-billing`, `list-bills`, `grant-credit` and `get-billing-overview`, with the same results and the same rules on who may use them as the API, and `billing-worker`, which makes the bills, stops and starts apps, and sends the reminders.

#### Scenario: Granting credit on the command line
- **WHEN** an administrator runs `caelus grant-credit 12 --amount-cents 500 --reason "Sorry for the outage"`
- **THEN** account 12 gets €5.00 credit, an audit log entry and an email, as through the API

#### Scenario: One pass
- **WHEN** an operator runs `caelus billing-worker --once`
- **THEN** it makes the bills that are due, stops and starts what has to, prints what it did, and exits

### Requirement: This month so far says what may run
`GET /api/users/{user_id}/billing` SHALL also return which apps may run: all, those the allowance covers, or none. It SHALL return whether 80% of the allowance or of the credit is used, by the same rule as the emails, the number of apps, and the most the account can have, or null without a maximum.

#### Scenario: The credit is used up
- **WHEN** an account has no credit left and some of its allowance
- **THEN** the response says that the apps the allowance covers may run

#### Scenario: Nearly used
- **WHEN** an account without credit has used €81.20 of its €100.00 allowance
- **THEN** the response says that the allowance is nearly used
