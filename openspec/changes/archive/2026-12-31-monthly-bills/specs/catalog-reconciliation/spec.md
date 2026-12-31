# Spec Delta

## MODIFIED Requirements

### Requirement: The reconciler applies listing fields in place
On every run the reconciler SHALL write each curated product's `tagline`,
`description`, `license`, `features`, `links` and `typical_cost_cents` from its
catalog document onto the product row, replacing the previous values. Changing
these fields SHALL NOT insert a template row.

#### Scenario: Changed tagline
- **WHEN** a catalog document's `tagline` changes and its template spec does
  not
- **THEN** the product's `tagline` is updated and no template row is inserted

#### Scenario: Removed feature
- **WHEN** a feature is deleted from a catalog document
- **THEN** the product's `features` no longer contain it after the next run

#### Scenario: Removed typical cost
- **WHEN** `typical_cost_cents` is deleted from a catalog document
- **THEN** the product has no typical cost after the next run

## ADDED Requirements

### Requirement: The reconciler leaves the allowance alone
Whether the free allowance covers a product SHALL be state of the database, not of the catalog. The reconciler SHALL NOT write it on an existing product.

#### Scenario: Turned off for a product
- **WHEN** the allowance has been turned off for a curated product and the reconciler runs
- **THEN** it is still off for that product
