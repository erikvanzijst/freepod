# Spec Delta

## MODIFIED Requirements

### Requirement: Access requires a key registered on the account that owns the deployment
The resolver MUST admit a connection only when the offered public key is registered on the account that owns the deployment the username names, and the key's scopes open that deployment under `ssh-key-data-model`, judged by the product of the deployment's desired template. A key registered on one account MUST NOT open another account's deployment, a key MUST NOT open a deployment its scopes do not reach, and a key registered on no account MUST NOT open anything. When the deployment's product cannot be determined, only a key that opens every deployment of its account MAY be admitted.

Losing ownership of a deployment MUST end access to it, because the account consulted is the deployment's current owner.

#### Scenario: Owner's registered key is admitted
- **WHEN** a client offers a key registered on the account owning the deployment its username names
- **THEN** the connection is admitted and proxied to that deployment's sidecar

#### Scenario: Another account's key is refused
- **WHEN** a client offers a key registered on a different account than the one owning the deployment
- **THEN** the connection is refused

#### Scenario: An unregistered key is refused
- **WHEN** a client offers a key registered on no account
- **THEN** the connection is refused

#### Scenario: Ownership change moves access
- **WHEN** a deployment's ownership changes
- **THEN** the new owner's keys are admitted and the previous owner's are refused

#### Scenario: A custom-scoped key opens a custom deployment
- **WHEN** a client offers the owner's key with scopes `deployments:custom:write git:write` for one of the owner's `custom` deployments
- **THEN** the connection is admitted

#### Scenario: A custom-scoped key does not open another product
- **WHEN** a client offers the owner's key with scopes `deployments:custom:write git:write` for the owner's Nextcloud
- **THEN** the connection is refused like any other refusal, and the resolver's log names the cause as the key's scopes

#### Scenario: A custom-scoped key and an unknown product
- **WHEN** a client offers a key with scopes `deployments:custom:write` for a deployment whose product cannot be determined
- **THEN** the connection is refused with the key's scopes as the cause
