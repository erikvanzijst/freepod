## REMOVED Requirements

### Requirement: Repository paths are derived by the platform
**Reason**: It required the layer cache to live in a per-owner registry repository. Builds
no longer keep a layer cache in the registry; their reusable state lives on build cache
volumes (`build-cache-volumes`). The rest of the requirement carries over unchanged into
"Image repository paths are derived by the platform".
**Migration**: Builds stop importing and exporting `cache/<owner>`, the build capability
stops naming it, and the existing cache repositories are deleted from each environment's
registry, after which garbage collection reclaims their blobs.

## ADDED Requirements

### Requirement: Image repository paths are derived by the platform
A tenant image's repository MUST be derived from its owner, and MUST never be derived from
anything inside a tenant's project. The registry MUST hold no per-owner layer-cache
repository. Mirrored upstream images MUST be stored at the path their upstream registry
uses, because a build daemon asks a mirror for the path it would have asked upstream for.

#### Scenario: Image repository is derived from the owner
- **WHEN** a build pushes an image for a given owner
- **THEN** its repository is derived from that owner's identifier and from nothing supplied by the project

#### Scenario: No layer cache is written to the registry
- **WHEN** a build completes
- **THEN** it has written to the registry only the image it pushed, and nothing to a cache repository

#### Scenario: Mirrored images keep their upstream path
- **WHEN** a build resolves an upstream base image through the registry acting as a mirror
- **THEN** it is served from the same repository path the upstream registry uses
