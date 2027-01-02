# Design

## Context

See `proposal.md` for why, and `specs/` for what has to be true. This document holds everything else that is needed to build it. What it says about stopping and starting a failed app was tried on the dev cluster.

What is already there:

- **What is left.** `billing._account_preview` gives an account's allowance and credit left now, after the months that aren't billed yet (`openspec/changes/archive/2026-12-31-monthly-bills`). One account takes about 10 ms, 50 at most.
- **Stopping and starting.** `power.py` records a row in `deployment_power` with a reason and queues a reconcile. The reason `payment` is already accepted by the database, refused by `start_deployment` (`not_startable`), and understood by the dashboard and released clients. Nothing records it yet. `begin_maintenance` and `end_maintenance` are the model for a stop that only the platform lifts.
- **A failed stop or start.** The reconciler points the desired power back at the applied one and sets the app's status to `error`. Nothing retries it.
- **Emails** are queued in the caller's transaction with `notifications.queue`. With a dedupe key, a second one of the same kind and key for the same person is dropped, for good: sent emails stay in the table.
- **The worker** makes a pass every hour at 20 past, when the last hour's usage is in.

## Goals / Non-Goals

**Goals:**

- One rule for what may run, used by the worker, the API, the dashboard and the emails.
- No new state. What to do follows from the usage, the credit and the power rows, so a crash needs no cleanup and a change of settings needs no migration.
- Nobody is stopped without being told, and nobody is told twice.

**Non-Goals:**

- Payment methods, spending limits and unpaid bills. No page or email mentions a payment method. Part 3 adds them, see D12.
- Stopping anything more often than hourly. An account can go over by what it uses in two hours.
- Dropping the four unused columns of `deployment_database`. The code that still runs during a rollout reads them, so that takes two releases.

## Decisions

### D1. What may run

```python
Runs = Literal["all", "covered", "none"]

@dataclass(frozen=True)
class Preview:
    ...
    runs: Runs          # all apps, those the allowance covers, or none

def may_run(runs: Runs, *, covered: bool) -> bool:
    return runs == "all" or (runs == "covered" and covered)
```

`preview()` sets `runs`: `all` if the account is paying or has credit left, else `covered` if there is allowance left, else `none`. An app is covered if `product.free_allowance` is on. The names of the products never matter.

- "Left" is in whole cents, as shown on the page. €0.00 left is used up.
- An app that is stopped still uses storage. So an account that hit the allowance stays at zero until the 1st.
- On the 1st at 00:20 the new month has no usage yet. The allowance is whole again, also when last month's bill isn't made.

### D2. The worker

After the bills and `report_month`:

```python
for user_id in billing.accounts_with_apps(session):
    billing.enforce(session, user_id=user_id, now=now)
```

Each account has a session and a transaction of its own, and one that fails is logged and skipped, like a bill. `PassResult` and the log line get `stopped`, `started` and `accounts_failed`.

`enforce` locks the account (`_lock_account`), and then, in one transaction:

1. computes the preview;
2. holds the apps that may not run, and releases the held ones that may (D3);
3. queues the emails that go with it (D7).

It is simple on purpose: it does this for every account with an app, every hour, instead of first working out who needs it. Doing it again changes nothing. What is left takes about 10 ms per account to work out.

Accounts that were deleted but still have apps are treated like any other, except that nothing is emailed to them, as with bills.

`enforce` returns what it stopped and announced, and which apps failed to stop or start (D3). After the last account, the pass queues one email to the administrators about all of it, in a transaction of its own. If the worker dies before that, the email is lost and the log still has it. Keeping track of it would take a table.

`grant_credit` does the releasing part of step 2 before it commits, and puts the names in its own email.

*Alternative:* let `enforce` run on every read of the dashboard. It would stop apps a little sooner, and make a read change things.

### D3. Holding and releasing an app

In `power.py`, without committing, for a deployment that the caller locked with `locked_deployment`:

```python
def hold(session, deployment) -> None:
    """Stop a deployment that nothing pays for, until `release`."""

def release(session, deployment) -> str:
    """Put back the power its owner last chose, and return it."""
```

