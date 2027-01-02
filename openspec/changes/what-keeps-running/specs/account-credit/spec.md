# account-credit

## MODIFIED Requirements

### Requirement: Granted credit is announced
Granting credit SHALL queue an email to the account's owner with the amount, the reason and the credit they now have. When the grant starts apps again, the email SHALL list them, and no other email SHALL be sent about it.

#### Scenario: Email about granted credit
- **WHEN** an account with €4.10 credit left is granted €5.00
- **THEN** its owner gets "You've received €5.00 credit", with the reason, and that they now have €9.10

#### Scenario: Apps start again
- **WHEN** an account whose credit was used up is granted €5.00, and two of its apps start again
- **THEN** the same email lists the two

## ADDED Requirements

### Requirement: Granting credit starts apps right away
Granting credit SHALL start the apps that the platform had stopped and that may run again, in the same transaction, without waiting for the hourly check. An app that is busy SHALL start at a later check.

#### Scenario: Credit for a stopped account
- **WHEN** an administrator grants credit to an account whose apps stopped because its credit was used up
- **THEN** the apps are starting when the grant returns

#### Scenario: The grant fails
- **WHEN** granting credit fails and is rolled back
- **THEN** no app is started
