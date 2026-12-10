## MODIFIED Requirements

### Requirement: A build is authorized by a short-lived capability naming exact repositories
A build MUST be authorized by a token minted for that build alone, enumerating every
repository it may touch as an exact name, and expiring no later than shortly after the
build's own deadline.

The capability MUST grant:

- read and write on the owner's image repository,
- read on the mirrored upstream repositories a build resolves before running tenant code.

It MUST NOT grant deletion, MUST NOT grant enumeration, MUST NOT name any repository
by pattern or prefix, and MUST NOT name any layer-cache repository. An exact list is what
makes the grant reviewable: there is no expression that could match more than was
intended.

Read accompanies write on the owner's image repository deliberately, because a push
checks which layers the repository already holds before uploading, and mounts layers it
already has rather than re-uploading them.

The build pod MUST receive this capability directly and MUST NOT hold any credential that
could be exchanged for a different one.

#### Scenario: A build writes its own repositories
- **WHEN** a build pushes its image
- **THEN** the push succeeds

#### Scenario: A build has no cache repository
- **WHEN** a build attempts to read or write a layer-cache repository, including its owner's former one
- **THEN** the registry refuses it, because the build's capability does not name that repository

#### Scenario: A build cannot write another owner's repositories
- **WHEN** a build attempts to push to a repository belonging to another owner
- **THEN** the registry refuses it

#### Scenario: Tenant build instructions cannot read another owner's image
- **WHEN** a project's build instructions name another owner's image as a base image
- **THEN** the pull is refused, because the build's capability does not name that repository

#### Scenario: A near-miss repository name grants nothing
- **WHEN** a build attempts to access a repository whose name merely extends or resembles one the capability names
- **THEN** the registry refuses it

#### Scenario: The capability expires
- **WHEN** a build's capability is presented after its expiry
- **THEN** the registry refuses it

#### Scenario: A build cannot delete
- **WHEN** a build attempts to delete a manifest in its own repository
- **THEN** the registry refuses it

## ADDED Requirements

### Requirement: A seed build may only read the mirrored repositories
A seed build SHALL be authorized by a token minted for that seed alone, granting read on
the mirrored upstream repositories and nothing else, and expiring no later than shortly
after the seed's own deadline.

#### Scenario: A seed resolves the base images
- **WHEN** a seed build pulls the base images through the registry acting as a mirror
- **THEN** the pulls succeed

#### Scenario: A seed cannot reach any owner's repository
- **WHEN** a seed build attempts to read or write any owner's image repository
- **THEN** the registry refuses it

#### Scenario: A seed cannot push
- **WHEN** a seed build attempts to push to any repository, mirrored ones included
- **THEN** the registry refuses it
