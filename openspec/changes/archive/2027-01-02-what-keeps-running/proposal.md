# Proposal

## Why

Bills show what an account's apps use and what pays for it, but nothing follows from that. An account whose free allowance and credit are used up keeps running everything, for as long as it likes. Before we can charge anyone, an app has to stop when nothing pays for it, and its owner has to hear about that in time.

This is part 2B of the new billing. Part 1, monthly bills, and part 2A, storage limits, are live. Part 3 adds payments.

## What Changes

- Every hour, the billing worker checks what each account has left:
  - with credit left, everything runs;
  - without credit, the apps that the free allowance covers run for as long as this month's allowance lasts, and the others stop;
  - when something pays for them again, or on the 1st, they start again by themselves. An app that its owner had stopped stays stopped.
- Granting credit starts apps again right away.
- The owner gets an email when 80% of the allowance or the credit is used, when apps stop, and when they start again.
- Administrators get one email when the hourly check has stopped apps, or couldn't stop or start one.
- Apps that don't start again by themselves are kept for 60 days. Their owner gets a reminder 30, 7 and 1 days before that ends, and can read the date on the dashboard. After that the app can be deleted.
- An account can have a limited number of apps: 3 by default, and 50 on dev and prod for now.
- Adding an app is refused when nothing would pay for it, or when the account has the most it can have. "Add an app" says so beforehand.
- The dashboard, Account → Billing, the app's row, the visitors' page and `freepod` say why an app is stopped and when it runs again.
- Admin → Billing lists the apps that were kept past their date.

During the free period, the allowance is €100 a month and covers every app, so an account that uses it up is stopped until the 1st at the latest.

## Capabilities

### New Capabilities

- `app-funding`: which of an account's apps may run given what it has left, stopping and starting them, how long stopped apps are kept, the emails about it, and the number of apps

### Modified Capabilities

- `account-credit`: granting credit starts apps again, and the email names them
- `billing-api`: this month so far says what may run, what is nearly used and how many apps fit; the overview lists the apps kept past their date
- `billing-ui`: a notice about what is used up, and the administrators' list
- `monthly-bills`: the monthly email and the administrators' summary mention apps that are still stopped
- `deployment-create-contract`: a new app is refused when nothing pays for it or the account has the most it can have
- `deployment-power-api`: the platform holds and releases an app over money, also one whose last change failed
- `deployment-release-ledger`: holding an app whose last deploy failed creates a release
- `deployment-power-data-model`: the reason `payment` is now used, and reads say until when
- `deployment-power-ui`: the row says why an app is stopped and when it runs again
- `deploy-dialog-shared`: the install card says when an app can't be added
- `parking-page`: the page no longer says that the owner stopped the app
- `cli-power`: `freepod` says why an app is stopped and when it runs again
- `audit-log`: deleting someone else's app is recorded

## Impact

- **Database:** one migration, which only adds eight notification kinds. The power ledger already accepts the reason `payment`.
- **API and CLI:** `app/services/billing.py` and `power.py`, new fields on the billing and deployment reads, two refusals when creating an app, and one setting, `free_max_apps`. Released clients keep working.
- **Worker:** `caelus billing-worker` gets two steps.
- **Terraform:** `CAELUS_FREE_MAX_APPS`.
- **UI:** the dashboard, Account → Billing, the app's row, "Add an app" and Admin → Billing.
- **Client:** a new release of `freepod`. Older ones say that the app is stopped for payment.
- **Docs:** billing, stopping an app, and the developers' pages on usage and the command line.
- **Dev:** accounts from before the starting credit have none, and need some before this reaches dev.
