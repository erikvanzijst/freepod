# Spec Delta

## ADDED Requirements

### Requirement: A catalog value schema may mark properties immutable
A catalog file's `template.values_schema` MAY carry `x-caelus-immutable`, as defined in
`deployment-immutable-values`. The marker SHALL be optional, and a catalog file that
carries none SHALL keep its current meaning exactly.

The catalog loader SHALL reject a file that places the marker where
`deployment-immutable-values` does not allow it, so that a misplaced marker fails when
the catalog is loaded rather than when a tenant later updates a deployment.

#### Scenario: A catalog file with an immutable sign-in setting
- **WHEN** a catalog file marks the boolean `auth.enabled` immutable
- **THEN** it is accepted
- **AND** its deployments keep the `auth.enabled` they were created with

#### Scenario: A catalog file marking a runtime property
- **WHEN** a catalog file marks a runtime property immutable
- **THEN** the catalog loader rejects the file naming the property
