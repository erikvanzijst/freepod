# apps-dashboard Specification

## Purpose

Present the signed-in dashboard as the list of the user's own apps, each in
plain language with its details and actions one expansion away, and keep the
app catalog one click away without leaving the dashboard.

## Requirements

### Requirement: The dashboard lists the user's own apps
The dashboard SHALL list the signed-in user's deployments under "Your apps"
and SHALL NOT list the product catalog itself. It SHALL offer adding an app
from a button beside the heading and from a row at the end of the list, both
opening the app catalog in a side panel over the dashboard. A user with no
deployments SHALL see a few starter apps from the storefront in place of the
list, and a way to open the full catalog. The signed-in navigation SHALL link
to `/apps`.

#### Scenario: Catalog opens in a side panel
- **WHEN** a user selects "Add an app" on the dashboard
- **THEN** the app catalog opens in a side panel and the dashboard stays
  underneath it

#### Scenario: Installing from the side panel
- **WHEN** a user installs an app from the side panel and it launches
- **THEN** the deploy dialog and the panel close, and the user is on the
  dashboard

#### Scenario: New user
- **WHEN** a user with no deployments opens the dashboard
- **THEN** starter apps are offered, and none of the starter apps is
  `unlisted` or `admin`

### Requirement: Each deployment is a row with a plain-language status
Each deployment SHALL be shown as a row with the deployment's own name and its
effective icon (its own, or else its product's), a status in plain words, the
deployment's address, its running version and an Open
action. A deployment in progress SHALL show a progress indicator. Open SHALL be
disabled until the app can be reached.

#### Scenario: Statuses in plain words
- **WHEN** deployments are `ready`, `error` and `deleting`
- **THEN** their statuses read Running, Needs attention and Removing

#### Scenario: Applying changes
- **WHEN** a deployment is `provisioning` without changing version
- **THEN** its status reads "Applying changes"

#### Scenario: Update to a new version
- **WHEN** a deployment running 1.120.2 is `provisioning` toward 1.121.0
- **THEN** its status reads "Updating to 1.121.0" and Open stays available

#### Scenario: First setup
- **WHEN** a new deployment is `provisioning` for the first time
- **THEN** its status reads "Setting up" and Open is disabled

#### Scenario: Not reachable yet
- **WHEN** a deployment is being removed
- **THEN** Open is disabled

#### Scenario: Custom deployments are told apart
- **WHEN** an owner has Custom deployments named `Arkanoid` and `Recipes`, one with an icon of its own
- **THEN** the rows read `Arkanoid` and `Recipes`, not the product's name
- **AND** the one with its own icon shows it, the other the Custom product's

### Requirement: A row expands to the deployment's details and actions
Selecting a row SHALL expand it in place to the deployment's address (with a
copy action), version and date added, and its actions: Settings, Files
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

#### Scenario: API access opens the app's page under Account
- **WHEN** a user expands the row of a studio whose read model carries
  `api_scopes: ["deployments:write", "git:write"]`
- **THEN** the row offers API access, which opens `/settings/api-access/<studio id>`

#### Scenario: An app that does not act on the owner's behalf
- **WHEN** a user expands the row of a deployment whose `api_scopes` is empty
- **THEN** the row offers no API access action

### Requirement: Problems are explained, with a route to support
A deployment in `error` SHALL show a notice that explains in plain words that
the app could not finish its last change, that saving its settings again may
resolve it, and that support can help otherwise. The raw error SHALL be
hidden behind a "Show details" control, and the notice SHALL offer an email
link to support@freepod.eu prefilled with the deployment's id, address and
error.

#### Scenario: Failed change
- **WHEN** a deployment's status is `error` with a Helm timeout as its error
- **THEN** its row reads "Needs attention", the notice explains the problem
  without showing the timeout until "Show details" is selected
- **AND** the support link opens an email to support@freepod.eu whose body
  names the deployment and the timeout

### Requirement: The list can be searched and sorted
The dashboard SHALL offer a search over each deployment's name, its app (the
same fields as the catalog search) and address, and a sort by newest first (the default), oldest first, name, or most recently updated. Both SHALL
be kept in the address (`search` and `sort`). Pressing `/` outside a text field
SHALL focus the search.

#### Scenario: Search by address
- **WHEN** a user searches their apps for part of a deployment's address
- **THEN** only deployments whose address or other searched fields contain
  it are listed

#### Scenario: Search by name
- **WHEN** a user searches for `ark`
- **THEN** a deployment named `Arkanoid` is listed

#### Scenario: Sort by name
- **WHEN** a user sorts by name
- **THEN** deployments are ordered by deployment name, then by address

### Requirement: A row shows what the app costs this month
Each deployment's row SHALL show its cost this month so far, excluding VAT, both collapsed and expanded. It SHALL be the same amount as the app's line on Account → Billing. When costs can't be loaded, the row SHALL leave the cost out and otherwise work as usual.

#### Scenario: Cost in the row
- **WHEN** a deployment has cost €0.58 this month
- **THEN** its row reads "€0.58 this month", and its details list "Cost this month" with €0.58

#### Scenario: Just added
- **WHEN** a deployment has no recorded usage yet
- **THEN** its row reads "€0.00 this month"

#### Scenario: Costs unavailable
- **WHEN** loading the costs fails
- **THEN** the rows show no cost, and can still be opened, expanded and changed

### Requirement: A row with nearly full storage starts expanded
The row of an app whose storage is nearly full or full SHALL start expanded, like the row of
an app with a problem.

#### Scenario: A disk that is nearly full
- **WHEN** the dashboard lists an app whose disk is 81% full
- **THEN** its row starts expanded
