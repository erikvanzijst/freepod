---
title: An update on pricing
date: 2026-12-21T12:00:00Z
authors: erik
---

Freepod now also meters the disk space your apps use. Together with CPU, memory, databases and object storage that covers just about everything it takes to run an app. Freepod isn't sending invoices yet, but you can already see what you would be paying.

![The Usage panel in Freepod's settings for December 2026, €9.85 so far, as a daily bar chart split by app. immich-alex.freepod.app costs €7.20, nextcloud-alex.freepod.app €2.36 and vaultwarden-alex.freepod.app €0.29.](./usage-apps.webp)

*An example account running Immich, Nextcloud and Vaultwarden, December so far.*

<!-- truncate -->

Freepod is a new platform. If it is to be around for the long run, it needs to stand on its own two feet and not operate at a loss. That's easier said than done. Freepod does not receive any subsidies and operates in a low-margin industry where economies of scale are critical to meet market pricing. This is difficult for a small, new platform. Current volatile hardware prices, memory in particular, only complicate things further.

Picking the initial prices is hard too. Get them wrong and we'd have to adjust them, possibly more than once, and frequent price changes create uncertainty for users. So before billing anyone, Freepod first wants to establish a realistic baseline of load and usage from which to extrapolate. We're building that baseline right now, which is why Freepod isn't billing yet.

# What's metered

Freepod measures what every app uses:

* CPU
* Memory
* Databases
* Object storage
* Disk (new)

Network traffic is not yet metered. We don't expect it to have much of an effect on pricing anyway, as bandwidth is cheap and most apps don't use much of it.

Disk is measured as the space your data actually takes up, not as the size of the volume your app was given. An Immich library on a 50 GB volume holding 12 GB of photos counts as 12 GB. Disk also keeps counting when you stop an app. A [stopped app](https://freepod.eu/docs/apps/managing/stopping-an-app) no longer uses CPU or memory (the most expensive resources), but its data is still stored and replicated, so that is still charged. The same goes for its databases and object storage used by developers that deploy their own apps via [freepod.dev](https://freepod.dev).

![The same account's usage by resource: memory €4.92, disk €3.51, CPU €1.39 and databases €0.03.](./usage-resources.webp)

# Pay for what you use

Many cloud services sell you a cap. You pay for 100 GB or 2 TB, whether you fill it or not, and when you run out you move up a tier. Google Drive and Google Photos work like that, and so do most others. Most of what people pay for is headroom they never use.

We believe you should only pay for the resources you actually use. That makes your bill variable, but lower than paying for a cap at the same rates, as you never pay for space you haven't filled. It's more honest.

That's not to say Freepod can compete with big tech on price. It can't, and we won't pretend otherwise. A small platform doesn't have their scale. What we can do is charge only for what you use, and show you exactly where each Euro went.

# See what you would be paying

**Settings → Usage** shows what each of your apps uses and what it would cost, per app or per resource, by the day, week, month or year. While we're not sending invoices yet, it already shows what you would be paying once billing starts. Pricing might still see some adjustments before then.

These are the current rates, excluding VAT:

* CPU: €11.27 per vCPU per month
* Memory: €4.50 per GiB per month
* Databases: €0.125 per GiB per month
* Object storage: €0.02 per GiB per month
* Disk: €0.10 per GiB per month

As the example shows, memory, rather than storage, tends to be the largest part of the bill. The current datacenter and AI boom aren't helping.

# Not for profit

Freepod intends to incorporate as a not-for-profit. Its prices are meant to cover the cost of running and growing the platform, not to build equity or shareholder growth.

Your apps, in a cloud you control: https://freepod.eu
