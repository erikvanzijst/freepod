# audit-log

## ADDED Requirements

### Requirement: Deleting someone else's app is recorded
When anyone but its owner deletes an app, the audit log SHALL have an entry for the owner's account with who did it, or that it was the platform, and which app it was.

#### Scenario: An administrator deletes an app
- **WHEN** an administrator deletes another account's app
- **THEN** the audit log has an entry for that account with the administrator and the app's id

#### Scenario: The owner deletes their own app
- **WHEN** an owner deletes their app
- **THEN** no entry is added
