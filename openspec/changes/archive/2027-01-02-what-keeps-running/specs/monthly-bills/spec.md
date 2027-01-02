# monthly-bills

## MODIFIED Requirements

### Requirement: Administrators hear when a month is billed
When every bill of a month has been made, the system SHALL email each administrator once, with the number of bills and what they add up to: used, paid by the allowance, paid by credit and not charged. When apps were kept past their date, it SHALL say how many, with a link to them.

#### Scenario: Month complete
- **WHEN** the last January bill is made
- **THEN** each administrator gets one email that January is billed

#### Scenario: Restarted worker
- **WHEN** the worker restarts after that email was queued
- **THEN** it isn't sent again

#### Scenario: Apps kept past their date
- **WHEN** January is billed and 3 apps were kept past their date
- **THEN** the email says so

## ADDED Requirements

### Requirement: The monthly email mentions apps that are still stopped
When the account has apps that are stopped because its credit is used up, the monthly email SHALL end with a line that names them and says until when they are kept. It SHALL NOT mention apps that start again by themselves.

#### Scenario: Still stopped
- **WHEN** the January bill is made while Immich is stopped and kept until March 3
- **THEN** the email says that Immich is still stopped and kept until March 3

#### Scenario: Starting again
- **WHEN** the January bill is made on February 1, and the only stopped apps start again because of the new allowance
- **THEN** the email doesn't mention them
