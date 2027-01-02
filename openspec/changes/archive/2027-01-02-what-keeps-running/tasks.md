# Tasks

Tests for a group belong to that group. The full API suite is plain `uv run --no-sync pytest` in `api/`.

## 1. What may run, and the setting

- [x] 1.1 Add `runs` to `Preview`, and `may_run` (D1). Verify with a unit test per scenario of "What is left decides what may run", and with: €0.01 left of each, exactly used up, a paying account, an unbilled earlier month that used the credit, and the 1st of a month
- [x] 1.2 Add `free_max_apps` and `max_apps` (D5), and the setting in Terraform for both environments. Verify the default, that 0 refuses to start, and with `tofu plan` on the dev workspace that only the config map and what reads it change

## 2. Holding and releasing

- [x] 2.1 Add `hold` and `release` to `power.py` (D3). Verify every scenario of `deployment-power-api`, that ending maintenance restores a hold, and each row of the table, with an app whose delete failed among them
- [x] 2.2 Add `repeat_release`, and use it to hold and release an app whose last deploy failed. Verify with a reconcile against the fake provisioner that it gets a new release with the same template, values, build and vars, that the failed one keeps its outcome, and that it ends `ready` and stopped. Also with a hostname that no longer resolves and an image that is gone. Verify that an app whose stop, start or limit change failed gets no new release
- [x] 2.3 Add `starts_again_at` and `kept_until` to the power read (D4). Verify both products, the 60 days, after maintenance, after a start that failed, and that a listing needs no more queries than before

## 3. The worker

- [x] 3.1 Add the migration with the eight notification kinds. Verify that `test_schema_drift.py` passes, and that downgrading works
- [x] 3.2 Add `enforce` and call it from the pass (D2). Verify every scenario of `app-funding` on stopping, starting, busy and failed apps, that a second pass changes nothing, that a failed stop or start is tried again after a day and not before, or as soon as the app is `ready`, that an app that failed to start is held again with a new date, that a deleted account's apps are held without an email, that one failing account doesn't hold up the others, and that a request at the same moment leaves nothing half done
- [x] 3.3 Queue the emails of D7 and change the two existing ones. Verify per email: when it is sent and not sent, the texts with one, two and three apps, an app without a hostname, Markdown characters in a name, each optional sentence, an allowance for every product and for some, and that an hour later nothing is sent again. Also a stop and a start that fail for three days, and a stop that failed in an earlier month. For the administrators' email: one and several accounts in one pass, only apps that their owner had stopped, an app that failed to stop, one that failed to start, both of them a day later, and a pass in which one account fails
- [x] 3.4 Render each email with the notifier's own templates and look at the result
- [x] 3.5 Let `grant_credit` start apps and name them (`account-credit`). Verify also that nothing starts when the grant is rolled back or too small

## 4. Adding and deleting apps

- [x] 4.1 Add `require_can_add` to `create_deployment` (D6). Verify both codes and the three details, two requests at once for the last place, a deployment that is being deleted, an administrator who adds an app for someone else, and App Studio, which adds apps through its delegate
- [x] 4.2 Give `delete_deployment` its actor (D4). Verify the audit entry and the email: the owner, an administrator, `caelus`, before the date and after it
- [x] 4.3 Add the fields of D8 to `read_billing` and `billing_overview`. Verify the values against what `enforce` does for the same accounts, and that `past_date` leaves out apps that may run

## 5. Screens

- [x] 5.1 Build `BillingNotice` and show it on both pages (D9). Verify each row of its table, that there is never more than one, one and seven apps, different dates, and no notice for an app that its owner stopped
- [x] 5.2 Change an app's row. Verify each row of its table, that there is no Start, and that Settings, Remove and a failed app work as before
- [x] 5.3 Change `AppOffer` and `DeployDialog`. Verify each row of its table, that there is no Launch then, a refusal after launching, and billing that can't be loaded
- [x] 5.4 Add "Kept past their date" to Admin → Billing. Verify with and without such apps, a missing reminder, and deleting one
- [x] 5.5 Change the visitors' page. Verify the scenarios of `parking-page`, and that a hostname with markup is still escaped
- [x] 5.6 Run `npm test`, `npm run lint` and `npm run build` in `ui/`, and look at every new part in the browser, wide and at phone width

## 6. The client

- [x] 6.1 Explain a stop as in D10, in `start`, `status`, `ssh` and its relatives, and after `deploy`. Verify each row of the table in each of them, and against a platform without the new fields
- [x] 6.2 Update the skill for agents, and set the version to 0.34.0

## 7. Docs

- [x] 7.1 Update the pages and `AGENTS.md` (D11). Verify that the docs build and the links resolve

## 8. The whole

- [x] 8.1 Run the full API suite and verify it is green
- [x] 8.2 Give dev's accounts credit, then roll out to dev as in the migration plan. Verify that the first pass stops nothing
- [x] 8.3 On dev, go through it with the test account: get each warning, run out of credit and then of the allowance, see what stops, what the row, both notices, the visitors' page and `freepod` say, be refused a new app, and get credit again. Check that data, disks and addresses are as before. Move dates in the database where waiting takes days
- [x] 8.4 On dev, hold and release each of: an app that its owner had stopped, one that is being updated, one under maintenance, one whose last deploy failed, one that fails to start, and one under gVisor
- [ ] 8.5 On dev, move an app's date to get all three reminders and then pass it. Delete it from Admin → Billing, and check the email and the audit log
  - Open: the Delete button in Admin → Billing wasn't tried on dev. The reminders and passing the date were, and the service behind the button (`delete_deployment`, without an actor) sent the email and wrote the audit log

## Workflow follow-up

- Roll out to prod as in the design's migration plan, after the pull request is merged and the owner agrees.
- Release the client with a tag and a GitHub Release, after prod runs this.
