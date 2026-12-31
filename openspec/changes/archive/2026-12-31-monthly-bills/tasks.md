# Tasks

Tests for a group belong to that group. The full API suite is plain `uv run --no-sync pytest` in `api/`.

## 1. Tables and settings

- [x] 1.1 Add the models of design D2 in `api/app/models/billing.py`, the new columns on `UserORM` and `ProductORM`, and the `AuditAction` enum; export them from `app.models`. Verify that `UserRead` and `ProductRead` are unchanged
- [x] 1.2 Add the migration after the current head: D2's tables, columns and constraints with those names, and the four notification kinds of D9, `bill.nothing_due` being unsubscribable with its description. Verify that `test_schema_drift.py` passes, and with a migration test that upgrading keeps existing users and products (`free_allowance` true, the rest null) and that downgrading works
- [x] 1.3 Test the constraints: a second bill for one period, a bill over €0 without a recipient, a €0 bill that isn't paid, and a credit row of 0 are all refused
- [x] 1.4 Add the three settings of D6 to `app/config.py`; `billing_start` must be the 1st of a month. Verify with `test_config.py`
- [x] 1.5 Add a test that every rate in the migrated database starts at midnight UTC

## 2. The calculation

- [x] 2.1 Add `OPEN_USAGE`, `bill_lines` and `credit_change` of D3 to `app/services/billing.py`. Verify with a unit test per row of the table in D3
- [x] 2.2 Test `OPEN_USAGE` against the database: stopped and deleted apps, a renamed app, a product that the allowance doesn't cover, a rate that changes during the month, a metric without a rate, usage before `billing_start`, usage before the last bill, and one account next to all accounts, some of them billed and some not
- [x] 2.3 Add `read_billing`, going through earlier unbilled months as in D3. Verify the three scenarios of "Reading this month so far", and that the result is the same before and after the previous month is billed
- [x] 2.4 Test that a month's app lines add up to the usage report for the same month, apart from rounding per app

## 3. Making bills

- [x] 3.1 Split the sources' names and position metrics off from `default_sources`, and add the function that tells which sources and builds are behind (D4). Verify with tests: all complete, one source behind, a source that never recorded, an unrecorded build that started before the month's end, and one that started after it
- [x] 3.2 Add `bills_to_make` and `make_bill` (D4). Verify the scenarios of `monthly-bills`: nothing for a month while a source is behind, an earlier complete month still billed, one bill per month, two missed months become two bills with their own allowance, credit taken off, waived usage, and an amount over €0 raises and leaves nothing behind
- [x] 3.3 Test two sessions making the same bill at once: one bill, one credit row, one email

## 4. Credit and the audit log

- [x] 4.1 Add `add_starting_credit`, called from `deps._resolve_user` and `users.create_user`. Verify the scenarios of "New accounts start with credit" through both, and that a failed creation leaves no credit
- [x] 4.2 Add `grant_credit` with its audit log row (D7). Verify the scenarios of "Administrators grant credit", and that the audit log row doesn't hold the reason

## 5. Emails

- [x] 5.1 Queue `bill.nothing_due` in `make_bill` (D9). Verify the subject, heading and first sentence for each row of the table in D9, an app without a hostname, Markdown characters and a `|` in an app's name, and that nothing is queued for a deleted account or one without apps
- [x] 5.2 Queue `credit.granted` in `grant_credit`. Verify the amount, the escaped reason and the credit they now have, taking this month's usage into account
- [x] 5.3 Give `_notify_admins` a dedupe key and an optional actor, and add `report_month` with both emails. Verify: the summary once when the last bill is made, none for a month before `billing_start`, none again for a new administrator, the delay from the 3rd on and not on the 2nd, and its variant for failing bills
- [x] 5.4 Render each email with the notifier's own templates (`daemons/notifier`) and look at the result, the table on a narrow screen included
- [x] 5.5 Teach the notifier `<br>` in a table cell, in HTML and in plain text (D9), and give the daemons image and `notifier_image` a new version. Verify with tests in `render_test.go`: two lines in a cell, other HTML still left out, and an escaped `<br>` shown as text
- [x] 5.6 Put the hostname on its own line and mark deleted apps in `bill.nothing_due`. Verify with tests, and by rendering it with a deleted app and a long hostname
- [x] 5.7 Show `*text*` in a table cell smaller and gray, and use that for the hostname (D9). Verify with tests in `render_test.go`, for a table cell and for a paragraph, and by rendering the email

