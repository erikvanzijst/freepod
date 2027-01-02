# monthly-bills Specification

## Purpose

Turns recorded usage into one bill per account per month: what a bill contains, what pays for it, when it is made, and the emails that go with it.

## Requirements

### Requirement: An account gets one bill per calendar month
The system SHALL make one bill for each calendar month, in UTC, in which an account has priced usage. It SHALL NOT make a second bill for a month, and SHALL NOT change the lines or the amount of a bill it has made. Usage before the configured start of billing SHALL never be billed.

#### Scenario: A month with usage
- **WHEN** January ends and an account's apps have priced usage in January
- **THEN** the account gets one bill for January

#### Scenario: A month without usage
- **WHEN** an account has no priced usage in January
- **THEN** it gets no bill for January

#### Scenario: Two workers at once
- **WHEN** two processes make the same account's January bill at the same time
- **THEN** one bill exists, and the account's credit is taken off once

#### Scenario: Usage from before billing started
- **WHEN** billing starts on January 1 and an account has usage in December and January
- **THEN** its first bill is for January and contains only January's usage

### Requirement: A bill lists each app's cost
A bill SHALL have one line for each app that used something in the month, with the app's name and hostname as they are when the bill is made, and its cost excluding VAT, rounded to whole cents. Stopped and deleted apps SHALL be included. An app's line SHALL stay as it is when the app is renamed or deleted later.

#### Scenario: Deleted app
- **WHEN** an app is deleted on January 10
- **THEN** the January bill has a line with what it used until then

#### Scenario: Renamed after the bill
- **WHEN** an app is renamed after the January bill was made
- **THEN** the January bill still shows its old name

#### Scenario: Rounding
- **WHEN** two apps cost €1.004 and €2.004 in a month
- **THEN** their lines read €1.00 and €2.00, and the bill counts €3.00

### Requirement: Usage is priced by the day
A bill SHALL price each UTC day's usage at the rate in effect when that day starts. Metrics without a rate SHALL be left out.

#### Scenario: A rate changes during the month
- **WHEN** a rate goes up on January 16 at midnight UTC
- **THEN** usage until January 15 is billed at the old rate, and usage from January 16 at the new one

### Requirement: The free allowance pays first
The configured monthly free allowance SHALL pay for the usage of apps whose product it covers, for the account as a whole, up to its amount. What is left of it at the end of the month SHALL NOT carry over. A product SHALL be covered unless it is marked otherwise.

#### Scenario: Within the allowance
- **WHEN** the allowance is €100 and an account's covered apps cost €9.20
- **THEN** the bill has a line "Free allowance" of −€9.20

#### Scenario: Two apps share it
- **WHEN** the allowance is €2 and two covered apps cost €1.50 each
- **THEN** the allowance pays €2.00, not €3.00

#### Scenario: A product it doesn't cover
- **WHEN** only an app of a product that isn't covered has usage
- **THEN** the bill has no "Free allowance" line

### Requirement: Credit pays for what the allowance doesn't
What the allowance doesn't cover SHALL be paid from the account's credit, as far as that goes, for apps of any product. The credit used SHALL be taken off the balance together with making the bill.

#### Scenario: Enough credit
- **WHEN** €4.75 is left after the allowance and the account has €8.85 credit
- **THEN** the bill has a line "Credit" of −€4.75, and the account has €4.10 credit left

### Requirement: What nothing pays for isn't charged
For an account without a payment method, the bill SHALL come to €0. What the allowance and the credit don't cover SHALL be a line "Not charged", and SHALL NOT be owed later.

#### Scenario: Credit runs out
- **WHEN** €3.89 is left after the allowance and the account has €3.85 credit
- **THEN** the bill has the lines "Credit" of −€3.85 and "Not charged" of −€0.04, and comes to €0

### Requirement: Bills wait until the month's usage is complete
The system SHALL make a month's bills only once every configured usage source has recorded that month's last hour, and every build that ran in that month has its usage recorded. It SHALL look for bills to make at least once an hour. A source that has never recorded anything SHALL NOT hold up bills.

#### Scenario: Usual month end
- **WHEN** a month ends and all sources record its last hour soon after
- **THEN** that month's bills are made within two hours of the month's end

#### Scenario: A source is behind
- **WHEN** February starts and disk usage has only been recorded until January 31, 17:00
- **THEN** no January bills are made until disk usage has caught up

#### Scenario: A source stopped in a later month
- **WHEN** January and February are both unbilled, and a source stopped recording in the middle of February
- **THEN** January's bills are made, and February's wait

### Requirement: One failing bill doesn't hold up the others
Each bill SHALL be made on its own. When one fails, the system SHALL log it, go on with the other accounts, and try it again on the next pass.

#### Scenario: One account fails
- **WHEN** making one account's bill fails
- **THEN** the other accounts get their bills, and that account's bill is tried again within an hour

### Requirement: Months that were missed are billed separately
When more than one month of an account is unbilled, the system SHALL make a bill for each, oldest first, each with its own month's allowance.

#### Scenario: Two months behind
- **WHEN** neither January nor February could be billed until March
- **THEN** the account gets a January bill and then a February bill, and the allowance applies to each

### Requirement: The account is emailed when its bill is made
Making a bill SHALL queue an email to the account's owner with the bill's lines and total, what paid for the usage, and that Freepod is free for now. The email SHALL be sent also when nothing is due. It SHALL NOT be sent to an account that no longer has an app, or that was deleted.

#### Scenario: Within the allowance
- **WHEN** a January bill is covered by the allowance
- **THEN** the owner gets "No payment due for January", with a table of the lines and "To pay €0.00"

#### Scenario: All apps deleted
- **WHEN** an account deleted its last app on January 10
- **THEN** it gets a January bill, but no email

### Requirement: The monthly email marks deleted apps
In the monthly email, an app's hostname SHALL be on a line of its own below its name. The name of an app that was deleted before its bill was made SHALL be followed by "(deleted)".

#### Scenario: An app was deleted during the month
- **WHEN** the January bill is made for an account that deleted Matrix on January 20 and still has other apps
- **THEN** the email lists "Matrix (deleted)" with its hostname below it and its cost beside it

### Requirement: The monthly email can be unsubscribed from
The monthly email SHALL carry an unsubscribe link. Unsubscribing SHALL NOT affect the bill itself.

#### Scenario: Unsubscribed
- **WHEN** someone unsubscribed from the monthly email
- **THEN** their bills are still made and shown on Account → Billing, and no email is sent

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

### Requirement: Administrators hear when a month can't be billed
When a month's bills are still missing on the 3rd of the next month, the system SHALL email each administrator once, saying which usage is behind and since when, or that bills failed, and how many accounts are waiting.

#### Scenario: A source is behind
- **WHEN** it is February 3 and database usage is still behind
- **THEN** each administrator gets one email that January can't be billed yet because database usage is behind

#### Scenario: Usage is complete but a bill keeps failing
- **WHEN** it is February 3, all usage is recorded, and one account's January bill still fails
- **THEN** each administrator gets one email that says so

### Requirement: The monthly email mentions apps that are still stopped
When the account has apps that are stopped because its credit is used up, the monthly email SHALL end with a line that names them and says until when they are kept. It SHALL NOT mention apps that start again by themselves.

#### Scenario: Still stopped
- **WHEN** the January bill is made while Immich is stopped and kept until March 3
- **THEN** the email says that Immich is still stopped and kept until March 3

#### Scenario: Starting again
- **WHEN** the January bill is made on February 1, and the only stopped apps start again because of the new allowance
- **THEN** the email doesn't mention them
