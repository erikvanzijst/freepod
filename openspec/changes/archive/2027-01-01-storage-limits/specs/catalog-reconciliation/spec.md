# catalog-reconciliation Specification

## ADDED Requirements

### Requirement: The disk's claim is applied without a new template
The reconciler SHALL write `disk_claim` to the product and clear it when the catalog file doesn't have it. Changing it SHALL NOT create a template version, so that existing apps follow at once.

#### Scenario: Added to an existing product
- **WHEN** `disk_claim` is added to a catalog file and the reconciler runs
- **THEN** the product has it, and its template versions are the same as before
