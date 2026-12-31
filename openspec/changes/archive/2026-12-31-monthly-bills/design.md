# Design

## Context

See `proposal.md` for why, and `specs/` for what has to be true. This document holds everything else that is needed to build it. The code below was run against a database made with the real migrations.

What is already there:

- **Usage.** `usage_daily` holds each deployment's usage per metric and UTC day. Triggers on `usage_sample` keep it up to date, also for deleted deployments. `usage_rate` holds prices with a start date. `app/services/usage/report.py` prices both when read.
- **Speed.** Pricing a month of one busy account takes seconds from `usage_sample`, and milliseconds from `usage_daily`, even for all accounts together.
- **Usage sources.** `sampler.default_sources` has one source for containers and one each for databases, buckets and volumes, if configured. Each records its hours in order and never skips one. `last_recorded_window` says how far a source got. Builds are recorded separately, by the build worker (`usage/builds.py`), after they finish.
- **Emails.** `notifications.queue` adds a row in the caller's transaction. The notifier renders Markdown, including tables, adds the unsubscribe link to kinds that have one, and skips people who used it. `admin_notices` emails every administrator.
- **Workers.** `db_worker.py` is the model: a loop, a session per step, failures logged, SIGTERM handled, `max_passes` for tests.
- **Payments, plans and subscriptions** are gone. Nothing in the code or the database is left of them, except three Mollie settings in Terraform (D11).

## Goals / Non-Goals

**Goals:**

- One calculation for the bill, the page, the email and the administrators' overview, so that they always agree.
- No state besides bills and credit. What needs doing follows from what is missing in the database, so a crash needs no cleanup.
- Parts 2 and 3 add to this without changing tables or rewriting the calculation.

**Non-Goals** (each comes later, see D12):

- Stopping apps, refusing a new one, warnings, deleting apps, storage limits, a maximum number of apps.
- Payment methods, invoices, VAT, spending limits, and the end of the free period.
- The terms, and costs in the `freepod` client.

## Decisions

### D1. How billing works

A month is a calendar month in UTC. Amounts are integer euro cents, excluding VAT. Three things pay for usage, in this order:

1. **Free allowance**, an amount per month for the account as a whole. It covers the products with `free_allowance` on. What is left at the end of the month is lost.
2. **Credit**, for any app. What is left stays.
3. **Payment method**, charged after the month ends. Nobody has one until part 3. Without one, we don't charge what the first two don't cover.

Everything an account used counts, also by stopped and deleted apps, because we store a stopped app's data.

**The free period.** Freepod is free until it can take payments. Until then the allowance is €100 a month and covers every product, so nearly every bill is paid by the allowance. The page and the emails say "Freepod is free for now. We'll tell you at least 30 days before that changes." Payment methods aren't mentioned anywhere.

### D2. Tables

One migration, after `b6f2d8e4a1c9`, with the tables for all three parts. Adding part 3's columns now costs nothing and saves a migration of `bill` when it holds real bills.

