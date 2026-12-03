# Spec Delta

## MODIFIED Requirements

### Requirement: The S3 ingress deliberately omits the forward-auth middleware

The Garage ingress SHALL NOT attach the platform's authentication middleware (app
authentication's forward-auth) or any other forward-auth middleware, and SHALL NOT attach any
other middleware that inspects, rewrites, adds or removes request headers, the request URI or
the query string.

This omission is deliberate and load-bearing. Garage authenticates requests with AWS SigV4,
either from an `Authorization` header or from a presigned URL's query-string signature. Routing
those requests through the platform's forward-auth breaks them **twice over**: the verifier sees
no platform session and, for a SigV4 `Authorization` header, no bearer token it accepts, so it
refuses the request before Garage is ever reached. Even if it did not, the edge removes
`Authorization` and rewrites identity headers, so the SigV4 signature computed by the client
no longer verifies against what Garage receives.

Because an ingress that silently lacks authentication is a landmine for the next reader, the
reason for the omission SHALL be recorded in an in-line comment on the ingress resource itself,
following the precedent set by the webhooks ingress in `tf/app/caelus/ingress.tf`, which bypasses
the platform's forward-auth for the same class of reason and documents why in place.

Authentication is not weakened, only relocated: every request is verified by Garage's own SigV4
check, and the ability to obtain a presigned URL is controlled by the Caelus API.

#### Scenario: No auth middleware is attached

- **WHEN** the Garage Ingress resource is inspected
- **THEN** it carries no forward-auth middleware annotation
- **AND** it carries no other request-mutating middleware

#### Scenario: The omission is justified in place

- **WHEN** the Garage ingress source in `tf/app/garage/` is read
- **THEN** an in-line comment states that S3 SigV4 and presigned-URL signatures are
  incompatible with the platform's forward-auth, and that the omission is intentional

#### Scenario: A signed request authenticates end to end

- **WHEN** an external client issues a SigV4-signed S3 request through an environment's
  `https://blob.<domain>` with valid credentials
- **THEN** Garage verifies the signature and serves the request
- **AND** no sign-in redirect or `401` is returned by the edge

#### Scenario: An unsigned request is rejected by Garage, not by the edge

- **WHEN** an unauthenticated request is made to a private object through the edge
- **THEN** the response is an S3-formatted access-denied error produced by Garage
- **AND** the response is not a sign-in redirect
