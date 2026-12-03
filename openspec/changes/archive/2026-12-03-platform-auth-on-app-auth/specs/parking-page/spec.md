# Spec Delta

## MODIFIED Requirements

### Requirement: Tenant hostnames never reach an API route

The API SHALL answer every HTTP request whose `Host`, without its port and compared case-insensitively, is not the platform's own domain with the parking response. It SHALL NOT pass that request to any API route or API middleware, for any path or method, and regardless of the identity headers the request carries.

#### Scenario: Forged identity headers on a stopped app's hostname

- **WHEN** a visitor sends `GET /api/users/me` with an `X-Freepod-Email` header to a stopped deployment's hostname
- **THEN** the response is the parking response, and no API route runs

#### Scenario: The platform's own domain

- **WHEN** a request for the platform's own domain reaches the API
- **THEN** it is handled by the API as before