```sql
-- One bill per account per period. Never deleted, and its lines and amounts never
-- change: the EU wants these records for 10 years, also when the account is gone.
CREATE TABLE bill (
    user_id            integer      NOT NULL REFERENCES "user" (id),
    period_end         timestamp    NOT NULL,   -- exclusive: February 1 for January's
    created_at         timestamp    NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
    -- [{"description": "Immich", "hostname": "photos.example.com",
    --   "deployment_id": "...", "net_cents": 850},
    --  {"description": "Free allowance", "hostname": null,
    --   "deployment_id": null, "net_cents": -850}]
    lines              jsonb        NOT NULL,
    net_cents          integer      NOT NULL,   -- the lines added up
    -- Part 3 fills in the rest. Until then: no VAT, no recipient, paid at once.
    vat_percent        numeric(4,2) NOT NULL,
    vat_cents          integer      NOT NULL,
    recipient          jsonb,
    mollie_invoice_id  text,
    mollie_payment_id  text,
    failed_at          timestamp,
    paid_at            timestamp,
    CONSTRAINT pk_bill PRIMARY KEY (user_id, period_end),
    CONSTRAINT uq_bill_mollie_invoice_id UNIQUE (mollie_invoice_id),
    CONSTRAINT uq_bill_mollie_payment_id UNIQUE (mollie_payment_id),
    CONSTRAINT ck_bill_net_cents CHECK (net_cents >= 0),
    CONSTRAINT ck_bill_vat CHECK (vat_percent >= 0 AND vat_cents >= 0),
    CONSTRAINT ck_bill_failed_or_paid CHECK (failed_at IS NULL OR paid_at IS NULL),
    CONSTRAINT ck_bill_recipient CHECK (net_cents = 0 OR recipient IS NOT NULL),
    CONSTRAINT ck_bill_nothing_due_is_paid CHECK (net_cents > 0 OR paid_at IS NOT NULL)
);

-- The balance is the sum of an account's rows, so rows are never changed or deleted.
-- It stands as of the last bill: what is left right now also takes off the usage since.
CREATE TABLE credit (
    user_id       integer    NOT NULL REFERENCES "user" (id),
    created_at    timestamp  NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
    amount_cents  integer    NOT NULL,          -- excluding VAT; below zero when used
    reason        text       NOT NULL,          -- the customer sees this
    CONSTRAINT pk_credit PRIMARY KEY (user_id, created_at),
    CONSTRAINT ck_credit_amount_cents CHECK (amount_cents <> 0)
);

-- No foreign keys, so a row outlives what it mentions; no personal data either.
CREATE TABLE audit_log (
    id             bigint     GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at     timestamp  NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
    user_id        integer,                     -- whose account; NULL = platform-wide
    actor_user_id  integer,                     -- who did it; NULL = the platform
    action         text       NOT NULL,         -- 'credit.granted'
    detail         jsonb      NOT NULL DEFAULT '{}'  -- {"amount_cents": 500}
);
CREATE INDEX ix_audit_log_user ON audit_log (user_id, id);

ALTER TABLE "user"
    ADD COLUMN mollie_customer_id    text,      -- set = has a payment method (part 3)
    ADD COLUMN invoice_recipient     jsonb,     -- part 3
    ADD COLUMN spending_limit_cents  integer,   -- part 3; NULL = the default
    ADD CONSTRAINT ck_user_spending_limit_cents CHECK (spending_limit_cents > 0),
    ADD CONSTRAINT ck_user_mollie_customer_has_recipient
        CHECK (mollie_customer_id IS NULL OR invoice_recipient IS NOT NULL);

ALTER TABLE product
    -- Whether the free allowance covers this product's apps. On for every product
    -- during the free period, new ones included. Part 3 turns it off for all but Custom.
    ADD COLUMN free_allowance      boolean NOT NULL DEFAULT true,
    ADD COLUMN typical_cost_cents  integer,
    ADD CONSTRAINT ck_product_typical_cost_cents CHECK (typical_cost_cents > 0);
```

- The migration also adds the four notification kinds of D9.
- The models go in `app/models/billing.py`. `test_schema_drift` compares them with the migration.
- `audit_log.action` is text in the database and one `StrEnum`, `AuditAction`, in the code, so a new action needs no migration. Part 1 has one: `credit.granted`.
- Which apps the allowance covers is a column and not a setting, because that is what changes at the end of the free period. It isn't in the catalog file either: the reconciler must not turn it back on.
- None of the new columns goes on `UserRead` or `ProductRead`.

*Alternative:* a table with bill lines. Nothing ever looks for a single line, and a bill must not change when an app is renamed, so JSON fits better.

### D3. One calculation

A query returns what each app cost per unbilled month. A plain function turns one month into lines. Everything else uses these two.

```sql
-- OPEN_USAGE: :billing_start, :until (exclusive), :user_id (NULL = every account)
WITH rate AS (
    SELECT metric_id, unit_price, per_quantity, effective_from,
           lead(effective_from, 1, 'infinity') OVER (
               PARTITION BY metric_id ORDER BY effective_from
           ) AS effective_to
    FROM usage_rate
),
account AS MATERIALIZED (
    SELECT a.id AS user_id, greatest(:billing_start, max(b.period_end)) AS open_from
    FROM "user" a
    LEFT JOIN bill b ON b.user_id = a.id
    WHERE CAST(:user_id AS integer) IS NULL OR a.id = :user_id
    GROUP BY a.id
)
SELECT d.user_id,
       date_trunc('month', u.window_start) AS month,
       d.id AS deployment_id,
       d.display_name AS name,
       d.hostname,
       p.free_allowance,
       round(sum(u.value * r.unit_price / r.per_quantity) * 100)::integer AS cents
FROM usage_daily u
JOIN rate r ON r.metric_id = u.metric_id
    AND r.effective_from <= u.window_start AND u.window_start < r.effective_to
JOIN deployment d ON d.id = u.deployment_id
JOIN account ON account.user_id = d.user_id AND u.window_start >= account.open_from
JOIN product_template_version t ON t.id = d.desired_template_id
JOIN product p ON p.id = t.product_id
WHERE u.window_start < :until
GROUP BY d.user_id, month, d.id, p.free_allowance
ORDER BY d.user_id, month, cents DESC, name
```

