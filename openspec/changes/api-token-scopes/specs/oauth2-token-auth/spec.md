# Spec Delta

## MODIFIED Requirements

### Requirement: Token authentication grants no more than a browser session

The system SHALL treat a request authenticated by a realm-issued access token as equivalent in privilege to a browser session for the same user: both are unrestricted under `api-scopes`, whatever scopes the realm put in the token. Narrower authority SHALL come only from tokens the platform itself issues with a narrower grant.

#### Scenario: Authorization is identical to a session

- **WHEN** the same user acts through a realm-issued bearer token and through a browser
  session
- **THEN** both are authorized for exactly the same set of operations

#### Scenario: The realm's scope claim is not a grant

- **WHEN** a realm-issued access token carries `scope: openid email profile`
- **THEN** the request is authorized as unrestricted

#### Scenario: Revocation is available to the user

- **WHEN** a user wants to invalidate a credential issued to a CLI client
- **THEN** the Keycloak account console lists the client's offline session
- **AND** revoking it there prevents further token refresh
