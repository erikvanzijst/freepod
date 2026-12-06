---
title: Deploy from CI with one secret
date: 2026-12-06T22:41:05Z
authors: erik
---

`freepod` 0.31.0 makes deploying from a CI system simpler. Instead of recreating the client's credential file on the runner, a workflow keeps one credential in a secret and hands it to `freepod` through an environment variable.

<!-- truncate -->

Create the credential once, with a sign-in of its own so you can revoke it without signing out anywhere else:

```bash
XDG_CONFIG_HOME=$(mktemp -d) sh -c 'freepod login --device && jq -c .environments.prod "$XDG_CONFIG_HOME/freepod/tokens.json"'
```

Store the line it prints as a secret named `FREEPOD_CREDENTIAL`, and set two variables on the step that deploys:

![A GitHub Actions workflow that runs freepod deploy with the FREEPOD_CREDENTIAL secret](./workflow.webp)

What to know:

- The credential has the same access as your account. It stays valid as long as it is used at least once every 30 days, and you can revoke it under **Applications** in your [account settings](https://keycloak.freepod.eu/realms/freepod/account).
- Workflows that write `tokens.json` themselves keep working. Switching is optional.
- Upgrading to 0.31.0 keeps you signed in. The client stores its credential in a new format, so an older client you go back to asks you to sign in once.

See [CI deploys](app:/docs/developers/ci-deploys) for the full guide.
