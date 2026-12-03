# Spec Delta

## ADDED Requirements

### Requirement: Production logout navigates to the verifier's sign-out
When the application is running behind the platform edge (no localStorage auth
headers), clicking "Logout" SHALL navigate the browser to
`/.freepod/auth/logout?rd=/`. That ends the platform session on this host and
the user's Keycloak session, and with it every app session issued from it.

#### Scenario: Logout in production
- **WHEN** `getStoredAuthHeaders()` returns an empty object
- **AND** the user clicks "Logout" in the dropdown menu
- **THEN** the browser navigates to `/.freepod/auth/logout?rd=/`
- **AND** after the identity provider's sign-out completes, the browser lands on
  `https://<platform host>/` without a session, where the SPA shows the landing
  page

#### Scenario: Logout ends app sessions too
- **WHEN** a user signed in to the dashboard and to a tenant app logs out of the
  dashboard
- **THEN** within 10 seconds their tenant app session is treated as absent

## REMOVED Requirements

### Requirement: Production logout navigates to oauth2-proxy sign_out
**Reason**: oauth2-proxy is removed; the platform host signs out through app authentication's reserved path.
**Migration**: Navigate to `/.freepod/auth/logout?rd=/` (see *Production logout navigates to the verifier's sign-out*).
