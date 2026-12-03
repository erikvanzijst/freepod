# logout-ui Specification

## Purpose

How a signed-in user signs out of the dashboard, behind the platform edge and in local development.

## Requirements

### Requirement: Email chip is a dropdown menu trigger
The email display in the AppBar top-right corner SHALL be a clickable element
that opens a dropdown menu. It SHALL display the text
`<user.email>` when a user is authenticated, or `No email set`
when no user is loaded.

#### Scenario: User clicks the email element
- **WHEN** an authenticated user clicks on the email chip/button in the AppBar
- **THEN** a dropdown menu opens anchored to the element
- **AND** the menu contains a "Logout" option

#### Scenario: Menu closes on outside click
- **WHEN** the dropdown menu is open
- **AND** the user clicks outside the menu
- **THEN** the menu closes

### Requirement: Local dev logout clears stored headers and reloads
When the application is running in local development mode (localStorage auth
headers present), clicking "Logout" SHALL clear the stored auth headers and
reload the page to re-trigger the email dialog.

#### Scenario: Logout in local dev
- **WHEN** `getStoredAuthHeaders()` returns a non-empty object
- **AND** the user clicks "Logout" in the dropdown menu
- **THEN** the `caelus.auth.headers` key is removed from localStorage
- **AND** the page is reloaded
- **AND** after reload, the `EmailDialog` appears because no user session exists

### Requirement: clearStoredAuthHeaders utility
The `useAuthEmail.ts` module SHALL export a `clearStoredAuthHeaders()` function
that removes the `caelus.auth.headers` key from `window.localStorage`.

#### Scenario: Clearing headers
- **WHEN** `clearStoredAuthHeaders()` is called
- **THEN** `window.localStorage.getItem('caelus.auth.headers')` returns `null`
- **AND** subsequent calls to `getStoredAuthHeaders()` return `{}`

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
