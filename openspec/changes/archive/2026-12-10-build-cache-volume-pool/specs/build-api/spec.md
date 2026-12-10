## MODIFIED Requirements

### Requirement: Builds are created from an uploaded artifact

The system SHALL provide an authenticated endpoint that creates a build for a deployment
from a previously issued artifact identifier. The caller MUST supply that identifier, and
MAY additionally ask for the build to run without the build cache; it MUST supply nothing
else. The deployment MUST be taken from the request path, and the owner from the
deployment. Neither MUST be accepted as request body input.

A build SHALL be refused for a deployment that is being deleted or has been deleted:
nothing can be released into it, so a build for it could only be wasted.

The system SHALL NOT refuse a build because of which product the deployment runs or
which values its chart declares. Whether a chart consumes an image is that chart's
concern, not the build path's.

#### Scenario: Build is created for an uploaded artifact

- **WHEN** a deployment's owner creates a build for it, referencing an artifact they uploaded
- **THEN** a build is created in `queued` status, belonging to that deployment, and its location is returned

#### Scenario: A build is created without the cache

- **WHEN** a deployment's owner creates a build and asks for it to run without the build cache
- **THEN** a build is created in `queued` status that records the request, and it runs without any earlier build's state

#### Scenario: The cache is used unless declined

- **WHEN** a build is created without saying whether to use the build cache
- **THEN** the build uses the build cache

#### Scenario: Owner is not taken from the request body

- **WHEN** a build creation request body includes a user or deployment identifier
- **THEN** that value is ignored or rejected, and the build belongs to the deployment named in the path

#### Scenario: A deleting or deleted deployment takes no builds

- **WHEN** a build is created for a deployment that is being deleted or has been deleted
- **THEN** the request is refused with a client error and no build is created

#### Scenario: Anonymous creation is refused

- **WHEN** an unauthenticated request attempts to create a build
- **THEN** the request is rejected and no build is created
