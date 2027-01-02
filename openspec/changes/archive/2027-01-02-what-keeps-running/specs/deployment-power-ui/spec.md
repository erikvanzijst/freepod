# deployment-power-ui

## ADDED Requirements

### Requirement: A held app says why and until when
The row of an app that is stopped because nothing pays for it SHALL read "Stopped until February 1", with the day it starts again, or "Stopped, credit used up". One that its owner had stopped, and that the allowance covers, SHALL read "Stopped". Expanded, it SHALL say when the app starts again by itself or can be started, or until when it is kept and how to keep using it. It SHALL offer no Start, and the other actions as usual.

#### Scenario: Until the next allowance
- **WHEN** an app is stopped because January's allowance is used up
- **THEN** its row reads "Stopped until February 1", and says that the data is safe and that the app starts again by itself

#### Scenario: Its owner had stopped it
- **WHEN** January's allowance is used up, and the owner had stopped the app before that
- **THEN** its row reads "Stopped", and says that the owner stopped it and can start it again from February 1

#### Scenario: The day has come
- **WHEN** it is February 1 and the app hasn't started yet
- **THEN** its row says that it starts again soon

#### Scenario: Without credit
- **WHEN** an app is stopped and kept until March 3
- **THEN** its row reads "Stopped, credit used up", and says that the data is safe and that the app is kept until March 3

#### Scenario: After the date
- **WHEN** it is March 10 and that app is still stopped
- **THEN** its row says that it was kept until March 3 and can be deleted

#### Scenario: Still stopping
- **WHEN** the stop hasn't been applied yet
- **THEN** the row is labeled Stopping, with progress
