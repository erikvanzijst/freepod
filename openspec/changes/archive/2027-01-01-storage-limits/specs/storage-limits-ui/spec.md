# storage-limits-ui Specification

## Purpose

How people see how full their apps are, and how they raise the limits.

## ADDED Requirements

### Requirement: An app's details show how full its storage is
The expanded row of an app SHALL have a "Storage" section with a bar for each kind of storage that it has, called Disk, Database and Object storage, with what is used and the limit. A bar SHALL be amber when nearly full and red when full. An app without storage SHALL have no such section.

#### Scenario: A catalog app
- **WHEN** the owner expands Immich, which uses 8.1 GB of its 10 GB disk
- **THEN** the section shows "Disk", "8.1 of 10 GB" and an amber bar

#### Scenario: Never measured
- **WHEN** an app has no measured size yet
- **THEN** its limit is shown without an amount used, and not as 0

### Requirement: Nearly full storage shows in the collapsed row
From 80%, the row SHALL say so next to the app's status: "Disk 81% full" in amber, or "Disk full" in red. When several kinds are nearly full, it SHALL name the fullest. Such a row SHALL start expanded.

#### Scenario: Following the link in the email
- **WHEN** the owner follows the link in the email that the disk is 81% full
- **THEN** the dashboard shows that app, expanded, with "Disk 81% full" and the "Change limits" button

#### Scenario: Plenty of room
- **WHEN** nothing of an app is at 80%
- **THEN** the collapsed row says nothing about storage

### Requirement: Full storage is explained
When a kind of storage is full, the section SHALL say that the app can't save anything new, that it is still running if it is, and what the owner can do: raise the limit or delete data, or contact support when the limit can't be raised.

#### Scenario: A full disk
- **WHEN** BookStack's disk is full and its limit can be raised
- **THEN** the section reads "BookStack is still running, but it can't save anything new. Raise the limit to give it more room, or delete files you no longer need."

#### Scenario: A full disk of an app that doesn't run
- **WHEN** BookStack is stopped or has failed, and its disk is full
- **THEN** the section starts with "BookStack can't save anything new."

### Requirement: The owner changes limits in a dialog
"Change limits" SHALL open a dialog with a field in GB for each kind of storage that the app has, filled with its current limit, what is used now and the highest limit. It SHALL warn, before saving, that a limit can't be lowered afterwards. It SHALL say that raising a limit doesn't cost anything by itself and that the app keeps running.

#### Scenario: Raising a disk
- **WHEN** the owner changes Disk from 10 to 50 and saves
- **THEN** the dialog closes, and the row shows "8.1 of 50 GB" right away

#### Scenario: A value that isn't possible
- **WHEN** the owner enters less than the current limit, or more than the highest
- **THEN** the field says why, and the dialog can't be saved

#### Scenario: One field changed
- **WHEN** the owner changes only the database's limit
- **THEN** only that limit is sent

### Requirement: The button follows what is possible
"Change limits" SHALL be left out when none of the app's limits can be raised, and disabled while the app can't be changed, such as while it is being set up or under maintenance.

#### Scenario: Limits that can't be raised
- **WHEN** every limit is already the highest that the owner can choose
- **THEN** the gauges are shown without the button

### Requirement: A refused change is explained
When the change is refused, the dialog SHALL stay open with the reason in plain words and with what the owner entered.

#### Scenario: Another change is still being applied
- **WHEN** the owner saves while the app is applying an earlier change
- **THEN** the dialog says that the app is busy with another change and to try again shortly

### Requirement: A full database offers a higher limit
The database details SHALL offer to raise the limit when the database is read-only or suspended and its limit can be raised.

#### Scenario: A read-only database
- **WHEN** the owner opens the details of a read-only database
- **THEN** they can go from there to the dialog for changing limits