| | Holds | Releases |
|---|---|---|
| `deleted_at` | not set | not set |
| Status | `ready`, or `error` with an applied release | the same |
| Desired power | anything but `maintenance`, and not already held | `stopped` for `payment` |
| Open reconcile | no | no |
| Failed in the same direction less than a day ago, and still in `error` | no | no |

Everything else waits for a later pass. **Already held** means that the desired power is a stop for `payment` and no power row of the app is newer.

- **An app that its owner had stopped** is held too. Otherwise it could be started, and it would never get a date (D4). Helm runs, but no pod changes. What its owner chose can't be changed while it is held: `stop` answers as it does for any stopped app, and changes nothing.
- **What the owner last chose** is the state of the newest row with reason `manual` that ended without an error, or `running`. Releasing records it with reason `manual` and no actor. The emails use it too: an app counts as stopped by its owner if this is `stopped`. Share the query with `_power_before_maintenance`, which looks for any reason but `maintenance`, so that ending maintenance restores a hold.
- **An app whose last deploy failed** still runs its previous version, and the owner can't stop it. Skipping it would let anyone keep an app for free by deploying something broken. A release that failed is never applied again, so this takes a new one.
- **So when the desired release isn't the applied one**, `hold` and `release` also call a new helper in `deployments.py`. Otherwise a power row and a reconcile are enough, also in `error`.

  ```python
  def repeat_release(session, deployment) -> None:
      """Make a new release like the desired one, to apply it again."""
  ```

  It copies the template, the values and the build of the desired release, takes the next number, snapshots the vars, and moves the deployment to it the way `update_deployment` does (`provisioning`, the next generation, no last error). It doesn't validate anything again, because the values were accepted before, and a hostname that no longer resolves must not keep an app running. It doesn't commit and doesn't queue a reconcile: the power row does that, and one reconcile applies both.
- **A stop or start that fails** leaves the app in `error`, with its desired power back at the applied one. It is tried again after a day, or at the next pass once the app is `ready` again, which means that its owner deployed something that works. Each try can take five minutes and can add a release, so not every hour.
- **When a start fails and the app may no longer run**, the failed row is newer than the hold, so the app isn't "already held" and is held again: a new row, a new date and an email.
- **Repeats are not announced**, to owners or administrators. A hold or release is a repeat if the app's newest row before it has the same state and reason, and failed less than two days ago. Two days, because it is tried again after one.
- **Failures for the administrators:** the apps whose newest power row is a hold or a release that failed in the last hour, and wasn't a repeat.
- **Two at once.** Lock the account first and then the deployments, never the other way around. If a request queued a reconcile in between, `enqueue_job` raises, the account's transaction is rolled back, and the next pass does it.

Tried on dev, with a new release through `update_deployment`: an app whose deploy had failed stopped within 15 seconds and became `ready`, and the failed release kept its outcome. Starting it while it was still broken failed after five minutes, and left the hold as it was. After a deploy that worked, it was `ready` and still stopped, and then started.

### D4. Until when an app is kept

```python
KEEP_DAYS = 60
REMIND_DAYS = (30, 7, 1)
```

A held app has one of three dates. All are derived from when its desired power row was recorded, never from today, and are days in UTC:

- **covered by the allowance:** it starts again on the 1st of the month after that;
- **covered, and its owner had stopped it:** they can start it again from that same day. It doesn't start by itself;
- **otherwise:** it is kept until the 60th day after that. Stopped on January 2, whatever the time, it is kept until March 3 and past its date from March 4, 00:00 UTC.

`DeploymentPowerRead` gets them as optional fields of type `date`: `starts_again_at`, `can_start_at` and `kept_until`. `DeploymentORM.power` sets the first and the last from rows that a listing already loads. What the owner chose needs an older row, so `power.correct_dates` sets the second for a whole listing at once, with the query that `release` uses.

- A hold that is lifted and comes back is a new row, so the 60 days start again.
- A start that fails leaves the old row in place, and with it the date, for as long as the app may run.
- From the 1st until the app has started, `starts_again_at` is today or earlier. Every text then says that it starts again soon.
- Maintenance ends with a new row as well. That gives the owner extra time, which is fine.

