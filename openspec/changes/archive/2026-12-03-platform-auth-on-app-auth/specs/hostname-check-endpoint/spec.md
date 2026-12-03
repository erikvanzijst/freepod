# Spec Delta

## MODIFIED Requirements

### Requirement: The public route list drops the hostname check

`GET /api/hostnames/{fqdn}` MUST NOT be among the platform edge's public API paths, so the
edge and the application agree on which routes are public. `GET /api/domains` and
`GET /api/cname-target` remain public: neither is shaped by identity.

The two lists disagreeing is a failure this deployment has met before, and an endpoint that
requires a caller while the edge lets anonymous requests reach it answers every one of them
with a refusal that looks like a platform fault.

#### Scenario: The edge and the application agree
- **WHEN** the route table and the platform edge's public path patterns are compared
- **THEN** `GET /api/hostnames/{fqdn}` appears in neither as a public route