## 6. The worker

- [x] 6.1 Add `app/billing_worker.py` and `caelus billing-worker [--once]` (D5). Verify with tests like `test_db_worker.py`: a pass at the start, the next one at 20 past, a failing account doesn't stop the others and is tried again, and SIGTERM ends it after the pass
- [x] 6.2 Add `caelus-billing-worker` to `scripts/rollout.sh`

## 7. API and command line

- [x] 7.1 Add the four routes of D8 in `app/api/billing.py`, and list them in `test_route_scopes.py`. Verify with API tests: owner, administrator, someone else (403), an unknown account (404), and invalid amounts and reasons (422)
- [x] 7.2 Add `billing_overview`. Verify the totals, the missing bills, the accounts' running and stopped apps, and with a query count that the number of queries doesn't depend on the number of accounts
- [x] 7.3 Add the four `caelus` commands of D8. Verify with CLI tests that they print what the API returns, and that only administrators can grant credit and read the overview

## 8. Typical cost

- [x] 8.1 Add `typical_cost_cents` to `ProductBlock`, the reconciler and `document_from_product`, and regenerate `catalog.schema.json`. Verify with the tests in `test_catalog_format.py` and `test_catalog_reconcile.py`: set, changed, removed, zero refused, no new template, and `free_allowance` left alone
- [x] 8.2 Add both fields to `ProductListingRead`. Verify through the API and `caelus get-product-listing`
- [x] 8.3 Put the values of D11 in the catalog files. Verify with the check that CI runs on the catalog
- [x] 8.4 Change the values to the ones now in D11

## 9. Screens

- [x] 9.1 Add `utils/money.ts`, the types and endpoints, and `useBilling`. Verify amounts with tests: 0, 58, 123450, −461
- [x] 9.2 Build Account → Billing (D10) and add it to the Account page's sections. Verify with tests: lines and total, a deleted app without a link, no usage, no bills, opening a bill, both allowance texts, with and without credit, and "Not charged"
- [x] 9.3 Show the cost in `DeploymentRow`, and change the description of the Usage page. Verify with tests: a cost, no line, and a failed query
- [x] 9.4 Turn `AppOffer` into the card of D10. Verify with tests: the three sentences, no typical cost, no features, and a failed query with installing still possible
- [x] 9.5 Build Admin → Billing with the "Grant credit" dialog. Verify with tests: missing bills with and without a source behind, no month closed yet, searching, and granting credit
- [x] 9.6 Run `npm test`, `npm run lint` and `npm run build` in `ui/`, and look at every new page and dialog in the browser, wide and at phone width
- [x] 9.7 Start `SectionSidebar` collapsed below `md` (D10). Verify with tests for both widths, and look at Account → Billing at phone width
- [x] 9.8 Show the typical cost instead of "Free" on the public pages (D10), with `typical_cost_cents` in `ProductRead`. Verify with tests with and without an estimate, and look at the catalog, an app's page and the home page, wide and at phone width

## 10. Docs and infrastructure

- [x] 10.1 Update both docs pages and `AGENTS.md` (D11). Verify that the docs build and the links resolve
- [x] 10.2 Add `tf/app/caelus/billing-worker.tf` and the settings per environment (D6), and remove the three `CAELUS_MOLLIE_*` entries and the `mollie_api_key` variable. Verify with `tofu validate` and a plan for the dev workspace that shows only these changes; the prod plan belongs to the rollout

## 11. The whole

- [x] 11.1 Run the full API suite and verify it is green
- [x] 11.2 Roll out to dev, turn the allowance off there for all but Custom, and compare November's bills, made by hand for this, and December so far with the usage report
- [x] 11.3 On dev, go through it as a user and as an administrator: the page, a bill, the monthly email and its unsubscribe link, granting credit and its email, the summary email, adding an app, and a new account's starting credit

## Workflow follow-up

- Roll out to prod as in the design's migration plan, after the pull request is merged and the owner agrees.
- On the 1st of the next month, check that the bills are made, that they match the usage page, and that the emails arrive.
