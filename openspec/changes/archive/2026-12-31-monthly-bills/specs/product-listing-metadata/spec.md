# Spec Delta

## ADDED Requirements

### Requirement: The listing carries the typical cost
`GET /api/products/{product_id}/listing` and `caelus get-product-listing` SHALL also return the product's `typical_cost_cents`, null when it has none, and `free_allowance`, whether the free allowance covers its apps.

#### Scenario: A curated app
- **WHEN** a client reads the listing of an app whose catalog file sets `typical_cost_cents: 600`
- **THEN** the response has `typical_cost_cents` 600 and `free_allowance` true

### Requirement: The product list carries the typical cost
`GET /api/products` SHALL return each product's `typical_cost_cents`, null when it has none.

#### Scenario: Reading the catalog
- **WHEN** an anonymous client lists the products and one's catalog file sets `typical_cost_cents: 600`
- **THEN** that product has `typical_cost_cents` 600
