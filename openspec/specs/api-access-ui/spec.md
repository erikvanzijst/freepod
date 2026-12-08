# api-access-ui Specification

## Purpose
The settings section where an owner sees every deployment that acts on their behalf,
what each one can do, which of their apps it can see or control and which SSH keys it
added, and where they hand it an app or take one back.

## Requirements

### Requirement: Settings has an API access section

The account settings page SHALL offer a section named "API access", at
`/settings/api-access`, described as "Apps and tokens that act on your behalf on
Freepod." It SHALL list each of the account's deployments that acts on the owner's
behalf, as the delegations read returns them: those whose deletion was never requested
or failed are the only ones listed.

#### Scenario: A studio is listed

- **WHEN** the owner of one App Studio and one Nextcloud opens Settings › API access
- **THEN** the section lists the studio and not the Nextcloud

#### Scenario: A studio being deleted

- **WHEN** the owner has just deleted their only studio
- **THEN** the section lists nothing

#### Scenario: A studio whose deletion failed

- **WHEN** the owner deleted a studio and its uninstall failed, leaving it in `error`
- **THEN** the section does not list it, and its page shows the not-found state

### Requirement: A delegate's row summarizes it

Each listed deployment SHALL show its name, its product, when it was added, a short
summary of what it can do, how many apps it can see or control, and how many SSH keys
it added. Selecting the row SHALL open the deployment's API access page.

#### Scenario: A studio with apps and a key

- **WHEN** a studio can see or control four apps and added one SSH key
- **THEN** its row reads "4 apps" and "1 SSH key", and selecting it opens
  `/settings/api-access/<studio id>`

#### Scenario: A new studio

- **WHEN** a studio can see or control no apps
- **THEN** its row says it has no apps yet

### Requirement: The section explains itself

Below the list, the section SHALL explain that some apps, like App Studio, need limited
ability to act on the owner's behalf, are granted it automatically at installation, and
lose it when deleted. When the account has no such deployment, the section SHALL show
that explanation as its empty state rather than an empty list.

#### Scenario: Nothing acts on the owner's behalf

- **WHEN** an account without any delegate opens the section
- **THEN** it shows the explanation and no list

### Requirement: A delegate's page states what it can do

A delegate's page SHALL state in plain language what its grant allows, by area: apps
(`deployments:*`) and GitHub (`git:*`), each as read and write, read only, or no access.
It SHALL state that it has no access to the owner's account, and show the grant's scope
names verbatim.

#### Scenario: App Studio

- **WHEN** the owner opens the page of a studio granted `deployments:write git:write`
- **THEN** it shows apps and GitHub as read and write, the account as no access, and
  `deployments:write git:write`

### Requirement: A shared delegate's page warns that others act through it

When the delegate's access list holds people besides the owner, its page SHALL say how
many people it is shared with, that everyone who can open it acts with its access, and
offer to change who it is shared with by opening the Share dialog.

#### Scenario: A studio shared with two people

- **WHEN** the owner opens the page of a studio whose access list holds two people
- **THEN** the page says it is shared with 2 others who act with its access, and
  offers to change who it is shared with

#### Scenario: Not shared

- **WHEN** the studio's access list holds nobody but the owner
- **THEN** the page shows no such warning

### Requirement: A delegate's page lists the apps it can see or control

Under "Apps it can see or control", the page SHALL list the delegate's selection as one
list, each app with its name and address, without saying how it joined. It SHALL say
that apps the delegate builds are added on their own and that the owner's other apps do
not exist for it.

#### Scenario: Built and handed over alike

- **WHEN** a studio built `blog` and the owner added `shop` to it
- **THEN** both are listed the same way, with no mark telling them apart

### Requirement: The owner takes an app back from a delegate

Each listed app SHALL offer Remove, which takes it out of the selection at once and
leaves the row in place, dimmed, with Undo, until the page is left. Undo SHALL add it
back. The page SHALL say that removing an app only takes the delegate's access away and
the app keeps running.

#### Scenario: Remove and undo

- **WHEN** the owner removes `blog` from the studio and then chooses Undo
- **THEN** the studio loses `blog` on its next request after the removal, and regains it
  after Undo

### Requirement: The owner adds an app from a picker

"Add an app" SHALL open a dialog titled "Grant <delegate> access to an app", listing
the owner's live apps that are not the delegate itself and not already in its
selection, searchable by name or address. Continue SHALL be enabled only once one app
is chosen.

#### Scenario: Already selected apps are not offered

- **WHEN** the owner opens the dialog on a studio that can see `blog`
- **THEN** neither `blog` nor the studio itself is listed

#### Scenario: Nothing matches

- **WHEN** the search matches none of the offered apps
- **THEN** the dialog says none of the owner's other apps match, and that apps the
  delegate can already see or control are not listed

### Requirement: Granting states its consequences first

Continue SHALL show what the delegate will be able to do to the chosen app, derived
from its grant, and, when the delegate is shared, that the people it is shared with
will be able to as well. Confirming SHALL add the app to the selection and return to the
delegate's page, which then lists it. Back SHALL return to the picker.

#### Scenario: A target that cannot be granted

- **WHEN** the owner confirms an app whose deletion was requested in the meantime
- **THEN** the dialog stays open and says the app can no longer be added

#### Scenario: Granting an app to a shared studio

- **WHEN** the owner chooses `wedding` for a studio granted `deployments:write` and
  shared with two people
- **THEN** the dialog says the studio will be able to change, stop and delete
  `wedding` and read its secrets and logs, and that the 2 people it is shared with will
  too
- **AND** confirming closes the dialog and the page lists `wedding`

### Requirement: A link can preselect the app to add

Opening a delegate's page with `?add=<name>` SHALL open the add dialog. When the owner
has an app offered by the picker whose name equals `<name>`, ignoring case, it SHALL be
preselected; otherwise the search SHALL hold `<name>` and nothing is selected. Nothing
SHALL be granted without the owner confirming.

#### Scenario: A known app

- **WHEN** the owner opens `/settings/api-access/<studio id>?add=wedding` and owns
  `wedding`
- **THEN** the add dialog opens with `wedding` selected and nothing granted yet

#### Scenario: An unknown name

- **WHEN** the owner opens the page with `?add=nothing-like-it`
- **THEN** the dialog opens with that search and nothing selected

### Requirement: A delegate's page lists the SSH keys it added

The page SHALL list the SSH keys added through the delegate, saying they only grant
access to the apps above and are deleted automatically when the delegate is deleted.
Each SHALL be removable with the same confirmation as on the SSH keys panel.

#### Scenario: The studio's key

- **WHEN** one key was registered through the studio
- **THEN** the page lists that key with a Remove action

### Requirement: A delegate's page ends with how to disconnect it

The page SHALL say that disconnecting the delegate altogether means deleting it from
the dashboard, and offer a way to open the app.

#### Scenario: The page's end

- **WHEN** the owner reads to the end of a studio's page
- **THEN** it says the studio is disconnected by deleting it from the dashboard

### Requirement: A page for anything but a live delegate is not found

The page SHALL show a not-found state, with a way back to the API access section, for a
deployment that does not exist, is not the owner's, is being deleted, or does not act on
the owner's behalf.

#### Scenario: A Nextcloud's id

- **WHEN** the owner opens `/settings/api-access/<nextcloud id>`
- **THEN** the page says there is nothing to show and links back to API access

### Requirement: The section and page are components of their own

The API access section, the delegate page and the add dialog SHALL each be a component
of its own under the components directory, composed by the settings page, not inlined
into it.

#### Scenario: Composition

- **WHEN** the settings page renders API access
- **THEN** the section is supplied by its own component
