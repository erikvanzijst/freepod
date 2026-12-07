# Spec Delta

## ADDED Requirements

### Requirement: A key may be restricted to one product's deployments

A key MAY carry a product restriction, the slug of the one product whose deployments it
opens. A key without one opens every deployment of its account. The restriction SHALL be
set only when the key is added and SHALL NOT change afterwards; widening it means
deleting the key and adding it again with an unrestricted caller.

#### Scenario: A restricted key

- **WHEN** a key is stored with the product restriction `custom`
- **THEN** it opens only the account's deployments of the `custom` product

#### Scenario: Existing keys are unrestricted

- **WHEN** keys registered before restrictions existed are read
- **THEN** they carry no restriction
