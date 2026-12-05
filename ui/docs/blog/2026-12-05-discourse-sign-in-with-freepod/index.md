---
title: Sign in to Discourse with Freepod
date: 2026-12-05T12:58:06Z
authors: erik
---

New [Discourse](app:/apps/discourse) forums use Sign in with Freepod. You and your members sign in with your Freepod accounts, so nobody needs a separate password for your forum.

<!-- truncate -->

Sign in with Freepod is ticked by default when you deploy Discourse. Select **Open** on the app's row, then **Log In**, and sign in with your Freepod account. You're the forum's administrator.

![The latest discussions in a Discourse forum](./latest.webp)

## Who can join

A forum is a community, so Discourse keeps deciding who gets in, not Freepod. Anyone can read your forum, and anyone with a Freepod account can join it by selecting **Sign Up**. The app's **Access** panel on the Freepod dashboard says so: any Freepod account.

To be more selective, change Discourse's own settings under **Admin → Settings**:

- **login required** keeps the forum private, readable only by members.
- **invite only** admits only the people you invite.
- **must approve users** holds new members until a moderator approves them.

To remove someone, suspend them under **Admin → Users**.

## Good to know

- A member's forum account follows their Freepod account. When they change their email address at Freepod, the forum takes the new one the next time they sign in.
- Signing out of Freepod signs you out of the forum in every browser. The Discourse Hub app stays signed in.
- Discourse's own two-factor authentication isn't available. Your Freepod sign-in already supports passkeys and an authenticator app; see [Your account](app:/docs/apps/your-account).
- Moving a forum in from elsewhere still works with Discourse's backup and restore. Members keep their accounts when they sign in with a Freepod account that uses the same email address.

## Existing forums

The choice is made once, when you deploy. Forums created before this keep their own accounts and passwords, and a forum can't switch either way later.

Discourse forums no longer offer [SFTP](app:/docs/apps/file-access) access. Discourse's own backups, under **Admin → Backups**, hold the whole forum, its database and its uploads, and restore into any other Discourse server, which makes them the better way to take your data with you.
