## MODIFIED Requirements

### Requirement: The body is rendered as Markdown, without markup

The sender SHALL render the body as CommonMark with GitHub-style tables. A `<br>`, written exactly so, SHALL be a line break, also within a table cell. All other raw HTML in the body SHALL be left out of the email. The sender SHALL NOT render a link or image whose URL scheme is other than `https`, `http` or `mailto`. The heading, subject, action label and reason SHALL be treated as plain text.

#### Scenario: Link in the body

- **WHEN** a body contains `[the app](https://cloud.freepod.app)`
- **THEN** the email shows a link to `https://cloud.freepod.app`

#### Scenario: Table in the body

- **WHEN** a body contains a table with a right-aligned column
- **THEN** the email's HTML shows a table with that column aligned right, and its plain text shows the same rows in lined-up columns

#### Scenario: Line break in a table cell

- **WHEN** a table cell contains `Immich<br>photos.example.com`
- **THEN** the email's HTML shows the two parts on lines of their own in that cell, and its plain text shows them below each other with the columns still lined up

#### Scenario: Escaped line break

- **WHEN** a body contains `\<br\>`
- **THEN** the email shows `<br>` as text

#### Scenario: Raw HTML in the body

- **WHEN** a body contains `<img src=x onerror=alert(1)>`
- **THEN** the email contains no such element

#### Scenario: Script link

- **WHEN** a body contains `[click](javascript:alert(1))`
- **THEN** the email contains no link to that URL

#### Scenario: Markup in the heading

- **WHEN** a heading contains `<b>Hi</b>`
- **THEN** the email shows those characters as text

## ADDED Requirements

### Requirement: Secondary text in a table

Emphasized text (`*text*`) in a table cell SHALL be shown smaller and in gray, and not in italics. Elsewhere in the body, it SHALL be shown in italics.

#### Scenario: A hostname below an app's name

- **WHEN** a table cell contains `Immich<br>*photos.example.com*`
- **THEN** the email shows the hostname below the name, smaller and in gray, and the plain text shows it without asterisks
