# Proposal

## Why

Freepod records what every app uses and shows what that costs, but nothing turns it into a bill. This change adds monthly bills by usage, before Freepod can take payments. Every bill is €0 for now, so people see what their apps cost, and we see that billing works, before money is involved.

This is part 1 of three. Part 2 makes limits count: it stops apps that nothing pays for, and limits their number and storage. Part 3 adds payments. Each is a change of its own, with its own rollout.

## What Changes

- Every account with usage gets one bill per calendar month (UTC), with a line per app. A free allowance pays first, then the account's credit. What they don't cover isn't charged.
- A new worker, `caelus billing-worker`, makes the bills once the month's usage is complete, and emails administrators when a month is done or stuck.
- Every account with an app gets a monthly email with the breakdown. It can be unsubscribed from.
- Accounts have credit: a starting credit for new accounts, and what administrators grant, with an email to the account.
- Account → Billing shows this month so far, what's left of the allowance and credit, and past bills. The dashboard shows each app's cost this month.
- "Add an app" shows what the app costs in a typical month and what pays for it. The typical cost is a new field in the catalog file.
- The app catalog, the apps' own pages and the home page show the typical cost instead of "Free".
- Admin → Billing shows the last month's totals and every account's usage and credit, and grants credit.
- `caelus` gets the same operations as the API.
- An audit log records what happens to accounts, starting with granted credit.
- The leftover Mollie settings in Terraform go, because part 3 takes payments wherever a Mollie key is set.

Nothing stops, is refused or is charged because of this change. The terms and the `freepod` client stay as they are.

## Capabilities

### New Capabilities

- `monthly-bills`: what a bill contains, how it is calculated, when it is made, and the emails about it
- `account-credit`: an account's credit balance, the starting credit, and granting credit
- `billing-api`: reading bills and what's left, the administrators' overview, and the matching `caelus` commands
- `billing-ui`: Account → Billing and Admin → Billing
- `audit-log`: the record of what happened to an account

### Modified Capabilities

- `apps-dashboard`: an app's row shows its cost this month
- `app-listing-page`: the public pages show an app's typical cost instead of "Free"
- `deploy-dialog-shared`: installing an app shows its typical cost and what pays for it
- `product-catalog-format`: a catalog file may state a typical monthly cost
- `catalog-reconciliation`: the typical cost is applied like the listing fields
- `product-listing-metadata`: a product's listing carries its typical cost and whether the allowance covers it
- `notification-sender`: a `<br>` in an email's body is a line break

## Impact

- **Database:** one migration with three tables (`bill`, `credit`, `audit_log`), three columns on `user`, two on `product`, and four notification kinds. It includes the columns that only part 3 uses.
- **API and CLI:** `app/services/billing.py`, four routes, five `caelus` commands, three settings. Nothing changes for existing clients.
- **Infrastructure:** one more worker deployment, also in `scripts/rollout.sh`, and settings that differ per environment.
- **Emails:** the notifier renders `<br>`, which takes a new version of the daemons image.
- **UI:** two new pages, and small changes to the dashboard, the install dialog, the Usage page and the side menu.
- **Docs:** `ui/docs/apps/billing.md`, `ui/docs/developers/usage-and-billing.md` and `AGENTS.md`.
- **Open change `opaque-user-ids`** turns `user.id` into text and assumes that three columns refer to it. This change adds four more. Whichever lands second has to convert them.