```python
FREE_ALLOWANCE, CREDIT, CARRIED_OVER = "Free allowance", "Credit", "Carried over"
MOVED, NOT_CHARGED = "Moved to next month", "Not charged"
MIN_BILL_CENTS = 500


def bill_lines(apps, *, balance, paying, allowance_cents) -> list[BillLine]:
    """One month's lines: what the apps cost, then what pays for it."""
    covered = min(sum(a.cents for a in apps if a.free_allowance), allowance_cents)
    uncovered = sum(a.cents for a in apps) - covered
    owed = uncovered - balance
    rest = {
        FREE_ALLOWANCE: -covered,
        CREDIT: -min(uncovered, balance) if balance > 0 else 0,
        CARRIED_OVER: -min(balance, 0),
        MOVED: -owed if paying and 0 < owed < MIN_BILL_CENTS else 0,
        NOT_CHARGED: -owed if not paying and owed > 0 else 0,
    }
    return [BillLine(a.name, a.hostname, a.deployment_id, a.cents) for a in apps] + [
        BillLine(description, None, None, cents) for description, cents in rest.items() if cents
    ]


def credit_change(lines) -> int:
    """What a bill with these lines adds to the balance."""
    return sum(
        line.net_cents
        for line in lines
        if line.deployment_id is None and line.description in (CREDIT, CARRIED_OVER, MOVED)
    )
```

`paying` is whether `mollie_customer_id` is set. Nobody pays yet, so "Carried over" and "Moved to next month" can't occur until part 3. They are here because leaving them out would make part 3 change the calculation. Expected results, in cents, for the function's unit test:

| Apps (covered by the allowance?) | Balance | Paying | Allowance | Lines after the apps | New balance |
|---|---|---|---|---|---|
| 302 (no), 87 (no), 72 (yes) | 385 | no | 200 | Free allowance −72, Credit −385, Not charged −4 | 0 |
| 350 (yes) | 0 | no | 200 | Free allowance −200, Not charged −150 | 0 |
| 210 (no), 90 (yes) | 1000 | yes | 200 | Free allowance −90, Credit −210 | 790 |
| 210 (no), 90 (yes) | 0 | yes | 200 | Free allowance −90, Moved −210 | −210 |
| 210 (no), 90 (yes) | 150 | yes | 200 | Free allowance −90, Credit −150, Moved −60 | −60 |
| 210 (no), 90 (yes) | −300 | yes | 200 | Free allowance −90, Carried over +300; comes to 510 | 0 |

- **Rounding** is per app per month, before anything is added up. So an account within the allowance comes to exactly zero, and a bill always adds up.
- **Where an account's open period starts** is worked out once per account, before the join. Looking it up for every row makes the query for all accounts slow after a few years.
- **An app that cost less than half a cent** keeps its line, at €0.00.
- **Daily totals** price a day at the rate in effect when it starts. Rates are only added by migrations, and all start at midnight. A new test checks that on the migrated database, because a rate that starts during a day would be applied a day late.
- **This month so far** goes through the unbilled months in order and carries the balance along, but only shows the current month. That matters in the first hours of a month, when the previous one isn't billed yet:

```python
def preview(months, *, this_month, balance, paying, allowance_cents):
    for month in sorted(m for m in months if m < this_month):
        balance += credit_change(bill_lines(months[month], balance=balance, ...))
    lines = bill_lines(months.get(this_month, []), balance=balance, ...)
    # allowance left = allowance_cents + the "Free allowance" line
    # credit left    = max(balance, 0) + the "Credit" line
```

*Alternative:* the whole calculation in SQL. It works, but is harder to read and test, and the preview above would need a recursive query.

### D4. Making the bills

```python
def bills_to_make(session, *, now) -> list[BillKey]:
    """Each account's oldest unbilled month, if all of that month's usage is in."""

def make_bill(session, *, bill: BillKey) -> None:
    """Make one bill, take off the credit it uses, and queue its email."""
```

