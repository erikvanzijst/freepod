---
title: Static sites in App Studio
date: 2026-12-09T11:01:43Z
authors: erik
---

[App Studio](app:/docs/apps/products/appstudio) no longer turns every request into a full web app. Until now, the agent started each new app from its starter, with a React frontend, a server and a database, even when all you wanted was a few web pages. Now it first works out what you are asking for: a new app built from scratch, code or content you already have, or plain pages that need no server at all.

<!-- truncate -->

![An App Studio session in which the agent, running on OpenCode's free Big Pickle model, has copied a small static website into an app and published it on Freepod](./mirror-session.webp)

Above, we asked App Studio to make a copy of a small static website and publish it on Freepod. The agent downloaded the pages, the stylesheet, the logo and the fonts, kept them exactly as they were, checked the pages in the preview with its own browser, and published the copy. It did so in under eight minutes on OpenCode's free Big Pickle model, without any help along the way.

Only copy a site you have the rights to, such as your own, or one whose owner agreed.

## A preview for plain pages

A site of HTML, CSS and images now has a preview of its own, just like an app built from the starter. Open it with the **Preview** button, ask the agent for a change, and the page reloads by itself as soon as the change is made. That works for edits you make yourself in App Studio's terminal too.

## Freepod serves static sites as they are

This isn't limited to App Studio. Any project with an `index.html` at its root, or the whole site in a `public/` folder, publishes with `freepod deploy` as it is: no server to write and no start command to set. A link to `/about` finds `about.html`, and a page that doesn't exist shows your `404.html` if you have one. See [Static sites](app:/docs/developers/builds/static-sites) for the details.

`freepod` 0.31.1 teaches the same to the coding agents it [installs its skill for](app:/docs/developers/coding-agents), such as Claude Code and Codex, so they stop adding a `package.json` and a server to a folder of web pages.

## A sturdier agent

The agent works right next to App Studio itself, and a broad command to stop one of its test servers could stop App Studio along with it. The agent's turn then ended halfway, and the session sat there until you typed "Continue". That can no longer happen: the agent can stop what it started, but never App Studio. Smaller and free models, which reach for such commands more often, benefit most.
