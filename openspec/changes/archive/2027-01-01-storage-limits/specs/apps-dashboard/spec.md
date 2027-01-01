# apps-dashboard Specification

## ADDED Requirements

### Requirement: A row with nearly full storage starts expanded
The row of an app whose storage is nearly full or full SHALL start expanded, like the row of
an app with a problem.

#### Scenario: A disk that is nearly full
- **WHEN** the dashboard lists an app whose disk is 81% full
- **THEN** its row starts expanded
