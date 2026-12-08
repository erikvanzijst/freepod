# Spec Delta

## MODIFIED Requirements

### Requirement: A row expands to the deployment's details and actions
Selecting a row SHALL expand it in place to the deployment's address (with a
copy action), plan, version and date added, and its actions: Settings, Files
when the deployment offers file access (described as browse and download,
read-only), Database when it has a database, API access when its read model
carries a non-empty `api_scopes`, Docs when its product has a
page in the user documentation, and Remove app. The requests
that tell whether a deployment offers file and database access SHALL be made
only when its row is first expanded. A row whose deployment has a problem
SHALL start expanded.

#### Scenario: Collapsed rows make no access requests
- **WHEN** the dashboard renders deployments and no row is expanded
- **THEN** no file-access or database details are requested

#### Scenario: Expanding offers the database
- **WHEN** a user expands the row of a deployment with a provisioned database
- **THEN** its details are requested and the Database action is offered

#### Scenario: Docs opens the app's documentation
- **WHEN** a user expands the row of a catalog app
- **THEN** Docs links to that app's page under `/docs/apps/products/`, and
  for a custom deployment to the developer documentation instead

#### Scenario: API access opens the app's page in settings
- **WHEN** a user expands the row of a studio whose read model carries
  `api_scopes: ["deployments:write", "git:write"]`
- **THEN** the row offers API access, which opens `/settings/api-access/<studio id>`

#### Scenario: An app that does not act on the owner's behalf
- **WHEN** a user expands the row of a deployment whose `api_scopes` is empty
- **THEN** the row offers no API access action
