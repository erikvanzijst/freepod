## REMOVED Requirements

### Requirement: The page says the app is free

**Reason**: Freepod will charge for apps, and people should know what one costs before they install it.
**Migration**: The page shows the typical cost instead.

## ADDED Requirements

### Requirement: The storefront shows what an app typically costs
The app catalog, the dashboard's "Add an app" panel, an app's page and the home page's pricing section SHALL show what each app costs in a typical month, as "about €7/mo". For an app without an estimate they SHALL say that it is billed by usage. None of them SHALL give "Free" as an app's price.

#### Scenario: An app with an estimate
- **WHEN** a visitor opens the app catalog, and an app's typical cost is €7
- **THEN** its row reads "about €7/mo"

#### Scenario: An app's page
- **WHEN** a visitor opens the page of that app
- **THEN** the install card reads "About €7 / month", and says that the cost depends on what the app uses

#### Scenario: An app without an estimate
- **WHEN** a visitor opens the page of an app that has no typical cost
- **THEN** its price reads "Billed by usage"