`bills_to_make` runs `OPEN_USAGE` up to the 1st of this month and takes each account's oldest month. It returns the ones whose month is complete, so a source that stopped in February doesn't hold up January's bills. Accounts that missed several months therefore catch up one month per pass, and each month gets its own allowance and its own bill.

`make_bill` is one transaction:

1. Lock the account's row: `with_for_update(key_share=True)`, so that inserts that refer to the account don't wait. The API locks it too when it changes credit.
2. Run `OPEN_USAGE` for the account up to `period_end`. Stop if there is nothing: another process made the bill.
3. Calculate the lines. If they come to more than zero, raise: only part 3 can charge.
4. Insert the bill, with `vat_percent` and `vat_cents` 0 and `paid_at` now.
5. If `credit_change` isn't zero, add a credit row with the reason "Bill for January 2027".
6. Queue the email (D9), if the account isn't deleted and has an app that isn't deleted.
7. Commit.

**Is all usage in?** A new function in `usage/sampler.py` tells which sources are behind, and up to when they recorded:

- A configured source is behind for a month if its last recorded window starts before that month's last hour. One that has never recorded anything isn't: there is nothing to wait for. It needs the sources' names and `position_metrics`, not their clients, so split that off from `default_sources`.
- Builds are behind while there is a build that started before the end of the month, has a `job_id` and no `usage_recorded_at`.

Usage that is recorded after the bill was made is never charged: the next bill starts at the previous one's `period_end`.

*Alternative:* always bill "last month" and nothing older. After a longer outage that puts two months on one bill, with one month's name on it.

### D5. The worker

`app/billing_worker.py`, built like `db_worker.py`, runs one pass when it starts and then one every hour at 20 past. By then the usage worker, which waits 5 minutes and looks every 10, has recorded the previous hour.

```python
for bill in billing.bills_to_make(session, now=now):
    billing.make_bill(session, bill=bill)          # a failure is logged and skipped
billing.report_month(session, now=now)             # D9: the two emails to administrators
```

Each item has a session of its own. There is no retry logic: whatever is still missing is found again on the next pass. Two workers at once do no harm because of the lock and the primary key, but we run one.

`caelus billing-worker` has `--once`. Like `usage-worker`, it doesn't check the variable keyring, and the deployment gets no `caelus-var-keys`.

### D6. Settings

In `app/config.py`:

| Setting | Default | Prod for now | Dev |
|---|---|---|---|
| `free_allowance_cents` | 200 | 10000 | default |
| `starting_credit_cents` | 1000 | 0 | default |
| `billing_start` (a date, the 1st of a month) | 2027-01-01 | default | 2026-12-01 |

The defaults are the values for when Freepod isn't free anymore. Prod overrides them until then, in one map in `tf/app/caelus/configmap.tf` that part 3 removes.

Dev runs the real values, to try out what prod doesn't do yet. After the migration, turn the allowance off there for everything but Custom:

```sql
UPDATE product SET free_allowance = false WHERE slug IS DISTINCT FROM 'custom';
```

Dev also starts in December, so that its first bills are made as soon as December is complete, instead of a month later. The worker makes them in its first pass, right when it starts. So the update above has to come before that: deploy before December ends, or run the migration and the update before the worker first starts.

### D7. Credit

- **Starting credit** is added wherever an account is created: `deps._resolve_user` (first sign-in) and `users.create_user`. Both call `billing.add_starting_credit(session, user_id=...)` after the flush and before their commit. The reason is "Starting credit". Existing accounts get theirs in part 3, when the free period ends.
- **`grant_credit`** locks the account, adds the row, writes the audit log (`{"amount_cents": 500}`, with the administrator as actor), queues the email and commits. The reason isn't in the audit log, because someone typed it.
- **Only positive amounts.** A wrong grant is corrected with an opposite row in the database. That's rare enough not to build something for.

### D8. The service, the API and the command line

All logic is in `app/services/billing.py`. The worker, the API and the CLI call it and decide nothing themselves. Functions take the session first and keywords after it, and have a one-line docstring.

