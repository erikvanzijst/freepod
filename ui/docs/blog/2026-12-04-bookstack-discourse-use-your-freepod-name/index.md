---
title: BookStack and Discourse use your Freepod name
date: 2026-12-04T16:17:01Z
authors: erik
---

When you deploy [BookStack](app:/apps/bookstack) or [Discourse](app:/apps/discourse), Freepod no longer asks for your name. Your account in the app takes the name and email address of your Freepod account.

<!-- truncate -->

Both apps create your account, as the administrator, the first time they start. Until now, the deploy dialog had a **Your name** field for that account, even though your Freepod account already has a name. That field is gone. BookStack only asks for a password when Sign in with Freepod is off, and Discourse asks only for a password.

![The BookStack deploy dialog, which asks for a hostname and whether to use Sign in with Freepod, but not for a name](./deploy-dialog.png)

In Discourse, your username is made from your name, so Alice Martin becomes `Alice_Martin`. You can change your name and username under **Preferences → Account**, and in BookStack you can change your name from your profile.

A few things to know:

- The name is used once, when the app first starts. If you change the name on your Freepod account later, the app keeps the name it was given.
- If your Freepod account has no name, the account is called "Admin" until you rename it in the app.
- Existing apps keep their accounts as they are. Upgrading them to the new version renames nothing.
