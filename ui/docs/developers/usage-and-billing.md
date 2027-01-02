---
title: Usage and billing
---

# Usage and billing

Freepod is in beta. Prices and billing are subject to change; the [pricing page](app:/dev#pricing) shows current prices.

Deployments are billed by usage: the CPU and memory they use, measured hourly.

- Each deployment has a minimum of about €0.70 per month, based on the CPU and memory reserved for it.
- [Storage limits](storage/index.md) cost nothing by themselves: only what is stored counts.
- Builds count as usage of the deployment they belong to.
- Deleting a deployment ends its usage. See [Deleting a deployment](deployments-and-releases.md#deleting-a-deployment).

A bill covers one calendar month, in UTC, and lists every deployment and catalog app in the account. The free allowance of €100 per month pays for all of them together, and credit pays for what it doesn't. You are not charged for the rest. When both are used up, deployments stop until the 1st of the next month and then start again by themselves, except those you stopped yourself; their data is kept. [`freepod status`](cli-reference.md#freepod-status) shows until when a deployment is stopped.

An account can have up to 50 deployments and catalog apps together.

**Account → Billing** on the [dashboard](app:/settings/billing) shows the current month and past bills; see [Billing](/apps/billing).

**Account → Usage** on the [dashboard](app:/settings/usage) shows the CPU, memory, databases, object storage and disk used, and its cost, per app or per resource; deployments appear there as apps. Amounts exclude VAT, and the free allowance and credit are not taken off.

For questions about billing, contact [support@freepod.eu](mailto:support@freepod.eu).
