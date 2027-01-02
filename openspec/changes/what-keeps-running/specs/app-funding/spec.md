# app-funding Specification

## Purpose

Which of an account's apps may run, given what is left of its free allowance and credit: stopping and starting them, how long stopped apps are kept, the emails about it, and how many apps an account can have.

## ADDED Requirements

### Requirement: What is left decides what may run
For an account without a payment method, all apps SHALL be allowed to run while it has credit left. Without credit, the apps whose product the free allowance covers SHALL be allowed to run while this month's allowance isn't used up, and no others. What is left SHALL be what Account → Billing shows, counting the usage of all its apps, stopped and deleted ones included. It SHALL NOT depend on what ran before.

#### Scenario: Credit left
- **WHEN** an account has €0.01 credit left and its allowance is used up
- **THEN** all its apps may run

#### Scenario: Only the allowance left
- **WHEN** an account has no credit, €0.50 of its allowance left, one app that the allowance covers and one that it doesn't
- **THEN** the first may run and the second may not

#### Scenario: Nothing left
- **WHEN** an account has no credit and its allowance is used up
- **THEN** none of its apps may run

### Requirement: Apps are stopped and started every hour
At least once an hour, the platform SHALL stop every app that may not run and start every app that it had stopped and that may run again. Each account SHALL be handled on its own: when one fails, the others SHALL still be handled, and it SHALL be tried again in the next hour.

#### Scenario: The allowance is used up
- **WHEN** an account without credit uses up this month's allowance on January 20
- **THEN** its apps stop within two hours

#### Scenario: A new month
- **WHEN** February starts and an app had stopped because January's allowance was used up
- **THEN** it starts again within an hour, without anyone doing anything

#### Scenario: One account fails
- **WHEN** handling one account fails
- **THEN** the other accounts' apps are stopped and started as usual

### Requirement: An app that its owner stopped stays stopped
Starting an app again SHALL put back what its owner last chose. An app that its owner had already stopped SHALL also be held while it may not run, so that it can't be started, and SHALL be stopped by its owner again afterwards.

#### Scenario: Stopped by its owner before the credit ran out
- **WHEN** an owner stops an app, the account's credit runs out, and it gets credit again
- **THEN** the app stays stopped, and its owner can start it

### Requirement: Apps that are busy wait
An app that is being installed, updated, stopped, started or deleted, or that is under maintenance, SHALL be left alone until a later hour.

#### Scenario: An update is being installed
- **WHEN** the allowance is used up while an app is being updated
- **THEN** the update finishes, and the app stops in the next hour

### Requirement: A failed app stops too
An app whose last change failed and that still runs its previous version SHALL be stopped like any other, whatever made the change fail. An app that was never installed successfully runs nothing, and SHALL be left alone.

#### Scenario: A broken deploy
- **WHEN** an owner deploys a version that doesn't start, the previous version keeps running, and the allowance is used up
- **THEN** the app stops

#### Scenario: Its own domain no longer points here
- **WHEN** that app has a domain of its own that no longer points to the platform
- **THEN** it stops all the same

### Requirement: A stop or start that fails is tried again
When stopping or starting an app fails, the platform SHALL try it again after a day, for as long as it applies, and in the next hour once a later change of the app has succeeded. When an app failed to start and may no longer run, it SHALL be treated as stopped at that moment, with a new date and email.

#### Scenario: No room on the 1st
- **WHEN** an app fails to start on February 1 because there is no room for it
- **THEN** it is tried again on February 2

#### Scenario: Repaired
- **WHEN** an app fails to start because of the version its owner deployed, and the owner deploys a version that works
- **THEN** it starts in the next hour

#### Scenario: Failed to start, then out of credit
- **WHEN** an app stopped on January 2, failed to start after a grant on January 20, and the credit is used up on March 10
- **THEN** its owner gets an email, and the app is kept for 60 days from March 10

### Requirement: The owner hears when apps stop
Whenever the platform stops apps, it SHALL email their owner in the same transaction, listing the apps with their addresses and saying what is used up. For apps that the allowance covers, the email SHALL say on which day they start again. For the others it SHALL say until when they are kept. It SHALL NOT be possible to unsubscribe. Trying a failed stop again SHALL NOT be announced.

#### Scenario: The allowance is used up
- **WHEN** an account's apps stop because January's allowance is used up
- **THEN** its owner gets "Your apps have stopped until February 1", and reads that the data is safe

#### Scenario: The credit is used up
- **WHEN** the credit runs out and apps that the allowance doesn't cover stop on January 2
- **THEN** their owner gets an email that lists them and says that they are kept until March 3

#### Scenario: Stopping keeps failing
- **WHEN** an app can't be stopped, day after day
- **THEN** its owner has received one email

#### Scenario: A later month
- **WHEN** stopping an app failed in January, and it has to stop again in March
- **THEN** its owner gets an email in March

