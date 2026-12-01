# Spec Delta

## ADDED Requirements

### Requirement: Settings shows a held immutable value read-only
In edit mode, every field whose property the form's template marks `x-caelus-immutable`
and whose value the deployment holds SHALL be shown read-only with that value, with a
tooltip on hover saying that it was chosen when the app was deployed and cannot be changed. The update
SHALL carry that value exactly as the deployment holds it.

A marked field the deployment does not hold SHALL stay editable, and the deploy dialog
in create mode SHALL offer marked fields like any other.

#### Scenario: A pre-SSO Nextcloud in Settings
- **WHEN** a deployment holds `auth.enabled: false`, its template marks `auth.enabled`
  immutable, and the owner opens Settings
- **THEN** "Sign in with Freepod" is shown unticked and read-only, and hovering it explains
  that it cannot be changed

#### Scenario: Saving around an immutable field
- **WHEN** the owner changes another value in that dialog and saves
- **THEN** the update carries `auth.enabled: false`

#### Scenario: Choosing the value when deploying
- **WHEN** a user deploys a product whose template marks `auth.enabled` immutable
- **THEN** the deploy dialog offers "Sign in with Freepod" as an editable checkbox

#### Scenario: A marked value the deployment does not hold
- **WHEN** a deployment holds no `auth.enabled` and its template marks it immutable
- **THEN** Settings offers the field as editable, filled from the schema's default
