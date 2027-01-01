# Spec Delta

## ADDED Requirements

### Requirement: A row shows what the app costs this month
Each deployment's row SHALL show its cost this month so far, excluding VAT, both collapsed and expanded. It SHALL be the same amount as the app's line on Account → Billing. When costs can't be loaded, the row SHALL leave the cost out and otherwise work as usual.

#### Scenario: Cost in the row
- **WHEN** a deployment has cost €0.58 this month
- **THEN** its row reads "€0.58 this month", and its details list "Cost this month" with €0.58

#### Scenario: Just added
- **WHEN** a deployment has no recorded usage yet
- **THEN** its row reads "€0.00 this month"

#### Scenario: Costs unavailable
- **WHEN** loading the costs fails
- **THEN** the rows show no cost, and can still be opened, expanded and changed
