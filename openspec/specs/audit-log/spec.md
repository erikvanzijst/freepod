# audit-log Specification

## Purpose

A record, for people to read, of what happened to an account: money, limits, access and anything destructive.

## Requirements

### Requirement: The audit log records what happened to an account
An audit log entry SHALL hold when something happened, to which account, who did it (or that it was the platform), what it was, and details such as an amount. It SHALL be written in the same transaction as the change it describes.

#### Scenario: The change fails
- **WHEN** granting credit fails and is rolled back
- **THEN** the audit log has no entry for it

### Requirement: Entries outlive what they mention
Audit log entries SHALL stay when the account or the app they mention is deleted, and SHALL NOT contain personal data, such as names, email addresses or text that someone typed.

#### Scenario: Reason for credit
- **WHEN** an administrator grants credit with a reason
- **THEN** the entry holds the amount, and not the reason

### Requirement: Nothing depends on the audit log
The platform SHALL NOT read the audit log to decide anything. A fact that a decision needs SHALL be stored elsewhere.

#### Scenario: Empty audit log
- **WHEN** all audit log entries are removed
- **THEN** every balance, bill and app behaves as before

### Requirement: Deleting someone else's app is recorded
When anyone but its owner deletes an app, the audit log SHALL have an entry for the owner's account with who did it, or that it was the platform, and which app it was.

#### Scenario: An administrator deletes an app
- **WHEN** an administrator deletes another account's app
- **THEN** the audit log has an entry for that account with the administrator and the app's id

#### Scenario: The owner deletes their own app
- **WHEN** an owner deletes their app
- **THEN** no entry is added
