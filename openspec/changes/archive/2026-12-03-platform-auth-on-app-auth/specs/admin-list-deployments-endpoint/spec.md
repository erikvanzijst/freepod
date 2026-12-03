# Spec Delta

## MODIFIED Requirements

### Requirement: Admin endpoint returns all non-deleted deployments
`GET /api/deployments` SHALL return all deployments where `status != 'deleted'`, across all users. The response SHALL be a JSON array of `DeploymentRead` objects. Each object SHALL include the deployment's `user` (with `email`), `desired_template`, and `applied_template` relationships.

#### Scenario: Admin lists all deployments
- **GIVEN** there are deployments owned by multiple users, some with status `deleted`
- **WHEN** an admin sends `GET /api/deployments`
- **THEN** the response status SHALL be `200`
- **AND** the response body SHALL be a JSON array containing all non-deleted deployments
- **AND** deleted deployments SHALL NOT be included

#### Scenario: Non-admin is forbidden
- **GIVEN** a non-admin user
- **WHEN** they send `GET /api/deployments`
- **THEN** the response status SHALL be `403`

#### Scenario: Unauthenticated request
- **GIVEN** no `X-Freepod-Email` header
- **WHEN** a request is sent to `GET /api/deployments`
- **THEN** the response status SHALL be `404` (consistent with existing auth behavior)