```python
def bills_to_make(session, *, now) -> list[BillKey]
def make_bill(session, *, bill: BillKey) -> None
def report_month(session, *, now) -> None
def read_billing(session, *, user_id) -> BillingRead
def list_bills(session, *, user_id) -> list[BillRead]
def billing_overview(session) -> BillingOverview
def add_starting_credit(session, *, user_id) -> None        # doesn't commit
def grant_credit(session, *, user_id, cents, reason, actor_user_id) -> CreditRead
```

```python
@dataclass(frozen=True)
class BillKey:
    user_id: int
    period_end: datetime

class BillLine(SQLModel):               # one entry of bill.lines
    description: str                    # the app's name, or e.g. "Free allowance"
    hostname: str | None                # only for an app
    deployment_id: UUID | None          # only for an app
    net_cents: int

class BillingRead(SQLModel):            # GET /users/{id}/billing
    month_start: datetime
    month_end: datetime
    lines: list[BillLine]
    net_cents: int
    allowance_cents: int                # per month
    allowance_left_cents: int
    allowance_covers_all: bool          # no product but Custom has it off
    credit_left_cents: int
    recorded_through: datetime | None

class BillRead(SQLModel):               # GET /users/{id}/bills
    period_end: datetime
    lines: list[BillLine]
    net_cents: int

class CreditGrant(SQLModel):            # POST /users/{id}/credit
    amount_cents: int                   # > 0
    reason: str                         # trimmed, 1 to 200 characters

class CreditRead(SQLModel):
    credit_left_cents: int

class SourceBehind(SQLModel):
    usage: str                          # "database usage"
    recorded_through: datetime | None   # None for builds

class MonthTotals(SQLModel):
    period_end: datetime
    bills: int
    missing: int
    behind: list[SourceBehind]
    used_cents: int
    allowance_cents: int
    credit_cents: int
    not_charged_cents: int
    not_charged_accounts: int

class AccountBilling(SQLModel):
    user_id: int
    email: str
    running: int
    stopped: int
    used_cents: int                     # this month
    credit_left_cents: int

class BillingOverview(SQLModel):        # GET /billing
    month_start: datetime
    last_month: MonthTotals | None      # None until a month has closed since billing_start
    accounts: list[AccountBilling]
```

| Route | Who | Scope | `caelus` |
|---|---|---|---|
| `GET /users/{user_id}/billing` | `require_self` | `ACCOUNT_READ` | `get-billing USER_ID` |
| `GET /users/{user_id}/bills` | `require_self` | `ACCOUNT_READ` | `list-bills USER_ID` |
| `POST /users/{user_id}/credit` | `require_admin` | `ADMINISTRATION` | `grant-credit USER_ID --amount-cents --reason` |
| `GET /billing` | `require_admin` | `ADMINISTRATION` | `get-billing-overview` |

- Routes go in `app/api/billing.py`, documented like those in `app/api/usage.py`. `tests/test_route_scopes.py` lists each with its scope.
- `billing_overview` runs `OPEN_USAGE` once for all accounts, never once per account. The month's totals come from its bills' lines, where lines without a `deployment_id` are told apart by their description.
- One row per account is fine here, as in Admin → Users. The rule that no dimension may grow with the customer base is about usage reports, which also hold a period.

### D9. Emails

| Kind | To | Unsubscribe | Dedupe key |
|---|---|---|---|
| `bill.nothing_due` | the account | yes: "at the end of each month, when there's nothing to pay" | the period, `2027-01` |
| `credit.granted` | the account | no | none |
| `admin.billing_summary` | administrators | no | the period |
| `admin.billing_delayed` | administrators | no | the period |

The reason lines are "You received this email because you have a Freepod account." and the administrators' existing one. Names, hostnames and the reason for credit go through `md`. Amounts read €1,234.50, and below zero −€1.25, with a real minus sign. Links only work over https, so leave the button out elsewhere, as `admin_notices` does.

**`bill.nothing_due`**

> Subject: No payment due for January
> Heading: No payment due: this month's on us
> Button: View your bill → `/settings/billing`
>
> Your free allowance covers everything you used in January.
>
> | January 2027 | Amount |
> |---|--:|
> | Immich<br>*immich-alex.freepod.app* | €6.10 |
> | Booking API (deleted)<br>*booking-alex.freepod.app* | €1.25 |
> | Free allowance | −€7.35 |
> | **To pay** | **€0.00** |
>
> Freepod is free for now. We'll tell you at least 30 days before that changes.

The heading and the first sentence depend on the lines:

