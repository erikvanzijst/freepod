# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: The Access action follows the authentication settings`
- TO: `### Requirement: The Share action follows the authentication settings`

- FROM: `### Requirement: The Access dialog shows the owner and every entry`
- TO: `### Requirement: The Share dialog shows the owner and every entry`

## MODIFIED Requirements

### Requirement: The Share action follows the authentication settings

A deployment's expanded dashboard row SHALL offer a Share action exactly when its read model reports `auth.enabled` and `auth.access: listed`. The action SHALL open the dialog that edits the access list, titled "Share". Whether it appears SHALL NOT depend on the deployment's product.

#### Scenario: Listed deployment

- **WHEN** the owner expands the row of a deployment whose read model reports enabled and `listed`
- **THEN** the row offers Share beside its other actions

#### Scenario: Anyone

- **WHEN** a deployment's read model reports enabled and `anyone`
- **THEN** its row offers no Share action

#### Scenario: Any product

- **WHEN** an App Studio deployment and a custom deployment both report enabled and `listed`
- **THEN** both rows offer the same Share action

### Requirement: The Share dialog shows the owner and every entry

The Share dialog SHALL list the owner first, marked as always having access and with no way to remove them, then every entry. An entry tied to an account SHALL show the person's name when known, their email, and when they first signed in. An unbound entry SHALL show its email, when it was added, and that nobody has signed in with it yet.

#### Scenario: Mixed list

- **WHEN** the owner opens Share on a deployment with one bound entry and one unbound entry
- **THEN** the dialog shows the owner, the bound entry with its first sign-in date, and the unbound entry as invited and not yet signed in

### Requirement: The dialog is the same for every product

The Share dialog SHALL show nothing specific to a product beyond the deployment's app name and address. It SHALL NOT refer to a product's own configuration files or settings.

#### Scenario: Custom app

- **WHEN** the owner opens Share on a custom deployment
- **THEN** the dialog has the same content and controls as for any other product
