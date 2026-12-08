# Spec Delta

## ADDED Requirements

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
