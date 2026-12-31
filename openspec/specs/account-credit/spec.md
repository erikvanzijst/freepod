# account-credit Specification

## Purpose

Credit pays for what an account's free allowance doesn't. This capability covers its balance, the credit that new accounts start with, and the credit that administrators grant.

## Requirements

### Requirement: Credit is a balance of entries
An account's credit SHALL be the sum of its credit entries, each with an amount excluding VAT, a time and a reason. An entry SHALL NOT be changed or deleted; a mistake is corrected with an opposite entry. Credit SHALL NOT expire.

#### Scenario: Balance after a bill
- **WHEN** an account was granted €10.00 and its bills used €4.75 and €1.15
- **THEN** it has €4.10 credit

### Requirement: New accounts start with credit
Creating an account SHALL give it the configured starting credit, in the same transaction, also when an administrator creates it. No entry SHALL be made when the starting credit is configured as zero, and no email SHALL be sent about it.

#### Scenario: First sign-in
- **WHEN** someone signs in for the first time and the starting credit is €10
- **THEN** their account has €10.00 credit

#### Scenario: Starting credit is off
- **WHEN** someone signs in for the first time and the starting credit is zero
- **THEN** their account has no credit entries

#### Scenario: Existing account
- **WHEN** someone with an existing account signs in
- **THEN** their credit doesn't change

### Requirement: Administrators grant credit
An administrator SHALL be able to add credit to any account, with a positive amount in cents and a reason of 1 to 200 characters. It SHALL be recorded in the audit log together with the entry. Anyone else SHALL be refused.

#### Scenario: Granting credit
- **WHEN** an administrator grants an account €5.00 with the reason "Sorry for the outage on December 3"
- **THEN** the account's credit goes up by €5.00, and the audit log has an entry with the administrator and the amount

#### Scenario: No amount
- **WHEN** an administrator grants €0 or a negative amount
- **THEN** it is refused and nothing changes

#### Scenario: Not an administrator
- **WHEN** someone who isn't an administrator grants credit
- **THEN** it is refused, also for their own account

### Requirement: Granted credit is announced
Granting credit SHALL queue an email to the account's owner with the amount, the reason and the credit they now have.

#### Scenario: Email about granted credit
- **WHEN** an account with €4.10 credit left is granted €5.00
- **THEN** its owner gets "You've received €5.00 credit", with the reason, and that they now have €9.10