| Lines | First sentence |
|---|---|
| Free allowance | Your free allowance covers everything you used in January. |
| Credit | Your credit covers everything you used in January. |
| Both | Your free allowance and your credit cover everything you used in January. |
| One or both, and Not charged | Your free allowance and your credit cover all but €0.20 of what you used in January. We don't charge you for the rest. (With only one of the two, name just that one.) |
| Neither | We don't charge you for what you used in January. |

If there is a Credit line and no Not charged line, the heading is "No payment due: covered by your credit, €4.10 left", with the balance right after this bill. An app without a hostname is listed by name only. "(deleted)" follows the name of an app that is deleted when the bill is made.

The hostname is on a line of its own, so that long names fit on a phone. In Markdown, a newline ends a table row, so a line break in a cell is written as `<br>`. The notifier leaves out all HTML, so it has to learn this one tag, exactly as written; everything else stays out, and `md` escapes a `<br>` in an app's name. In the plain text, `plainTable` then has to line up cells of several lines. The hostname is smaller and gray, so that names and amounts stand out and "To pay" stays the only bold line. Markdown has no font sizes, so the notifier shows `*text*` in a table cell that way instead of in italics: 13 px and `#6B7488`, like the table's header. Outside tables, it stays italic. Table cells align at the top, and right-aligned ones don't wrap, or an amount breaks after its minus sign.

That is a new version of the daemons image, and the notifier has to run it before the first such email: an older one drops the `<br>` and glues the name to the hostname.

**`credit.granted`**

> Subject: You've received €5.00 credit
> Button: View your credit → `/settings/billing`
>
> We've added **€5.00** credit to your account:
>
> \> Sorry for the outage on December 3
>
> You now have **€9.10** credit. It covers any app, and what you don't use carries over to the next month.

**`admin.billing_summary`**, once no bill of the last closed month is missing and it has at least one:

> Subject: January is billed: 21 bills
> Heading: January is billed
> Button: View billing → `/admin/billing`
>
> All bills for January have been made.
>
> - **Used:** €108.50
> - **Free allowance:** €105.40
> - **Credit:** €0.00
> - **Not charged:** €3.10, for 4 accounts

**`admin.billing_delayed`**, from the 3rd on, while a bill of the last closed month is missing:

> Subject: January can't be billed yet: disk usage is behind
> Heading: January can't be billed yet
> Button: View usage → `/admin/usage`
>
> Not all of January's usage has been recorded, so no bills have been made. Billing tries again every hour.
>
> - **Behind:** disk usage
> - **Recorded up to:** January 31, 2027, 17:00 UTC
> - **Accounts waiting:** 45

When all usage is in but bills fail, the subject ends in ": 2 bills failed" and the text is "All of January's usage has been recorded, but some bills couldn't be made. Billing tries again every hour, and the worker's log says why." with only the last item.

- The sources are called "CPU and memory usage", "database usage", "object storage usage", "disk usage" and "build usage". With several behind, name them all and give the earliest time. Builds have no such time, so leave it out when only they are behind.
- `report_month` does nothing for a month before `billing_start`, and queues nothing if an email with that kind and key exists. Relying on the dedupe key alone would send last month's summary to an administrator who is added later.
- `_notify_admins` gets an optional `dedupe_key`, and its `actor_id` becomes optional.

### D10. Screens

The pages use the look of the existing Account and Admin pages, with corners of 10 to 12 px. Everything goes in components of its own under `ui/src/components/billing/`. Amounts always have two decimals (`utils/money.ts`, for cents): `formatEuro` shows small amounts with three or four.

`useBilling(userId)` is one query, shared by the Billing page, the dashboard rows and the install dialog.

**Account → Billing** (`/settings/billing`, after API access and before Usage, icon `ReceiptLongOutlined`). Two columns, `1fr 360px`, and one on a narrow screen.

Left, a card "January so far", with a link "Usage per day" to `/settings/usage`:

```
Immich  immich-alex.freepod.app            €3.02
Nextcloud  nextcloud-alex.freepod.app      €0.87
Free allowance                            −€3.89
────────────────────────────────────────────────
To pay so far                              €0.00
Updated every hour.
```

- The app's name links to `/?search=<hostname>`, which shows that app on the dashboard, if the account still has the app. Otherwise there is no link, and "(deleted)" follows the name in a fainter color, here and on past bills. That needs the account's list of apps: while it loads, or if it fails, names have neither. The hostname is in a fainter color, and so are lines below zero.
- With a "Not charged" line: "We don't charge you for what your allowance and credit don't cover."
- Without lines: "Your apps haven't used anything yet this month."

