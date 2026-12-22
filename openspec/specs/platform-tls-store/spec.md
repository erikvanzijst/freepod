# platform-tls-store Specification

## Purpose
The certificate store the ingress controller serves from: a single platform-owned object whose
default certificate is the platform certificate, owned by infrastructure code so that the
ingress controller's own chart cannot revert it.

## Requirements

### Requirement: The store is a platform-owned object, not a chart value

The certificate store MUST be an object the platform owns, in the namespace holding the
certificates, and MUST NOT be rendered by the ingress controller's Helm release.

An object rendered by a chart is reset to the chart's view of it on every upgrade of that
chart. A store shaped by a release upgrade has a failure mode where an unrelated
ingress-controller upgrade replaces the default certificate, and it surfaces as the whole fleet
being served the wrong certificate.

#### Scenario: An ingress-controller upgrade does not disturb the store

- **WHEN** the ingress controller's Helm release is upgraded
- **THEN** the store still names the platform certificate as its default

#### Scenario: The chart renders no store

- **WHEN** the ingress controller's rendered manifests are inspected
- **THEN** they contain no certificate store object

### Requirement: The store and its certificates share a namespace

The store MUST be in the same namespace as every certificate secret it names, including the
platform's default certificate.

Certificate references in the store carry a name and no namespace, and are resolved in the
store's own namespace. There is no cross-namespace form to reach for.

#### Scenario: A referenced secret is resolvable

- **WHEN** the store names a certificate secret
- **THEN** that secret exists in the store's own namespace

### Requirement: The store's certificate is served to routes that do not reference it

The store's default certificate MUST be served for connections whose name it matches, to routes
defined in any namespace, without those routes referencing it.

This is the property the whole design rests on: certificate selection happens by server name
during the handshake, before routing, so the store's certificate reaches routes that know
nothing about it. It is what removes any need to copy certificate material into tenant
namespaces.

#### Scenario: A tenant hostname gets the platform certificate

- **WHEN** a connection arrives with a tenant hostname under a tenant domain
- **THEN** the platform certificate is served

#### Scenario: No route references the certificate

- **WHEN** the routes serving tenant applications are inspected
- **THEN** none of them names the platform certificate or its secret

### Requirement: Infrastructure code owns the whole store

Infrastructure code MUST own the store declaratively: its default certificate, and a membership
list declared empty. No other platform component writes the store.

#### Scenario: Infrastructure code owns the default certificate

- **WHEN** the store is applied by infrastructure code
- **THEN** it sets the default certificate and an empty membership list

#### Scenario: Deployments do not write the store

- **WHEN** deployments are created, updated, reconciled or deleted
- **THEN** the store is not written

#### Scenario: The store serves only the platform certificate

- **WHEN** the store is inspected after infrastructure code applies it
- **THEN** its membership list is empty and its default certificate is the platform certificate
