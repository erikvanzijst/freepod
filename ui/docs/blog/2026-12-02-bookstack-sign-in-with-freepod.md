---
title: Sign in to BookStack with Freepod
date: 2026-12-02T23:21:54Z
authors: erik
---

New [BookStack](app:/apps/bookstack) wikis use Sign in with Freepod. You and the people you invite sign in with your Freepod accounts, and nobody needs a separate password for the wiki.

<!-- truncate -->

Sign in with Freepod is ticked by default when you deploy BookStack. Select **Open** on the app's row, sign in with your Freepod account, and you're the wiki's administrator.

To let other people in, add their email address to the app's **Access** list in the Freepod dashboard. Freepod emails them a link to the wiki. They sign in with a Freepod account that uses that address, creating one if needed, and BookStack creates their wiki account the first time they sign in. New accounts are Editors, who can read and write. You can change the default role under BookStack's **Settings → Registration**.

A few things to know:

- The choice is made once, when you deploy. Existing wikis keep their own accounts and passwords, and a wiki can't switch either way later.
- Add people from Freepod's Access list, not from BookStack's **Settings → Users**. An account created there can't sign in with Freepod.
- BookStack's own two-factor authentication still applies after a Freepod sign-in, for anyone who has turned it on.

This release also ships BookStack 26.9.3, a security release that closes four privacy gaps. The [BookStack](app:/apps/bookstack) app page lists everything in it.
