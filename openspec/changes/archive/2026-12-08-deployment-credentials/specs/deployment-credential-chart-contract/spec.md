# Spec Delta

## Purpose

What a chart that opts in to a deployment credential is handed and how it must use it:
the Secret by name and the environment it is for, never the credential itself.

## ADDED Requirements

### Requirement: The chart receives the Secret by name and the environment

For an opted-in deployment whose credential was published, the reconciler SHALL inject
`caelus.api.secretName`, the Secret's name, and
`caelus.api.environment`, the platform's environment name, as system
values that user values cannot set or shadow. When no credential was published, no
`caelus.api` block SHALL be injected.

#### Scenario: An opted-in deployment

- **WHEN** an opted-in deployment on production is reconciled with a published credential
- **THEN** its values hold `caelus.api.secretName` naming that Secret and
  `caelus.api.environment` `prod`

#### Scenario: An environment without a keyring

- **WHEN** an opted-in deployment is reconciled where no credential keyring is configured
- **THEN** its values hold no `caelus.api` block

#### Scenario: A user value cannot point at another Secret

- **WHEN** a deployment's user values set `caelus.api.secretName`
- **THEN** the rendered chart uses the name the reconciler injected

### Requirement: No credential material in chart values

The credential SHALL reach the pod only through the Secret. Neither the chart's values
nor the stored Helm release SHALL contain it.

#### Scenario: Inspecting a release

- **WHEN** an opted-in deployment's rendered values and stored release are inspected
- **THEN** neither contains the credential

### Requirement: The chart renders without a credential

A chart that uses the credential SHALL still render when no `caelus.api`
block is injected, mounting nothing in its place.

#### Scenario: An environment without a keyring

- **WHEN** an opted-in chart is rendered without a `caelus.api` block
- **THEN** it renders, and its pods mount no credential
