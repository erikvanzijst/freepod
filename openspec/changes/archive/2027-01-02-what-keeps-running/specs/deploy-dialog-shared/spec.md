# deploy-dialog-shared

## MODIFIED Requirements

### Requirement: An install lists what the app offers
The Dashboard's `DeployDialog` SHALL show a card between the header and the app settings when
installing an app, and none when editing a deployment. The card SHALL show, in this order, what
the app costs in a typical month, the titles of the features in the product's listing, and what
pays for it: the free allowance if it covers the product and isn't used up, else the account's
credit. It SHALL omit the cost or the features when the listing has none.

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

## ADDED Requirements

### Requirement: An app that can't be added says why
When nothing would pay for the app, or the account has the most apps it can have, the install dialog SHALL say so in place of what pays for the app, and what to do about it. It SHALL then show neither the app settings nor a Launch button. It SHALL NOT mention payment methods.

#### Scenario: The maximum number of apps
- **WHEN** a user with 50 apps opens an app to install, and 50 is the maximum
- **THEN** the dialog says that an account can have 50 apps, and to remove one or contact support

#### Scenario: No credit left
- **WHEN** a user without credit opens an app that the allowance doesn't cover
- **THEN** the dialog says that their credit is used up, and how to get help

#### Scenario: The allowance is used up
- **WHEN** a user without credit opens an app that the allowance covers, after using it up in January
- **THEN** the dialog says that they can add the app from February 1

#### Scenario: It changed in the meantime
- **WHEN** the platform refuses the new app although the dialog offered it
- **THEN** the dialog shows the platform's explanation
