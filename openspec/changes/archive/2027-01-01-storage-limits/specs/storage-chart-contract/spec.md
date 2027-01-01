# storage-chart-contract Specification

## ADDED Requirements

### Requirement: The disk limit sizes one named claim

A catalog chart with a disk SHALL size exactly one claim by the injected disk limit: the one that its catalog file names. Its other volumes, such as a bundled database's, SHALL keep a size of their own. A chart whose catalog file names none SHALL NOT size any claim by it. No chart SHALL use the limit for anything else, so that changing it restarts nothing.

#### Scenario: Rendering with an unusual size

- **WHEN** a catalog chart is rendered with a disk limit that no other volume has
- **THEN** exactly one claim requests it, and has the name in the catalog file

#### Scenario: Rendering with two sizes

- **WHEN** a catalog chart is rendered twice, with different disk limits
- **THEN** only the size of that claim differs
