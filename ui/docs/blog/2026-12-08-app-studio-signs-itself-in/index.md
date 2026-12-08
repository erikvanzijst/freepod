---
title: Improved App Studio security model
date: 2026-12-08T17:00:00Z
authors: erik
---

[App Studio](app:/docs/apps/products/appstudio)'s deployment flow has gotten smoother, with the agent runtime now pre-authorized to create new app deployments on your account. This removes the agent asking you to authorize its login request in your browser before it can deploy on your behalf.

Additionally, the agent sandbox isolation has been strengthened and the agent can now only see and interact with app deployments created through App Studio. It can no longer see or access your other apps, your account or your billing.

<!-- truncate -->

![An App Studio session in which the agent has researched the Amiga bouncing ball demo and asks questions before building it](./amiga.webp)

## From your whole account to one App Studio's apps

Until now, when you used App Studio to build your own applications, the first time the agent was told to publish, it ran `freepod login` and gave you a link to approve. That worked, but it signed App Studio in as *you*. The agent could then do anything you can do from the command line: change or delete any of your apps, read their secrets and databases, and even manage your account.

Agents are good at what you ask and sometimes surprising in what you didn't. A prompt pasted from a web page, a confused plan, or just an overly eager clean-up should not be able to touch the photo library or the family wiki you run next to your experiments.

So App Studio now signs itself in. When you install App Studio, Freepod creates a credential that belongs to that one App Studio and places it inside it, where the `freepod` command picks it up by itself. There is no link to approve. Every request App Studio makes carries both who it acts for (you) and who it is (the studio), and Freepod checks it against two things:

- **What it can do.** App Studio can create apps and manage the ones it can see, and use your GitHub connection. It cannot change your handle, billing, terms, or the SSH keys you added yourself.
- **Which apps it can see.** Apps it publishes are added on their own. Any other app you own simply doesn't exist for it: it doesn't show up in `freepod` listings and can't be named.

![Fred Studio's page under Settings › API access, showing what it can do, the two apps it can see or control, and the SSH key it added](./studio-access.webp)

If you have used GitHub's [fine-grained personal access tokens](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens#fine-grained-personal-access-tokens), this will feel familiar: a set of permissions, and a list of the repositories they apply to. Here the list holds apps, and App Studio fills it as it builds.

You see all of this under [Settings › API access](app:/settings/api-access), or through the new **API access** button on the App Studio's row in your dashboard. The access ends when you delete the App Studio.

![The expanded dashboard row of an App Studio, with the Settings, Share, API access, Files and Docs buttons](./dashboard-row.webp)

## Bringing an existing project into App Studio

> I already have this app, on GitHub and running on Freepod. I didn't build it in App Studio, but can I clone it there?

Yes. Say your code lives in `github.com/you/kanban` and runs on Freepod as `kanban`, with the `.freepod.json` that `freepod init` wrote committed in the repository. In App Studio, every app is a project of its own, so click **New project** at the top of the screen, create it, then select the new project, start a session there, and ask:

> Bring in github.com/you/kanban so I can keep working on it.

The agent checks that your Freepod account is connected to GitHub, and gives you a link to connect it if it isn't. It then fetches the repository into the project and checks out its default branch. Git gets its credentials from Freepod, for that one repository, so there is no GitHub password or token to hand over. If Freepod's GitHub app can't reach that repository yet, the agent tells you why, and you allow it under [Settings › Git](app:/settings/git).

Because the repository has a `.freepod.json`, the agent knows the app is published already: it skips `freepod init` and deploys to the existing app deployment. The first time, Freepod says no:

```text
$ freepod deploy
error: /workspace/apps/kanban/.freepod.json points at deployment d597d0fa-c81d-4148-b467-0785e8d152bb, which no longer exists.
```

That's App Studio's containment sandbox at work. `kanban` was created outside App Studio, so to App Studio it doesn't exist. The agent knows that this usually means you haven't added the app yet, so instead of creating a new one, it gives you a link and asks you to confirm. The link opens App Studio's page under API access, with `kanban` already picked:

![The "Grant Fred Studio access to an app" dialog with kanban selected among the owner's other apps](./add-app.webp)

Freepod spells out what that hands over before anything changes:

![The confirmation step: Fred Studio will be able to change kanban's code and settings, stop it and delete it, read its settings, secrets, database password and logs, and open a shell and its files with SSH keys it adds](./add-app-confirm.webp)

Confirm, tell the agent, and it deploys. You can also add an app ahead of time: select **Add an app** on App Studio's page, or **API access** on its row in the dashboard.

From there it works on `kanban` like on any app it built: `freepod deploy` after a change, `freepod log` when something breaks, `freepod db shell` to look at the data. When you're done, **Remove** takes the app back out of the App Studio's list. The app itself keeps running.

Anyone you give access to your App Studio through **Share** works with the studio's reach, not their own.

## Existing studios

App Studios installed before today were signed in through the old link. We've moved all of them over: their sign-ins are revoked, each studio has its own credential, and the apps each one had published are already in its list.

Don't run `freepod login` yourself in an App Studio's terminal, or the App Studio will act with your full account privileges again.

## SSH: shells, files and the database

Some of the most useful `freepod` commands don't go through Freepod's API at all. They connect to your app over SSH:

```bash
freepod shell                  # a shell in the app's container
freepod shell psql             # or run one command there
freepod cp :app.log ./app.log  # copy files out of (or into) the app
freepod db shell               # an interactive psql session on the app's database
freepod db proxy               # a local port to the database, for your own tools
```

They need an SSH key on your account. `freepod key add` registers one, and generates it first if you don't have one. See [Logs and debugging](app:/docs/developers/logs-and-debugging#ssh-key) for the details.

An SSH key you add opens **every** app you own. That's what you want on your laptop, but it was a hole in the App Studio's fence: an App Studio limited to three apps could register a key of its own, and that key would open all of your apps over SSH, past every limit described above.

So keys an App Studio adds carry the studio's reach. They open only the apps the studio can see or control, and they are deleted automatically when the App Studio is. On the SSH keys page they're listed apart from your own keys, under the app that added them:

![The "Added by apps with API access" section of the SSH keys page, listing Fred Studio's key opencode@studio](./ssh-keys.webp)

Adding `kanban` to an App Studio, as above, is also what lets its key open `kanban`. Removing the app closes that door again.

## Next: personal tokens

Today, App Studio is the only thing that gets a credential limited this way. The same model, a set of permissions plus a list of apps, is coming to tokens you create yourself, so that a CI job or script can deploy one app without being able to reach the rest.
