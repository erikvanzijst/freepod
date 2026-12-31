# billing-ui Specification

## Purpose

The pages where people see what their apps cost and what pays for them, and where administrators follow billing and grant credit.

## Requirements

### Requirement: Account has a Billing section
The Account page SHALL have a Billing section at `/settings/billing`, listed before Usage.

#### Scenario: Opening Billing
- **WHEN** a signed-in user opens Account and selects Billing
- **THEN** they see this month so far, what's left of the allowance, and their bills

### Requirement: Billing shows this month so far
The Billing section SHALL show the current month's lines and total, with each app's name, hostname and cost, and a link to the usage per day. The name of an app that still exists SHALL link to that app on the dashboard. When a line says "Not charged", the page SHALL say that we don't charge for what the allowance and credit don't cover.

#### Scenario: Deleted app
- **WHEN** a line's app has been deleted
- **THEN** its name is shown without a link

#### Scenario: Nothing used yet
- **WHEN** an account has no apps
- **THEN** the page says that nothing has been used this month

### Requirement: Billing marks deleted apps
Wherever Billing lists apps, the name of an app that the account no longer has SHALL be followed by "(deleted)" and SHALL NOT be a link. An app SHALL NOT be marked while it isn't known which apps the account has.

#### Scenario: An app was deleted during the month
- **WHEN** a user opens Billing after deleting Matrix, which used something this month
- **THEN** its line reads "Matrix (deleted)", without a link

#### Scenario: The list of apps can't be loaded
- **WHEN** the account's apps can't be loaded
- **THEN** the lines are shown without links, and none is marked as deleted

### Requirement: Billing shows what's left
The Billing section SHALL show what is left of the allowance, how much it is per month, which apps it covers ("all your apps", or "the apps you build yourself"), when the next one comes, and that Freepod is free for now. It SHALL show the credit left when the account has credit or used some this month. It SHALL NOT mention payment methods.

#### Scenario: Allowance for every app
- **WHEN** the allowance is €100, covers every product, and €4.61 is used
- **THEN** the page shows "€95.39 left" and "€100.00 every month, for all your apps"

#### Scenario: No credit
- **WHEN** an account never had credit
- **THEN** the page doesn't mention credit

### Requirement: Billing lists past bills
The Billing section SHALL list the account's bills by month, newest first, each with "Nothing to pay" and its amount. Selecting one SHALL open it in place to show its lines. Without bills, it SHALL say when the first one comes and that we email it.

#### Scenario: Opening a bill
- **WHEN** a user selects the bill for January 2027
- **THEN** its lines and "To pay €0.00" appear below it

#### Scenario: No bills yet
- **WHEN** an account has no bills and it is January
- **THEN** the page says that the first bill comes on February 1

### Requirement: Usage refers to Billing
Account → Usage SHALL say that the allowance and credit aren't taken off there, with a link to Billing.

#### Scenario: Usage page
- **WHEN** a user opens Account → Usage
- **THEN** its description links to Billing for what they pay

### Requirement: Admin has a Billing section
The admin area SHALL have a Billing section at `/admin/billing` with the last closed month's totals and a list of all accounts with their apps, usage this month and credit. The list SHALL be searchable by email address and sortable by each column. When bills are missing, the page SHALL say how many, and which usage is behind.

#### Scenario: Bills missing
- **WHEN** database usage is behind and 20 accounts are waiting for January's bill
- **THEN** the page says that January can't be billed yet, because database usage is behind, and that 20 accounts are waiting

### Requirement: Administrators grant credit from the list
Each account in Admin → Billing SHALL have a "Grant credit" action that opens a dialog with the account's credit, an amount and a reason. The dialog SHALL say that the customer sees the reason and gets an email. After granting, the list SHALL show the new credit.

#### Scenario: Granting credit
- **WHEN** an administrator enters €5.00 and a reason, and selects "Grant €5.00"
- **THEN** the dialog closes and the account's credit is €5.00 higher

#### Scenario: Incomplete
- **WHEN** the amount or the reason is empty
- **THEN** granting isn't possible

### Requirement: Billing is readable on a phone
On a narrow screen, the side menu of the Account and Admin pages SHALL start collapsed, so that the page itself has room. People SHALL be able to open it.

#### Scenario: Opening Billing from the email on a phone
- **WHEN** a user opens Account → Billing on a phone
- **THEN** the side menu shows only its icons, and the names and amounts of the bill are readable

#### Scenario: A wide screen
- **WHEN** a user opens Account → Billing on a wide screen
- **THEN** the side menu starts open