Below it, a card "Bills". Each row has the month ("January 2027"), "Nothing to pay", the amount and an arrow. It opens in place, one at a time, with the same list of lines and "To pay". The month is that of the last moment before `period_end`. Without bills: "Your first bill comes on February 1. We email it to you, also when there's nothing to pay."

Right, a card "Free allowance":

```
This month                          €95.39 left
€100.00 every month, for all your apps. The next is on February 1.

Freepod is free for now. We'll tell you at least 30 days before that changes.
```

If `allowance_covers_all` is false, it says "for the apps you build yourself". "Custom" is the name of a product that people rarely see, so no page or email uses it: these are "the apps you build yourself", and the others "apps from the catalog". That includes apps made with App Studio. If the account has credit left or a Credit line this month, the card is called "Allowance and credit" and the rows "Free allowance" and "Credit". Under Credit: "For any app. What you don't use stays yours next month."

**Account → Usage.** The description becomes: "What your apps used, and what it costs. Measured hourly; times are UTC and amounts exclude VAT. Your free allowance and credit aren't taken off here. See Billing for what you pay."

**An app's row.** On the right, above the version: "€0.58 this month". In the details, "Cost this month" after the address. An app without a line has cost €0.00. If the query fails, both are left out.

**Add an app.** `AppOffer` becomes the card from the spec: "About €1/mo" in the primary color, then the features, then one sentence. "That's a typical month." is left out when there is no typical cost.

| Case | Sentence |
|---|---|
| `free_allowance` | That's a typical month. Freepod is free for now: your allowance of €100.00 a month pays for it. |
| Credit left | That's a typical month. Your credit of €9.58 pays for it. |
| Neither | That's a typical month. Freepod is free for now, so you don't pay for it. |

**The public pages.** The app catalog (also in "Add an app"), an app's page and the pricing section of the home page show the typical cost where they said "Free": "about €7/mo", or "Billed by usage" without an estimate. They don't say that Freepod is free for now, so that nobody is surprised once we charge. `GET /api/products` carries `typical_cost_cents` for this. The pricing section's heading becomes "Pay for what your apps use."

**The side menu** of the Account and Admin pages starts collapsed below the `md` breakpoint, and open above it, as now. Open, it leaves too little room on a phone, and the monthly email sends people to Billing. People can still open it.

**Admin → Billing** (`/admin/billing`, between Users and Usage, loaded lazily like the other panels):

- If bills are missing, a notice: "January can't be billed yet: database usage is behind, recorded up to January 31, 17:00 UTC. 20 accounts are waiting." If nothing is behind: "20 bills for January are still to be made."
- "Bills for January": the number of bills, and the amounts used, paid by the free allowance, paid by credit and not charged, the last with its number of accounts.
- "Accounts": a DataGrid like `UsersPanel`'s with a search by email. Columns: Account, Apps ("1 running, 2 stopped"), "Used in February", Credit, and a "Grant credit" button. The highest usage comes first.
- The dialog "Grant credit to noor@example.com": "They now have €4.10, and get an email about the new credit." Amount in euros ("Excluding VAT"), Reason ("The customer sees this"), Cancel and "Grant €5.00". The button is off while the form is incomplete or being sent.

### D11. Catalog, docs and infrastructure

**Typical cost.** `ProductBlock` gets `typical_cost_cents: int | None`, greater than 0. The reconciler writes it, `document_from_product` keeps it, and `catalog.schema.json` is regenerated. `ProductListingRead` gets it together with `free_allowance`, because the install dialog already reads the listing. First values, in whole euros: what a running app was measured to use in a month, plus €1, because most apps see little use so far. Vaultwarden gets nothing extra, as it stays small. Nextcloud and Immich get 10 GB of files instead, which also comes to €1.

| €1 | €2 | €3 | €4 | €5 | €6 | €7 |
|---|---|---|---|---|---|---|
| Vaultwarden | Matrix | Nextcloud, Mattermost | App Studio, Docmost, Hermes | PhotoPrism | Discourse | Immich |

BookStack, Lemmy and OpenProject have run too little to tell, so they get none for now. Custom never gets one: it depends on what people deploy.

**Docs**, in American English and only about how it works now:

