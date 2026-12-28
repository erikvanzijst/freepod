# Spec Delta

## ADDED Requirements

### Requirement: The image's libraries are visible to the image scan

The image SHALL identify its operating system release, and the package and version of
every shared library it contains, so that a vulnerability scan of the image reports on
them.

#### Scenario: A vulnerable library

- **WHEN** a shared library in the image has a known vulnerability that its
  distribution lists
- **THEN** scanning the image reports it against that library's package and version

### Requirement: A daemon loads only the libraries it needs

A daemon that needs no shared library SHALL be a static executable, so that one daemon's
libraries never become part of another's process.

#### Scenario: Other daemons load no library
- **WHEN** a daemon that needs no shared library is inspected
- **THEN** it is a static executable

## MODIFIED Requirements

### Requirement: One image carries every platform Go daemon

Every Go daemon the platform runs SHALL be built from its own directory under
`daemons/` in this repository, and SHALL be shipped in a single image,
`ghcr.io/erikvanzijst/freepod/daemons`. Each daemon SHALL be a separate executable,
named after its directory, at the image root (`/app-auth`, `/ssh-auth`, …).

Every daemon directory under `daemons/` SHALL be included. Adding a daemon SHALL NOT
need a new image, a new publishing step or a new registry package.

The image SHALL contain the daemons' executables, the CA certificates they use to verify
TLS, the shared libraries that a daemon cannot be built without, and the records that
identify those libraries, and nothing else: no shell, no package manager, no
credential, key or tenant data. Its processes SHALL run as a non-root user.

#### Scenario: Every daemon is in the image
- **WHEN** a version of the image is built
- **THEN** it contains one executable for each daemon directory under `daemons/`, named
  after that directory

#### Scenario: Nothing beyond the daemons
- **WHEN** the published image is inspected
- **THEN** it contains the daemon executables, CA certificates, and the shared libraries
  with their package records only, with no shell, no credential and no key

#### Scenario: Non-root
- **WHEN** a consumer runs a daemon from the image without overriding the user
- **THEN** the process does not run as root