"Your data is safe" is said up to and including `kept_until`. After it, it's "We kept it until March 3, 2027, and it can now be deleted."

The overview lists the apps that are past `kept_until` and still may not run, from `billing_overview`, as `past_date`:

```python
class PastDateApp(SQLModel):
    deployment_id: UUID
    user_id: int
    email: str
    name: str
    hostname: str | None
    stopped_at: datetime
    kept_until: date
    stored_bytes: int               # the sizes in deployment_storage added up
    reminded_at: datetime | None    # when its owner was last reminded of this date
```

`reminded_at` is the newest `sent_at` of the owner's `data.deletion_warning` whose dedupe key starts with this app's `kept_until`.

They are deleted with the existing `DELETE /api/users/{user_id}/deployments/{deployment_id}` or `caelus delete-deployment`. `delete_deployment` gets `actor_user_id`, and when that isn't the owner:

- it writes `AuditAction.APP_DELETED = "app.deleted"` with `{"deployment_id": …}`;
- it queues `data.deleted` if the app was past its date.

### D5. The number of apps

A setting in `app/config.py`, next to the allowance:

```python
# The most apps an account without a payment method can have.
free_max_apps: PositiveInt = 3
```

Terraform sets `CAELUS_FREE_MAX_APPS = "50"` in `tf/app/caelus/configmap.tf`, outside `billing_settings`, because it is the same on dev and prod.

`billing.max_apps(user)` returns it, or None for a paying account. Count deployments without `deleted_at`.

Tests that add more than three apps to one account need a higher value.

### D6. Adding an app

`create_deployment` calls this after `require_current_tos`:

```python
def require_can_add(session, *, user: UserORM, product: ProductORM) -> None:
    """Refuse a new app that nothing would pay for, or one too many."""
```

It locks the account until the app is created, so that two at once can't both be the last. It looks at the number first, as the dialog does. It raises a `ConflictException`. Released clients print the detail as it is, so it is written for customers:

| Code | Detail |
|---|---|
| `too_many_apps` | "An account can have 50 apps. Remove one to add another, or contact support@freepod.eu if you need more." |
| `nothing_pays`, not covered | "You have no credit left, so this app can't be added. Contact support@freepod.eu if you'd like to use it." |
| `nothing_pays`, covered | "This month's free allowance is used up. You can add this app from February 1." |

Starting an app doesn't take this test. An app that may not run is held within the hour, and then the start is refused. In between, the next pass stops it again.

### D7. Emails

The migration adds eight kinds, none of which can be unsubscribed from: `allowance.warning`, `allowance.used_up`, `credit.warning`, `credit.used_up`, `spending.apps_restarted`, `data.deletion_warning`, `data.deleted` and `admin.apps_stopped`. The reason is `ACCOUNT_REASON`, and for the last one what `_notify_admins` gives. Names go through `notifications.md`, and dates are written like "March 3, 2027", or "February 1" for the start of next month.

- `{apps}` is a list: `- Immich (immich-alex.freepod.app)`, without the brackets if it has no hostname.
- `{names}` is a sentence part: "Immich", "Immich and Nextcloud", "Immich, Nextcloud and Blog".
- `{Your apps}` is "Your apps" if the allowance covers every product, else "The apps you build yourself". `read_billing` already works that out. Never write "Custom apps".
- `{support}` is `[support@freepod.eu](mailto:support@freepod.eu)`.
- With a single app the texts use the singular, such as "this app has stopped" and "it starts again".

**When it is sent**

| Kind | When | Dedupe key |
|---|---|---|
| `allowance.used_up` | `enforce` holds apps, all of them covered, and at least one that its owner hadn't stopped | none |
| `credit.used_up` | `enforce` holds apps, at least one not covered | none |
| `spending.apps_restarted` | `enforce` releases apps into `running` | none |
| `allowance.warning` | No credit, 80% or more of the allowance used but not all, and a covered app runs | the month, `2027-01` |
| `credit.warning` | Credit left, but at most 20% of the last grant, and an app runs that would stop without it | when that grant was made |
| `data.deletion_warning` | An app may not run and its `kept_until` is 30, 7 or 1 days away or less, but not past | `{kept_until:%Y-%m-%d}:{30, 7 or 1}` |
| `data.deleted` | See D4 | none |
| `admin.apps_stopped` | At the end of a pass that stopped apps, or found some that failed to stop or start (D2, D3) | none |

