# storage-fullness Specification

## Purpose

How full each kind of an app's storage is: what is measured, when it counts as nearly full or full, and the emails that its owner gets.

## ADDED Requirements

### Requirement: An app's storage is measured per kind
The platform SHALL keep, for every app, the last measured size of each kind of storage that it has: its disk, its database and its objects. An app has a disk if its product names a claim for it, and a database or objects if its template enables them. Databases and disks SHALL be measured every minute, and objects as often as their sizes are published.

#### Scenario: An app from the catalog
- **WHEN** an app has a data disk and bundles a database of its own
- **THEN** only its disk is measured here, because the bundled database has no limit that the owner can change

#### Scenario: An app that people build themselves
- **WHEN** an app has a database and a bucket, and no disk
- **THEN** its database and its objects are measured

### Requirement: A disk is measured inside its file system
The size of a disk SHALL be what its file system reports as used, not what the storage cluster allocated for it. How full it is SHALL be measured against what the file system can hold, which is a few percent less than the limit.

#### Scenario: No room left
- **WHEN** a 10 GB disk has no space left, with 9.7 GB used
- **THEN** it is 100% full

#### Scenario: Files that were deleted
- **WHEN** the storage cluster still holds space for files that the app has deleted
- **THEN** that space doesn't count

### Requirement: The last size stays when there is no new one
When a size can't be measured, the last one SHALL stay. A stopped app's disk isn't mounted, so it keeps the size it had. An app that was never measured SHALL have no size, which is not the same as zero.

#### Scenario: A stopped app
- **WHEN** an app with 8 GB on its disk has been stopped for a month
- **THEN** its disk still shows 8 GB

#### Scenario: Measurements are unavailable
- **WHEN** the sizes can't be read for an hour
- **THEN** nothing is changed and no email is sent, and measuring continues afterwards

### Requirement: Percentages are whole numbers
How full something is SHALL be a percentage of its limit, rounded to a whole number. That number SHALL be the one shown, emailed and compared with 80 and 100. Storage is **nearly full** from 80% and **full** from 100%.

#### Scenario: Just below
- **WHEN** a database uses 79.4% of its limit
- **THEN** it is 79% full and no email is sent

#### Scenario: A limit that was just raised
- **WHEN** the limit of a disk that is 81% full goes from 10 to 50 GB
- **THEN** it is no longer nearly full, also while the disk itself is still growing

### Requirement: The owner hears when storage is nearly full
When a kind of storage reaches 80%, the owner SHALL get one email with its size and limit, saying that the app keeps running when it is full but can't save anything new. The email SHALL offer to raise the limit, saying that this costs nothing by itself. It SHALL link to the app on the dashboard.

#### Scenario: A disk fills up
- **WHEN** Immich's 10 GB disk reaches 8.1 GB
- **THEN** its owner gets an email with the subject "Immich: disk is 81% full"

#### Scenario: The limit can't be raised
- **WHEN** the limit is already the highest that the owner can choose
- **THEN** the email suggests deleting data or contacting support instead

### Requirement: The owner hears when storage is full
When a kind of storage reaches 100%, the owner SHALL get one email saying that the app is still running but can't save anything new, with the same offer and link.

#### Scenario: From nearly full to full
- **WHEN** the owner got the email at 80% and the disk then fills up
- **THEN** the owner gets a second email, that it is full

#### Scenario: Filled between two measurements
- **WHEN** a disk goes from 50% to full between two measurements
- **THEN** the owner gets only the email that it is full

### Requirement: Each email is sent once per climb
An email SHALL NOT be repeated while the storage stays nearly full or full. It can be sent again after the storage was less than 70% full, or after a higher limit brought it back below the level that the email was about. Databases, disks and objects SHALL each have their own emails.

#### Scenario: Going back and forth around 80%
- **WHEN** a database goes from 81% to 78% and back to 81%
- **THEN** no second email is sent

#### Scenario: Full again after raising the limit
- **WHEN** the owner raises the limit after the email at 80%, to a limit of which 50% is used, and a year later 80% of it is used
- **THEN** the owner gets the email at 80% again

#### Scenario: Full again after raising the limit a little
- **WHEN** the limit of a full 10 GB disk is raised to 12 GB, which makes it 83% full, and it then fills up
- **THEN** the owner gets the email that it is full again, and none about 83%

### Requirement: Storage emails can't be unsubscribed from
The emails that storage is nearly full or full SHALL reach every owner, because an app that can't save anything loses data.

#### Scenario: No unsubscribe link
- **WHEN** the owner gets one of these emails
- **THEN** it has no unsubscribe link

### Requirement: One app's failure doesn't hold up the others
When measuring or emailing fails for one app, it SHALL be logged, and the others SHALL still be measured.

#### Scenario: One app fails
- **WHEN** recording one app's size raises an error
- **THEN** every other app is measured in the same pass
