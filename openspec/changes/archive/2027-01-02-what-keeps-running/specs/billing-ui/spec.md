# billing-ui

## ADDED Requirements

### Requirement: One notice says what is used up
The dashboard and Account → Billing SHALL show a notice above everything else when apps are stopped because nothing pays for them, or when 80% of the allowance or credit is used. They SHALL show at most one, the first that applies: credit used up, allowance used up, credit nearly used, allowance nearly used. It SHALL say what happens to which apps and when, and how to get help. It SHALL NOT mention payment methods.

#### Scenario: The allowance is used up
- **WHEN** an account's apps are stopped until February 1
- **THEN** the notice says that this month's free allowance is used up, that the apps start again on February 1 and that the data is safe

#### Scenario: Nothing starts again
- **WHEN** the allowance is used up, and the only stopped apps are ones that their owner had stopped
- **THEN** the notice doesn't say that apps start again

#### Scenario: The credit is used up
- **WHEN** Immich and Nextcloud are stopped and kept until March 3
- **THEN** the notice names both, says that the data is safe, and says from when they can be deleted

#### Scenario: After the date
- **WHEN** it is March 10 and they are still stopped
- **THEN** the notice says that they were kept until March 3 and can be deleted, and not that the data is safe

#### Scenario: All is well
- **WHEN** nothing is stopped or nearly used
- **THEN** there is no notice

#### Scenario: About to start again
- **WHEN** credit was just granted and an app hasn't started yet
- **THEN** there is no notice about it

#### Scenario: Stopped by the owner
- **WHEN** the only stopped app is one that its owner stopped and that may run
- **THEN** there is no notice

### Requirement: Administrators see the apps kept past their date
Admin → Billing SHALL list the apps that were kept past their date, with their owner, until when they were kept, what they store, and when the owner was last reminded. Each SHALL have an action to delete it, which asks for confirmation. Without such apps, the list SHALL NOT be shown.

#### Scenario: An app kept past its date
- **WHEN** an administrator opens Admin → Billing and an app was kept until last week
- **THEN** it is listed, and deleting it asks for confirmation first

#### Scenario: Its owner wasn't reminded
- **WHEN** no reminder reached the app's owner
- **THEN** the list says so