- The first three go with a change in the same transaction, so they can't be sent twice. They leave out repeats (D3), and aren't sent if nothing else is left.
- **The last grant** is the account's latest positive credit row. Adding up the rows before it doesn't work: this month's usage isn't among them yet, so a small grant after a month of use would be announced as almost used up. The price is that a small grant on top of a lot of credit warns late.
- **An app would stop without credit** if it isn't covered, or if the allowance is used up.
- **An app whose installation failed** never ran, so the warnings and the lists of apps that run leave it out.
- **The reminder** uses the smallest number of days that applies, so a worker that was down sends one, not two. It goes to each account once per date, and lists all its apps that have one.
- The functions that decide about the two warnings also set `nearly_used` in the API (D8).

**The texts**

`allowance.warning`, with the button "View your usage" (`/settings/usage`):

```
subject: You've used 81% of this month's free allowance

{Your apps} have used **€81.20** of this month's **€100.00** free allowance:

{apps}

If it runs out, they stop until you get a new allowance on **February 1**. Your data is safe.

Do you need more this month? Let us know at {support}.
```

`allowance.used_up`, with the same button. It doesn't list apps that their owner had already stopped, as nothing changes for them. If there are no others, it isn't sent:

```
subject: Your apps have stopped until February 1
heading: This month's free allowance is used up

{Your apps} have used all of this month's **€100.00** free allowance, so they have stopped for now:

{apps}

They start again by themselves on **February 1**, when you get a new allowance. Your data is safe.

Can't wait until then? Let us know at {support}.
```

`credit.warning`, with the button "View your credit" (`/settings/billing`):

```
subject: Your credit is almost used up

You have **€1.95** left of your **€10.00** credit.

When it runs out, {names} stop. Your data stays safe.
{other names} keep running for as long as your free allowance of €2.00 a month covers them.

Would you like to keep everything running? Let us know at {support}.
```

- The line about the other apps is there only if there are covered apps and allowance left. If there is none left, it reads "{other names} stop too, until you get a new allowance on **February 1**."
- If every running app is covered, which then means that the allowance is used up, the second paragraph is only "When it runs out, your apps stop until you get a new allowance on **February 1**. Your data stays safe."

`credit.used_up`, with the same button:

```
subject: Your credit is used up and some of your apps have stopped
heading: Your credit is used up

Your credit has run out, so these apps have stopped for now:

- Immich (immich-alex.freepod.app)
- Vaultwarden (vaultwarden-alex.freepod.app), which you had already stopped

Your data is safe, and we keep it until **March 3, 2027**. After that, these apps and their data become eligible for deletion. We'll remind you well before then.

Would you like to keep using them? Let us know at {support}.

{other names} keep running on your free allowance. If that runs out too, they stop until the 1st of the next month.
```

- The list has the apps that aren't covered. Covered ones that stop at the same moment are in the last paragraph instead: "{other names} have stopped too, until you get a new allowance on **February 1**."
- The subject is "Your credit is used up and your apps have stopped" when nothing runs anymore.
- If their owner had already stopped all the apps in the list, nothing stops. Then the subject is "Your credit is used up", the first sentence is "Your credit has run out. You had already stopped these apps, and they can't be started without credit:", and the list doesn't repeat it per app.

`spending.apps_restarted`, with the button "Open your dashboard" (`/`). The text is also right when an app was busy on the 1st and starts an hour later:

```
subject: Your apps are running again

These apps have started again:

{apps}

Your free allowance for February is **€100.00**.
```

The last line is left out if the allowance covers none of them.

`credit.granted` gets a paragraph when apps start: "These apps are starting again:" and the list.