- `ui/docs/apps/billing.md`: apps are billed by what they use; the free allowance pays for it, now €100 a month for all apps; credit; **Account → Billing** and the monthly email. "Running an app from the catalog is free" goes.
- `ui/docs/developers/usage-and-billing.md`: the same allowance, and links to Billing.
- `AGENTS.md`: five worker processes, a Billing entry with links to the new specs, and "nothing is billed" goes.

**Terraform.** `billing-worker.tf` is a copy of `usage-worker.tf` with the new name and command. `scripts/rollout.sh` gets `caelus-billing-worker`, or it silently keeps running an old image.

**The leftover Mollie settings.** `configmap.tf` still sets `CAELUS_MOLLIE_API_KEY`, `CAELUS_MOLLIE_REDIRECT_URL` and `CAELUS_MOLLIE_WEBHOOK_BASE_URL` in both environments, though nothing reads them. In part 3, a Mollie key is what opens payments. A key that is still set by then would open them on prod by accident. So remove all three and the `mollie_api_key` variable now; part 3 adds back what it needs, on dev first. The key itself stays in the untracked `secrets.auto.tfvars`, where one value serves both environments, and OpenTofu will warn that nothing declares it. So part 3 needs a variable with a value per environment, under another name, or prod gets the key again.

### D12. What parts 2 and 3 connect to

So that nothing here has to be redone:

- **Part 2** decides hourly what may run, with the same `OPEN_USAGE`, allowance and balance as `billing_overview`. It adds steps to the worker's pass. `grant_credit` then also starts apps again right away. Accounts from before the starting credit have none. Give them some before this reaches dev, or their catalog apps stop on the first check.
- **Part 3** adds a payment method, which makes `paying` true. A bill can then come to more than zero: step 3 of `make_bill` determines VAT and copies the recipient, and a new step in the worker sends and charges it. It also makes the free-period sentence depend on whether payments are open, and puts the invoice figures in `admin.billing_summary`.
- **Adding a payment method** closes the open period at that moment, not at the end of a month. `usage_daily` can't split a day, so part 3 has to read `usage_sample` for that one day.
- **Ending the free period** gives existing accounts the starting credit, turns `free_allowance` off for all but Custom, and removes prod's overrides, right after the last free month is billed.

## Risks / Trade-offs

- **[The first emails go to everyone with an app at once]** → Dev makes real December bills first, so we see the email, the page and the numbers there. The kind can be unsubscribed from.
- **[A source that stops recording holds up all bills]** → That's on purpose: a bill can't be corrected afterwards. Administrators hear on the 3rd, and nobody waits for a €0 bill. A source with nothing left to measure, such as the last bucket being deleted, looks the same. Then it needs its namespace setting cleared.
- **[A source falls behind after a bill was made]** → Can't happen: each records its hours in order, and the bill waited for the last one.
- **[Attributing usage to a deployment afterwards]** → It is billed if that account's month wasn't yet, and is free otherwise.
- **[Bills use `usage_daily`, not the samples]** → The triggers and their tests keep the two equal. A test here compares a bill with the usage report for the same month.
- **[`opaque-user-ids` turns `user.id` into text]** → `bill.user_id`, `credit.user_id`, `audit_log.user_id` and `audit_log.actor_user_id` are integers here. If that change lands first, use its type. If it lands second, its migration converts these four as well, and its statement that only three columns refer to a user no longer holds.

## Migration Plan

The migration only adds, so the old code runs on the new schema.

1. **Dev:** build images from the branch with an explicit tag, apply Terraform on the dev workspace, and turn the allowance off for all but Custom before the worker's first bills (D6). Until the merge, dev has a migration that master doesn't know, so pods that go back to `:latest` won't start.
2. **Merge.** CI publishes the `:master` images.
3. **Prod:** one Terraform apply, after CI is done. It changes the config map, which restarts the API and all workers, and each then pulls the new image. It also starts the billing worker. Then restart `caelus-ui`, the only one that doesn't read the config map. `rollout.sh` would restart everything a second time. The free-period settings have to be in this same apply, or new accounts get €10 credit.
4. **Check** that Account → Billing shows this month's usage, and that the worker logs a pass without errors. The first bills are made on the 1st.

**Rolling back:** run the previous image and scale the billing worker to zero. The tables can stay.

## Open Questions

- The default allowance (€2) and starting credit (€10) aren't final. They only apply on dev for now, and are settings.
