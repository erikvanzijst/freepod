# product-catalog-format Specification

## ADDED Requirements

### Requirement: A catalog file names the claim of the app's disk
The `product` block MAY hold `disk_claim`: the name of the PersistentVolumeClaim that the disk limit is for, with `{release}` standing for the release's name. It SHALL be a valid name for a claim. Without it, the product's apps have no disk as far as their owners are concerned: no gauge, no limit and no emails.

#### Scenario: A fixed name
- **WHEN** a catalog file sets `disk_claim: library`
- **THEN** the disk of each of its apps is the claim `library` in the app's namespace

#### Scenario: A name with the release in it
- **WHEN** a catalog file sets `disk_claim: "{release}-data"`
- **THEN** the disk of an app whose release is `nextcloud-ab12cd` is the claim `nextcloud-ab12cd-data`

#### Scenario: Not a valid name
- **WHEN** a catalog file sets a `disk_claim` that can't be the name of a claim
- **THEN** validation fails with an error that names the field