`data.deletion_warning`, with the button "View your credit" (an email's button can only hold an `https` address, so support is a link in the text):

```
subject: We keep your stopped apps until March 3
heading: Your apps can still be kept

These apps are stopped, because your credit is used up:

- Immich (immich-alex.freepod.app): kept until **March 3, 2027**
- Nextcloud (nextcloud-alex.freepod.app): kept until **March 3, 2027**

Your data is still safe, and you can keep it. Let us know at {support} before then, and we'll look for a solution together.

After that, the apps and their data become eligible for deletion. Once deleted, we can't bring them back.
```

With different dates, the subject has the first one. Apps that are already past theirs aren't listed.

`data.deleted`, with the button "Open your dashboard":

```
subject: Immich has been removed

Your credit ran out, and Immich (immich-alex.freepod.app) had been stopped since **January 2, 2027**. We kept it until **March 3, 2027**, and have now removed it and its data.

We can't bring it back, but your account and your other apps are still here.
```

"and your other apps" is left out if there are none.

`admin.apps_stopped`, queued by `admin_notices.apps_stopped` with the button to Admin → Billing:

```
subject: Apps of 2 accounts have stopped

The hourly check has stopped these apps, because nothing pays for them anymore:

- **alex@example.com:** 3 apps, free allowance used up
- **sam@example.com:** 1 app, credit used up

Did you expect this? If not, check the free allowance and the prices. To start an account's apps again, grant it credit.
```

With one account, the subject is "3 apps of alex@example.com have stopped". Apps that their owner had already stopped don't count, and an account with no others isn't listed.

If apps failed to stop or start, this comes before the last paragraph:

```
These apps failed to stop or start. They are tried again once a day:

- Immich of **alex@example.com** (immich-alex.freepod.app): didn't start
```

If there is nothing else, the subject is "Immich of alex@example.com didn't start", "… didn't stop", or "3 apps didn't stop or start", and the first list and the last paragraph are left out.

**Existing emails**

- `bill.nothing_due` ends, before the sentence about the free period, with "{names} are still stopped, because your credit is used up. We keep them until March 3, 2027." It is for apps with a `kept_until` that isn't past.
- `admin.billing_summary` gets "**Kept past their date:** 3 apps", with the number of `past_date`, if there are any. The button already opens Admin → Billing.

### D8. The API

`BillingRead` gets:

```python
runs: Literal["all", "covered", "none"]
nearly_used: Literal["allowance", "credit"] | None
apps: int
max_apps: int | None
```

`BillingOverview` gets `past_date: list[PastDateApp]`, oldest first. `DeploymentPowerRead` gets `starts_again_at`, `can_start_at` and `kept_until`. `POST …/deployments` documents its two codes. Every new field is an addition, and `caelus get-billing` and `get-billing-overview` print them without any work.

### D9. Screens

Look at the existing pages for the style. Corners are 10 to 12 px. The notices are amber, on a dark background with a thin amber border, a pause icon, a bold title, and a button on the right that moves below the text on a phone.

**The notice** (`BillingNotice`, in `components/billing/`), above the apps on the dashboard and above everything on Account → Billing. It takes `useBilling` and the list of deployments, and shows the first that applies. It ignores held apps that may run according to `runs`, as those are about to start:

| When | Title | Text | Button |
|---|---|---|---|
| A held app has `kept_until` | Your credit is used up | "Immich and Nextcloud have stopped for now, and your data is safe. They become eligible for deletion on March 3, 2027. Would you like to keep them? Let us know." | Contact support |
| The same, past the date | Your credit is used up | "Immich and Nextcloud are stopped. We kept them until March 3, 2027, and they can now be deleted. Would you like to keep them? Let us know." | Contact support |
| A held app has `starts_again_at` | This month's free allowance is used up | "Your apps have stopped until February 1, when you get a new allowance. Your data is safe." | View usage |
| `nearly_used` is `credit` | Your credit is almost used up | "You have €1.95 left. When it runs out, apps that your free allowance doesn't cover stop." | View billing, and none on that page |
| `nearly_used` is `allowance` | This month's free allowance is almost used up | "You have €18.80 of your €100.00 allowance left. If it runs out, your apps stop until February 1. Your data is safe." | View usage |

- Up to three apps are named. More are counted: "7 apps".
- With several dates, the text has the earliest: "The first becomes eligible for deletion on …". If one of them is past, the second row applies, with the names of those, and "until at least" the earliest if their dates differ.
- "Contact support" is `supportMailto`, with the names of the apps.
- An account that never had credit can have held apps only if an allowance was taken away. The title is right for that too.

**An app's row.** `deploymentView` gives a held app the tone `waiting` and this label and notice. The notice looks like `ProblemNotice`. The row doesn't start expanded for it, since the notice above the list already says it.

| | Label | Notice |
|---|---|---|
| `starts_again_at` | Stopped until February 1 | **This month's free allowance is used up.** "Your data is safe, and this app starts again by itself on February 1." |
| `starts_again_at`, today or earlier | Starts again soon | **You have a new free allowance.** "Your data is safe, and this app starts again by itself soon." |
| `can_start_at` | Stopped | **You stopped this app.** "You can start it again from February 1, when you get a new free allowance." |
| `can_start_at`, today or earlier | Stopped | **You stopped this app.** "You have a new free allowance, and can start it again soon." |
| `kept_until` | Stopped, credit used up | **Your credit is used up, so this app has stopped for now.** "Your data is safe. This app becomes eligible for deletion on March 3, 2027. Would you like to keep it? Let us know." |
| `kept_until`, past | Stopped, credit used up | **Your credit is used up, so this app is stopped.** "We kept it until March 3, 2027, and it can now be deleted. Would you like to keep it? Let us know." |

"Let us know" is the same support link as for a failed app. While it is stopping, the row reads "Stopping", as now. A failed app keeps "Needs attention". `canStart` already excludes it. A refused start (`not_startable`) refreshes the list, and `useDeploymentPower` says "Nothing pays for this app right now, so it can't be started." The admin pages keep "Stopped (payment)". `parseUtc` has to read a date without a time as midnight UTC: it now makes `2027-02-01Z` of it, which not every browser accepts.

**Add an app.** `AppOffer` replaces the sentence about who pays by an amber card when the app can't be added. `DeployDialog` then leaves out the settings, the terms and Launch, and Cancel reads Close:

| When | Title | Text |
|---|---|---|
| `max_apps` isn't null and `apps >= max_apps` | You have 50 apps | "That's the most an account can have. Remove one to add another, or contact support if you need more." |
| It may not run, and isn't covered | You have no credit left | "PhotoPrism needs credit to run. Contact support if you'd like to use it." |
| It may not run, and is covered | This month's free allowance is used up | "You can add PhotoPrism from February 1." |

Otherwise the sentence says what pays: the allowance if the app is covered and there is some left, else the credit. "Freepod is free for now, so you don't pay for it." goes, because that case is now the second row. When billing can't be loaded, the dialog works as it does today, and a refusal shows its detail.

**Admin → Billing** gets a section "Kept past their date" above the accounts, only if there are any. Columns: app and hostname, account, kept until, stored, last reminder ("Not reminded" if null), and Delete, with the existing `ConfirmDeleteDialog`. Deleting invalidates the overview.

**The visitors' page** (`parking.py`) reads, for every stopped app: "This app isn't running right now. If it's yours, you can see why on your Freepod dashboard.", with a link to `base_url`. The plain text says the same, with the address.

### D10. The client

`power.py` in the client has one function that explains a stop, used by `start`, `status`, `ssh` and its relatives, and the notice after `deploy`:

| Platform says | Text |
|---|---|
| `starts_again_at` | "stopped until February 1: this month's free allowance is used up" / "It starts again by itself." |
| `starts_again_at`, today or earlier | "stopped: starts again soon" / "You have a new free allowance, and it starts again by itself." |
| `can_start_at` | "stopped: this month's free allowance is used up" / "You stopped it yourself, and can start it again from February 1." |
| `can_start_at`, today or earlier | "stopped: you have a new free allowance" / "You stopped it yourself, and can start it again soon." |
| `kept_until` | "stopped: your credit is used up" / "Its data is kept until March 3, 2027. See https://freepod.eu/settings/billing" |
| `kept_until`, past | the same / "Its data was kept until March 3, 2027 and can now be deleted. See …" |
| neither, from an older platform | "stopped: nothing pays for it" / "See …" |

- `start` takes this from the deployment it has read, not from the refusal.
- `freepod status --json` passes the fields on.
- The skill for agents (`assets/SKILL.md`) says that an app can be stopped because nothing pays for it, that `freepod status` says until when, and that only the account's owner can do something about it.
- A new app that is refused already prints the platform's detail.
- Version 0.34.0. `MIN_CLIENT_VERSION` stays.

### D11. Docs

Describe what is there, without history, and don't mention payment methods or credit that runs out beyond what is below.

- `ui/docs/apps/billing.md`: a section "When the allowance is used up": an email at 80%, apps stop until the 1st and start again by themselves, data is kept, storage still counts, credit keeps them running. "You are not charged for usage that neither covers" stays. The maximum number of apps.
- `ui/docs/apps/managing/stopping-an-app.md`: "A stopped app runs again only when you start it", except when it was stopped because the allowance was used up.
- `ui/docs/developers/usage-and-billing.md`, `deployments-and-releases.md` and `cli-reference.md`: the same for deployments, and what `freepod status` prints.
- `AGENTS.md`: the billing worker also stops and starts apps, the setting, the reason `payment` beside `maintenance`, and `app-funding` among the specs.

### D12. What part 3 connects to

- `runs` becomes `none` for an unpaid bill or a spending limit that is reached, and `all` with a payment method, which already makes `_is_paying` true. Then `max_apps` is None too.
- The function that saves a payment method or marks a bill as paid calls the same releasing step as `grant_credit`.
- The emails and notices get "Add a payment method" in place of support.
- Once people pay, accounts that run out of credit are nothing special, and `admin.apps_stopped` can go.
- With an unpaid bill, all apps get the same date, counted from when everything stopped.
- When the free period ends and `free_allowance` goes off for the catalog, apps that ran on the allowance need the starting credit first.

## Risks / Trade-offs

- **[A wrong setting, rate or measurement stops many apps at once]** → Everything depends on the allowance and the prices being right. They are checked before the rollout, and every pass that stops apps emails the administrators. Correcting the value starts the apps again at the next pass.
- **[A spike of usage is recorded wrongly]** → The same. Raising `free_allowance_cents`, or granting the account credit, starts its apps again.
- **[The email lists an app that then fails to stop or start]** → It is tried again every day, the administrators hear about it, and the dashboard shows that it needs attention. Waiting for Helm before sending the email would take state.
- **[An app that fails to stop runs on for free]** → Until the next day's try, or until an administrator looks at it.
- **[On the 1st many apps start at the same time]** → The reconcile queue starts them one after another, as after any burst of changes.
- **[Apps that are stopped for long take up space]** → The list in Admin → Billing and the line in the monthly summary.
- **[An account goes over by up to two hours of usage]** → Accepted. It isn't charged.

## Migration Plan

The migration only adds notification kinds, so the old code runs on the new schema.

**Dev**

1. Give every existing account credit before this is deployed, or its catalog apps stop on the first pass: dev's allowance covers only the apps people build themselves. Add the rows in the database, so that nobody gets an email. Accounts whose apps have to keep running need more.
2. Build images from the branch with an explicit tag, set `CAELUS_FREE_MAX_APPS`, and roll out.
3. Go through the scenarios with the test account. Until the merge, dev has a migration that master doesn't know, so pods that go back to `:latest` won't start.

**Prod**, after the merge and with the owner's go-ahead

1. In Admin → Billing, check that the highest usage this month is well below the allowance, and that nobody has 50 apps or more. Then the first pass stops nothing.
2. Apply Terraform once CI is done. It changes the config map, which restarts the API and the workers, and each then pulls the new image. Then restart `caelus-ui`, the only one that doesn't read the config map.
3. Check that the worker logs a pass with `stopped=0 started=0`, and that no power row has the reason `payment`.
4. Release the client.

**Rolling back.** The previous code can't start an app that was stopped for `payment`. So first raise `free_allowance_cents`, run `caelus billing-worker --once`, and wait until the apps have started. Then run the previous images.
