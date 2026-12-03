# Spec Delta

## MODIFIED Requirements

### Requirement: Google sign-in is realm-wide and grants no access by itself

The Google option SHALL be available to every client of the `freepod` realm without
per-client configuration, and SHALL grant nothing beyond an ordinary account. Access that
is gated by group membership SHALL remain gated for accounts created or linked through
Google.

#### Scenario: Available to every realm client

- **WHEN** a user authenticates through the app-auth broker (for the dashboard or for an
  app), a CLI client or Grafana
- **THEN** the login page offers Google

#### Scenario: Development access still requires the group

- **WHEN** a Google-created account that is not a member of `freepod-dev` signs in to
  `dev.freepod.eu`
- **THEN** access is denied, as for any account outside that group

#### Scenario: No groups are assigned on creation

- **WHEN** an account is created through Google
- **THEN** it belongs to no group
