# Spec Delta

## ADDED Requirements

### Requirement: A deployment's read model carries its grant

Every read of a deployment, single or listed, for its owner or an administrator, SHALL
carry `api_scopes`: the scopes its desired template grants after the ceiling, sorted,
the same list a token for it would carry. It SHALL be an empty list for a deployment
that does not act on its owner's behalf.

#### Scenario: A studio

- **WHEN** the owner lists their deployments, among them a studio of a template granting
  `[git:write, deployments:write]`
- **THEN** the studio's entry carries `api_scopes: ["deployments:write", "git:write"]`

#### Scenario: Any other app

- **WHEN** the owner reads their Nextcloud
- **THEN** it carries `api_scopes: []`

#### Scenario: A new template version drops the grant

- **WHEN** a studio's desired template changes to one without `api.scopes`
- **THEN** its next read carries `api_scopes: []`
