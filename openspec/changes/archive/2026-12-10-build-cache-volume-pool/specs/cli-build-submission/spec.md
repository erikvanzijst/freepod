## MODIFIED Requirements

### Requirement: A build is created from the uploaded artifact

The client SHALL create a build for the project's recorded deployment, referencing the
uploaded artifact identifier, and, when the user asked for it, the request to build
without the build cache. It SHALL supply nothing else, and SHALL NOT attempt to specify
the build's owner, which is the deployment's.

#### Scenario: A build is queued

- **WHEN** the client creates a build for a successfully uploaded artifact
- **THEN** the platform returns a build in a queued state, belonging to the project's deployment

#### Scenario: The cache is declined on request

- **WHEN** the user deploys with `--no-cache`
- **THEN** the client creates the build with the request to build without the build cache

#### Scenario: The cache is used by default

- **WHEN** the user deploys without `--no-cache`
- **THEN** the client creates the build without declining the build cache

## ADDED Requirements

### Requirement: Deploy can build without the build cache
`freepod deploy` SHALL accept `--no-cache`, which builds the project on a clean build
state instead of reusing earlier builds' state. The flag SHALL conflict with deploying
without a build.

#### Scenario: A clean build is requested
- **WHEN** the user runs `freepod deploy --no-cache`
- **THEN** the project is built without reusing state from any earlier build, and deployed as usual

#### Scenario: No build, no cache flag
- **WHEN** the user combines `--no-cache` with deploying without a build
- **THEN** the client refuses the combination as a usage error before contacting the platform
