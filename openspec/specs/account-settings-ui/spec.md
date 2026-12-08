# account-settings-ui Specification

## Purpose

The web UI has no account-level surface: it offers a dashboard of deployments, an admin
area for privileged users, and the legal pages. Anything that belongs to the person
rather than to one deployment has nowhere to live. This capability introduces an account
settings page reachable from the app shell, and its first panel — managing the SSH public
keys that authenticate the account. The page is designed to hold more than keys later,
so its structure is the durable part and the keys panel is its first occupant.

## Requirements

### Requirement: An account settings page exists and is reachable from the app shell
The application MUST provide an account settings page at its own route, available to every authenticated user regardless of privilege, and MUST make it reachable from the app shell's existing account menu — the same menu that already offers the admin area and sign-out.

The page MUST be structured so that further account-level sections can be added without rework, following the pattern the admin area already uses for its panels rather than inventing a second one.

The entry MUST NOT be presented as an administrative feature: it is the ordinary user's own account, and a non-privileged user MUST see it.

#### Scenario: Ordinary user reaches settings
- **WHEN** a signed-in user without administrator privileges opens the account menu
- **THEN** an entry leading to account settings is present, and following it opens the settings page

#### Scenario: Settings is not gated on privilege
- **WHEN** a user without administrator privileges navigates directly to the settings route
- **THEN** the settings page renders

#### Scenario: Unauthenticated access is handled like the rest of the application
- **WHEN** an unauthenticated visitor navigates to the settings route
- **THEN** they are handled exactly as they are for other authenticated routes, with no settings content disclosed

### Requirement: The account menu names the account
The app shell's account menu button SHALL show the account's display name, and its email
address when the account has no display name. Its avatar SHALL show the initials of the
display name, falling back to the email address. When the button shows a display name, the
open menu SHALL begin with the name and the email address, so the user can always see
which account is signed in.

#### Scenario: An account with a name
- **WHEN** a user whose display name is `Alice Smith` and email `alice@example.com` opens
  the account menu
- **THEN** the button reads `Alice Smith` with the initials `AS`
- **AND** the menu begins with `Alice Smith` and `alice@example.com`

#### Scenario: An account without a name
- **WHEN** a user with no display name signs in
- **THEN** the button reads their email address

### Requirement: The SSH keys panel is its own component
The SSH keys panel MUST be implemented as its own component under the components directory, not inlined into the settings page, so that the page remains a composition of sections. This follows the project's standing rule that functionality is extracted into focused, single-responsibility components rather than accumulating in page-level ones.

#### Scenario: Panel is reusable
- **WHEN** the settings page renders
- **THEN** the SSH keys section is supplied by a dedicated component that the page composes

### Requirement: The panel lists registered keys with what is needed to revoke the right one
The panel MUST list the account's registered keys, showing for each the label, the fingerprint, the key type and when it was registered. Fingerprints MUST be displayed in the same `SHA256:` form the platform and standard SSH tooling use, so a user can compare what they see against their own machine.

An account with no keys MUST be shown an explanatory empty state that says what keys are for and how to add one, not a bare empty list.

#### Scenario: Keys are listed
- **WHEN** a user with registered keys opens the settings page
- **THEN** each key is listed with its label, fingerprint, type and registration time

#### Scenario: An unlabeled key is presented by its fingerprint
- **WHEN** a key carries no label, because it had no comment and none was supplied
- **THEN** the panel identifies it by its fingerprint rather than by a placeholder label, and it remains removable

#### Scenario: Empty state explains itself
- **WHEN** a user with no registered keys opens the panel
- **THEN** an explanatory empty state is shown, including how to add a key

### Requirement: Adding a key accepts a pasted public key and an optional label
The panel MUST let a user add a key by pasting a public key in OpenSSH single-line format, with an optional label. It MUST surface the platform's validation failures — unsupported type, malformed key, duplicate, private key material, more than one key pasted at once — as distinct, readable messages rather than a generic failure. It MUST select those messages from the machine-readable identifier the platform returns, never by matching on the platform's message text, so that a reworded message does not silently collapse the panel back to a generic failure.

The panel MUST warn the user before submission if the pasted content looks like a private key, and MUST NOT submit it.

#### Scenario: Valid key is added
- **WHEN** a user pastes a valid public key and submits
- **THEN** the key is registered and appears in the list with its fingerprint

#### Scenario: Rejection is explained
- **WHEN** the platform rejects a submission because the key is a duplicate
- **THEN** the panel says the key is already registered, distinguishably from other failures

#### Scenario: Each rejection reads differently
- **WHEN** the platform rejects one submission as an unsupported key type and another as private key material
- **THEN** the panel shows two different explanations, each naming its own cause

#### Scenario: Private key is caught before submission
- **WHEN** a user pastes private key material into the field
- **THEN** the panel warns that this is a private key and does not submit it

### Requirement: Deleting a key is confirmed and states its consequence
Deleting a key MUST require an explicit confirmation that identifies the key being removed and states the consequence: any machine holding that key loses access. Deletion is how a user revokes a lost device, so the panel MUST NOT make it hard to find — but it MUST NOT be a single unguarded click either.

#### Scenario: Deletion is confirmed
- **WHEN** a user chooses to delete a key
- **THEN** a confirmation identifying that key and its consequence is shown before anything is removed

#### Scenario: Confirmed deletion removes the key
- **WHEN** the user confirms
- **THEN** the key is removed and disappears from the list

### Requirement: The UI never accepts or displays private key material
No part of the settings surface may display, store, or transmit an SSH private key, and the panel MUST NOT offer to generate a keypair in the browser. Key generation belongs where the private half can stay on the user's machine.

#### Scenario: No private material is rendered
- **WHEN** any part of the SSH keys panel renders
- **THEN** no private key material is shown

#### Scenario: No in-browser generation
- **WHEN** a user looks for a way to create a key from the panel
- **THEN** the panel directs them to the client instead of generating one in the browser

### Requirement: Keys a delegate added are grouped under it

The SSH keys panel SHALL list the keys the owner added under "Your keys", saying each
opens all of their apps, and the keys a delegate added in a separate group per delegate,
headed by the delegate's name and how many apps it can see or control, saying each
only grants access to the apps that delegate can see or control, with a link to the
delegate's API access page. Such keys SHALL stay removable here.

#### Scenario: The owner's and the studio's keys

- **WHEN** the owner added `laptop` and their studio added `opencode@studio`
- **THEN** `laptop` is listed under "Your keys", and `opencode@studio` under a group
  headed by the studio's name, with a link to its API access page

#### Scenario: No delegate keys

- **WHEN** every key on the account was added by the owner
- **THEN** the panel shows no delegate group
