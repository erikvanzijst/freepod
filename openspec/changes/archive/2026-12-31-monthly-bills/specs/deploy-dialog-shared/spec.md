# Spec Delta

## MODIFIED Requirements

### Requirement: An install lists what the app offers
The Dashboard's `DeployDialog` SHALL show a card between the header and the app settings when
installing an app, and none when editing a deployment. The card SHALL show, in this order, what
the app costs in a typical month, the titles of the features in the product's listing, and what
pays for it: the free allowance if it covers the product, else the account's credit if any is
left, else that Freepod is free for now. It SHALL omit the cost or the features when the listing
has none.

#### Scenario: Installing an app with listed features
- **WHEN** a user installs an app whose listing has the features "Passkeys" and "Autofill"
- **THEN** the dialog lists "Passkeys" and "Autofill" above the settings

#### Scenario: An app without listed features
- **WHEN** a user installs an app whose listing has no features
- **THEN** the card shows only the typical cost, if there is one, and what pays for the app

#### Scenario: The allowance covers the app
- **WHEN** a user installs an app with a typical cost of €1 that the allowance of €100 covers
- **THEN** the card reads "About €1/mo", and says that the allowance of €100.00 a month pays for it

#### Scenario: The allowance doesn't cover the app
- **WHEN** a user with €9.58 credit installs an app that the allowance doesn't cover
- **THEN** the card says that their credit of €9.58 pays for it

#### Scenario: No typical cost
- **WHEN** a user installs an app without a typical cost
- **THEN** the card shows no amount per month

#### Scenario: Billing unavailable
- **WHEN** loading the account's billing fails
- **THEN** the card leaves out what pays for the app, and the app can still be installed
