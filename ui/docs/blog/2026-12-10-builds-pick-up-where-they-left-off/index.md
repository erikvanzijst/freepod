---
title: Improving build performance
date: 2026-12-10T17:49:46Z
authors: erik
---

`freepod deploy` was quite slow and needed a serious look. It was doing a lot of duplicate work between builds, and its build cache didn't perform well inside Freepod's container isolation. There turned out to be a lot of low-hanging fruit, from how we reuse build state to a fix in BuildKit itself, and the first one along has cut build and deploy times dramatically!

<!-- truncate -->

From almost 2 minutes per build to 21s cold, and just 8s on a warm cache for this static website project:

![The freepod builds command listing six builds of the same small site: four builds from the day before taking between 1m 6s and 2m 15s, followed by two of today taking 21s and 8s](./builds.webp)

## Slow builds

When your project is built, we do so in a single-use build container in which we use BuildKit to build your Dockerfile. This can be an expensive process and so at the end we would export the build layers and push them as a cache artifact to an internal docker registry. Next time the same project is built, we can skip most of the Docker build steps.

Unfortunately, creating that cache archive at the end of a build, pushing it to the registry and later downloading and extracting it again turned out to hit serious performance issues.

And on top of that, the cache never captured the package managers' own download caches: BuildKit doesn't write those out to the exported cache, and so a later dependency install had to fetch and install every package again.

To address these issues we've changed both what and how we cache build containers between deployments. Instead of creating, pushing and restoring archives, we now just keep the build container's volume around after your build finishes and then reattach to a new build pod next time you deploy. This way we don't need to process or touch anything on the volume. This also preserves the caches of package managers such as npm and pip. If the next build doesn't change dependency changes, the step can be skipped entirely. It's really no different from what you expect from a local docker build.

On a small Node.js app with npm dependencies, we're now roughly seeing:

| Build | Time |
| --- | --- |
| Without any platform cache mechanism | about 100 s |
| First build of the app (new project) | about 50 s |
| Deploy a code change | about 20 s |
| Redeploy without code changes | about 10 s |

The first build of an app is faster too: the new cached build volumes come with the platform's base build images preloaded.

## Patching BuildKit

Builds on Freepod run inside containers to isolate them from other builds and workloads. These containers run in [gVisor](https://gvisor.dev), a user-space kernel implementation that sits on top of the host kernel. This decoupling shields the real kernel from untrusted code and significantly shrinks the host kernel's attack surface.

Bizarrely, for small projects, gVisor made the old cache cost more than it saved. After each step, BuildKit, the engine behind every build, works out which files that step changed. Normally that's cheap: the filesystem layer holds exactly the files it changed. To read that layer correctly, BuildKit checks a few `trusted.overlay.*` file attributes, which gVisor doesn't support. BuildKit took gVisor's "operation not supported" for an error, skipped the fast path and fell back to comparing the step's entire file tree with the one before it, file by file. Those trees commonly contain tens of thousands of files and comparing each took up to half a minute per step.

Exporting the registry cache made BuildKit do that for every step of the build. On this static site, a code change built with the cache took about 93 s, against 62 s with no cache at all. That's not great.

Feeling lucky, we opened a [pull request to BuildKit](https://github.com/moby/buildkit/pull/7520) to not trip over the missing fs attributes on gVisor. In the meantime though, preserving and reattaching the volume on the next build should do the trick.

## Single-tenant cache volumes

Note that a build volume from one project is never reused to build a different project. Instead, each project retains its own dedicated volume. Another user's build never sees what yours left behind.

We keep a limited number of build caches, so a project that hasn't been built in a while may see a cold start. Consecutive builds will be faster again.

## Starting from a clean slate

If a build goes wrong in a way that you suspect comes from the cache, build from a clean state:

```bash
freepod deploy --no-cache
```

`--no-cache` needs `freepod` 0.32.0. See [Builds](app:/docs/developers/builds#build-cache) for the details.
