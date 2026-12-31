# Spec Delta

## ADDED Requirements

### Requirement: A catalog file may state a typical monthly cost
The `product` block MAY hold `typical_cost_cents`: what the app costs in a typical month, in euro cents excluding VAT, based on measured usage. It SHALL be a positive integer. It is shown to people and SHALL NOT be used to calculate a bill.

#### Scenario: Typical cost given
- **WHEN** a catalog file sets `typical_cost_cents: 600`
- **THEN** the file is valid

#### Scenario: No typical cost
- **WHEN** a catalog file leaves it out, as Custom's does
- **THEN** the file is valid and no estimate is shown

#### Scenario: Zero
- **WHEN** a catalog file sets `typical_cost_cents: 0`
- **THEN** validation fails with an error that names the field
