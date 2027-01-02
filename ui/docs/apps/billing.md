---
sidebar_position: 7
title: Billing
---

# Billing

Freepod is in beta. Prices and billing are subject to change. For any question about billing, contact [support@freepod.eu](mailto:support@freepod.eu).

Apps are billed by what they use: CPU, memory, databases, object storage and disk. A bill covers one calendar month, in UTC. There is no fixed price per app; the [app catalog](app:/apps) shows what each one costs in a typical month.

## Free allowance and credit

- The **free allowance** is €100 per month, for all your apps together. What you don't use doesn't carry over to the next month.
- **Credit** pays for what the free allowance doesn't. What you don't use stays on your account.

You are not charged for usage that neither covers, and apps stop once both are used up. Freepod announces a change to this by email at least 30 days in advance.

## When the allowance is used up

You get an email when your apps have used 80% of the free allowance. If it runs out and you have no credit, your apps stop until the 1st of the next month. Then they start again by themselves, except those you stopped yourself. Until then, they can't be started and you can't add new ones.

- The data of a stopped app is kept.
- What it stores still counts as usage.
- Credit keeps your apps running after the allowance is used up.

If you need more in a month, contact [support@freepod.eu](mailto:support@freepod.eu).

## Number of apps

An account can have up to 50 apps, including the applications you deploy with the `freepod` client. To add another, [delete one](managing/deleting-an-app.md) or contact support.

## Bills

**Account → [Billing](app:/settings/billing)** shows what each app cost this month so far, what is left of the free allowance and your credit, and your past bills. After each month, Freepod makes the bill and emails it to you, also when there is nothing to pay. The email has a link to unsubscribe.

On the dashboard, each app shows its cost for the current month.

Applications you deploy with the `freepod` command-line client are on the same bill. See [Usage and billing](/developers/usage-and-billing) in the developer documentation.

## Usage

**Account → [Usage](app:/settings/usage)** shows the CPU, memory, databases, object storage and disk your apps and deployments used, and its cost, per app or per resource. Usage is measured hourly. Amounts exclude VAT, and the free allowance and credit are not taken off.

- **Disk** is what an app's volumes hold: the bytes stored on them, not the size of the volume. Raising an app's [storage limit](your-data.md#storage) costs nothing by itself.
- A stopped app uses no CPU or memory, but its disk, databases and object storage still count, because they are still stored.