### Requirement: Administrators hear when apps are stopped
When an hourly check has stopped apps, each administrator SHALL get one email that lists the accounts, each with its number of apps and what was used up. It SHALL also list the apps that couldn't be stopped or started since the previous check, leaving out repeated attempts. However many there are, it SHALL be one email per check.

#### Scenario: One account
- **WHEN** a check stops 3 apps of one account because its allowance is used up
- **THEN** each administrator gets one email with that account, its 3 apps and the reason

#### Scenario: Many accounts at once
- **WHEN** the allowance is set too low by mistake and a check stops the apps of 20 accounts
- **THEN** each administrator gets one email that lists all 20

#### Scenario: An app doesn't start
- **WHEN** an app failed to start on February 1
- **THEN** the next check's email to administrators names it and its owner

#### Scenario: Nothing was stopped
- **WHEN** a check only starts apps, or changes nothing, and nothing failed
- **THEN** administrators get no email

### Requirement: The owner hears when apps start again
When the hourly check starts apps, their owner SHALL get one email that lists them. An app that stays stopped SHALL NOT be listed, and trying a failed start again SHALL NOT be announced.

#### Scenario: A new month
- **WHEN** two apps start on February 1, and a third stays stopped because its owner had stopped it
- **THEN** the owner gets one email that lists the two

#### Scenario: Starting keeps failing
- **WHEN** an app fails to start on February 1, 2 and 3
- **THEN** its owner has received one email, and not three

### Requirement: The owner is warned at 80%
The owner SHALL get an email when 80% of what keeps their apps running is used: of this month's allowance, once per month, when the account has no credit; or of the credit they were last granted, once per grant, when an app would stop without it. It SHALL say how much is left and which apps would stop.

#### Scenario: The allowance is nearly used
- **WHEN** an account without credit has used €81.20 of its €100.00 allowance
- **THEN** its owner gets "You've used 81% of this month's free allowance", once this month

#### Scenario: The credit is nearly used
- **WHEN** an account was granted €10.00 and has €1.95 left, and runs an app that the allowance doesn't cover
- **THEN** its owner gets "Your credit is almost used up"

#### Scenario: More credit
- **WHEN** that account is granted another €5.00, and later has €1.00 left
- **THEN** its owner gets the email again

#### Scenario: A small grant after a lot of usage
- **WHEN** an account that used all of its credit this month is granted €2.00 and has €2.00 left
- **THEN** no warning is sent

#### Scenario: Nothing would stop
- **WHEN** an account has credit, and all its apps fit in the allowance
- **THEN** no warning about credit is sent

### Requirement: Stopped apps are kept for 60 days
An app that the platform stopped and that the allowance doesn't cover SHALL be kept for 60 days, counted from the day it was stopped, in UTC. Until the end of that last day, every text about it SHALL say that its data is safe. After it, no text SHALL say so, but that the app can be deleted. An app that starts again by itself SHALL have no such date.

#### Scenario: Before the date
- **WHEN** an app was stopped on January 2
- **THEN** its row says that the data is safe and that the app is kept until March 3

#### Scenario: On the last day
- **WHEN** it is March 3, 23:00 UTC
- **THEN** its row still says that the data is safe

#### Scenario: After the date
- **WHEN** it is March 10 and the app is still stopped
- **THEN** its row says that it was kept until March 3 and can be deleted, and not that its data is safe

#### Scenario: Stopped twice
- **WHEN** an app stops on January 2, starts again on January 20, and stops again on February 5
- **THEN** it is kept for 60 days from February 5

### Requirement: The owner is reminded before the date
The owner SHALL get an email 30, 7 and 1 days before an app's date, listing every app that the platform keeps stopped with its date, and saying what to do to keep them and that a deleted app can't be brought back. When more than one of these is due, only the last one SHALL be sent.

#### Scenario: 30 days before
- **WHEN** it is February 1 and two apps are kept until March 3
- **THEN** their owner gets one email that lists both

#### Scenario: The worker was down
- **WHEN** the check didn't run from 31 until 6 days before the date
- **THEN** the owner gets one email, not two

### Requirement: The owner hears when a stopped app is deleted
When an app that was kept past its date is deleted by anyone but its owner, the owner SHALL get an email that names it, says until when it was kept and that it can't be brought back.

#### Scenario: Deleted after the date
- **WHEN** an administrator deletes an app that was kept until March 3, on March 10
- **THEN** its owner gets an email that the app and its data have been removed

#### Scenario: Deleted by its owner
- **WHEN** the owner deletes it
- **THEN** no email is sent

### Requirement: An account can have a limited number of apps
An account without a payment method SHALL be able to have at most the configured number of apps, 3 by default, counting stopped ones. An account that already has more SHALL keep them. Two apps added at the same time SHALL NOT exceed it.

#### Scenario: The most it can have
- **WHEN** the maximum is 3 and an account with 3 apps adds another
- **THEN** it is refused

#### Scenario: Room again
- **WHEN** that account deletes one of its apps
- **THEN** it can add another right away

#### Scenario: More than the maximum
- **WHEN** an account has 5 apps and the maximum is set to 3
- **THEN** all 5 keep running
