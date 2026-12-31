# Spec Delta

## ADDED Requirements

### Requirement: The listing carries the typical cost
`GET /api/products/{product_id}/listing` and `caelus get-product-listing` SHALL also return the product's `typical_cost_cents`, null when it has none, and `free_allowance`, whether the free allowance covers its apps.

#### Scenario: A curated app
- **WHEN** a client reads the listing of an app whose catalog file sets `typical_cost_cents: 600`
- **THEN** the response has `typical_cost_cents` 600 and `free_allowance` true
