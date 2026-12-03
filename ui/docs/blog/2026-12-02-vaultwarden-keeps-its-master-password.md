---
title: Why Vaultwarden doesn't use Sign in with Freepod
date: 2026-12-02T22:30:00Z
authors: erik
---

Most catalog apps now offer Sign in with Freepod: [Immich](app:/apps/immich), [Nextcloud](app:/apps/nextcloud), [Matrix](app:/apps/matrix) and [BookStack](app:/apps/bookstack). [Vaultwarden](app:/apps/vaultwarden) doesn't, and we've decided to leave it that way.

<!-- truncate -->

Vaultwarden supports single sign-on, but it doesn't replace what you'd expect it to. Your vault is encrypted on your own device with your master password, and Freepod never sees that password. With single sign-on, you would still type your master password after signing in. The only step it replaces is signing in, and Vaultwarden's own two-factor authentication already protects that step.

It would also add a new dependency. With single sign-on required, signing in on a new phone or laptop would depend on Freepod's sign-in service being up. A password manager is the one app you can least afford to be locked out of, so we don't think that trade is worth making.

So Vaultwarden on Freepod works as before:

- You choose a master password when you create your account. **It cannot be recovered.** If it's lost, the vault is lost with it.
- You invite other people from within Vaultwarden.
- Turn on two-factor authentication in Vaultwarden's settings for extra protection.

We'll revisit this if Vaultwarden gains a way to unlock a vault without a master password.
