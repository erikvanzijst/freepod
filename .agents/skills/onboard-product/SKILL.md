---
name: onboard-product
description: Onboard a new third-party application into Freepod as a curated product, from nothing to a reviewed pull request - analyze upstream's packaging, write a standalone Helm chart and catalog file, prove it on the dev cluster, and open the PR. Always run interactively with a human. Not for upgrading an existing product; that is products/UPGRADING/SKILL.md.
---

# Onboard a curated product

Freepod offers curated self-hosted applications that tenants deploy with one
click. Each is a Freepod-owned Helm chart (`products/<slug>/chart/`) plus a
catalog folder (`products/catalog/<slug>/`) that the platform reconciles into
its database on rollout. This skill takes one new application from nothing to a
pull request that adds both.

## How this runs

**Always interactively, with a human at the keyboard.** When anything needs
clarification, a judgment call, or a decision the repository doesn't already
answer, stop and ask. Don't assume, and don't pick a default and carry on. The
sibling upgrade skill runs unattended and is written to guess and escalate;
this one has someone to ask, so it asks.

These are always the human's decisions. Bring each with your findings and a
proposal:

- how people sign in (§4);
- what the deploy dialog asks for (§9);
- whether the app needs the sandbox (§7);
- what the storefront says it costs in a month (§11).

**The deliverable is one pull request.** Not a production deployment, not a
rollout. Merging and shipping are the human's.

**The dev cluster is yours; production is off-limits.** One kubectl context
reaches both namespaces: `caelus-dev` is dev, `caelus` is production. On dev,
do whatever the work needs. Never read from, write to, or deploy into
production, by any means.

**The repository is public.** Charts, READMEs, tests and the PR never mention
hosts, the network, customers, or anything else about how Freepod is run.

## 1. Orient before writing anything

This skill says what to do and what has gone wrong before. Per `AGENTS.md`
§ Documentation Layering, the exact rules are in OpenSpec, and where the two
differ, OpenSpec is right. Read:

- `AGENTS.md`, for the repo's conventions.
- `products/catalog/catalog.schema.json`, and the specs it implements:
  `openspec/specs/product-catalog-format/` and `catalog-reconciliation/`.
- The most recently onboarded product, end to end: its catalog folder, chart,
  README, docs page, and every test that names its slug
  (`grep -rl <slug> api/tests ops/upgrader/tests`). Find it with
  `git log --diff-filter=A --format='%h %ad %s' -- 'products/catalog/*/*.yaml'`.
  Its first commit shows everything that a new product adds.
- The products that share a trait with the new one: a bundled database, sign-in
  with Freepod, or an agent that runs code.

Every chart must meet these contracts, all under `openspec/specs/`:

| Contract                                                        | What it is about                                        |
|-----------------------------------------------------------------|---------------------------------------------------------|
| `storage-chart-contract`                                        | Volumes, and the one that the tenant's disk limit sizes |
| `deployment-power-reconciliation`                               | An app that is stopped; no Helm hooks                   |
| `release-log-labeling`                                          | The release's label on every application pod            |
| `ssh-chart-contract`                                            | Read-only file access to the tenant's data              |
| `deployment-network-isolation`                                  | What a pod can reach, and what can reach it             |
| `tenant-sandbox-runtime`                                        | Pods with and without the sandbox                       |
| `app-oidc-chart-contract`, `app-auth-chart-contract`            | Sign in with Freepod, if the app offers it              |
| `deployment-vars-schema-routing`, `deployment-immutable-values` | Markers in the values schema                            |

`api/tests/test_chart_*.py` and `test_ssh_chart_contract.py` check most of them
for every chart. They catch a mistake in what a chart renders, not in what the
application does with it.

## 2. Start from upstream's own packaging

Upstream's reference deployment is the starting point: its official Helm chart
if one exists, otherwise its production compose file, plus the runtime stage of
its Dockerfile and its entrypoint scripts. Our chart translates that into
Freepod's shape; it doesn't reinvent the application's deployment. The
compose-to-Kubernetes translation table in `products/UPGRADING/SKILL.md` §5
applies here too.

Deviate only where a platform constraint forces you to, and record each
deviation and its reason for the PR. Confirm which artifact is the real
reference: repositories often carry compose files for contributors that are not
how upstream tells users to deploy.

Run upstream's own image, and pin its version in the catalog, not in the chart:
the chart refuses to render without a tag. If upstream rebuilds a tag in place,
pin its digest as well (`1.2.3@sha256:…`).

Check the license, also of what else is in the image. Some official images
contain paid features that stay locked without a key. Never unlock them, and
don't advertise them.

## 3. Bundle every dependency

A curated product is packaged standalone. Its database, cache, queue, and any
other service it needs ship in its own chart, at the engine and version
upstream's reference deployment uses. The product owns those choices, and
upstream may change either at any time, so the chart must be free to follow.

Each deployment has a namespace of its own, so fixed names for Services and
claims are fine.

Passwords and keys that the chart generates must stay the same in every later
release. Look up the existing Secret before generating a value, as Docmost's and
Nextcloud's charts do. `helm template` can't show a mistake here, only an
upgrade on dev can (§10).

## 4. Learn the product's identity model

Before designing any tenant-facing input, work out how the application thinks
about people. Is it single-user, multi-user with one shared library, or
multi-tenant with its own admin tier? Who owns the deployment? This decides
what the deploy dialog asks for, and getting it wrong means reworking the
chart, the values schema, and the catalog together.

**Sign in with Freepod** is the first choice, if the application can do it: over
OpenID Connect (`app-oidc-chart-contract`), or by reading the signed-in user from
request headers (`app-auth-chart-contract`). People then sign in with their
Freepod account, and the owner decides in the dashboard who gets in. Find out:

- which callback paths the app uses, and whether its mobile and desktop apps can
  sign in this way too;
- how the owner becomes the app's administrator;
- whether the setting can be applied on every start, as the contract requires;
- what happens to an existing account with the same email address.

Then ask the human whether to offer it, and whether the tenant can turn it off.
If they can, that is a choice for the deployment's whole life:
`x-caelus-immutable`, as in BookStack's catalog file.

**Without it, the app has one owner with a password.** A multi-user application
whose accounts share one library has exactly one owner per deployment, so the
dialog asks for that owner's own credentials, not for an abstract "admin
password." The owner's email address and name are injected as `caelus.owner`.

**Never leave a first-run setup page open.** Many applications make whoever opens
them first the administrator, and the address is public. The chart creates the
owner before the app gets any traffic: with the app's own command or environment
variables, or otherwise as Docmost's chart does. Also check whether strangers can
register themselves, and turn that off unless the product is meant for it.

## 5. Audit what the tenant can change after deploying

A deployment has to be robust: the chart decides how the application is
structured and configured, and the only levers left to the tenant are ones that
don't matter to the deployment's integrity. So investigate the application's
own admin and settings surface, its admin UI and any settings API, as part of
the deployment contract.

Anything the chart sets deliberately is a lever the tenant must not be able to
move out from under the platform: resource and worker settings, mail and SMTP,
storage paths, the external URL, authentication and federation. Prefer
configuration the application treats as authoritative over what its UI stores,
and disable or hide settings where upstream supports it. Don't hide them with
CSS or by patching the app.

Turn off what makes no sense for a tenant: telemetry, and notices about updates
that only Freepod can install.

Where the application cannot be constrained, the PR says so plainly, in its own
section: which settings, what a tenant could break, and whether upstream offers
any way to lock them.

## 6. Give the tenant's data one disk

A tenant has one disk limit per app. They see how full that disk is, get an email
when it fills up, and raise the limit themselves while the app keeps running. That
only works if the limit belongs to one volume and does nothing else
(`storage-chart-contract`):

- **Choose the volume that grows with what the tenant stores**, such as uploads or
  photos. Size its claim with `caelus.plan.storageSize`, and name that claim as
  `disk_claim` in the catalog file. Without the injected value, as on dev in §10,
  it gets the chart's default: use the platform's own default limit
  (`default_disk_limit_bytes` in `api/app/config.py`).
- **Use the limit nowhere else.** Don't pass it to the application as a quota, even
  if it has a setting for that. Every new limit would restart the app, and a quota
  that counts differently refuses uploads before the disk is full.
- **Give the other volumes a size of their own**, such as the bundled database's
  and caches. The tenant can't see or raise those, so leave them room to grow with
  a full disk.
- **Declare every volume as a `PersistentVolumeClaim` of its own**, also for a
  StatefulSet, as Docmost's chart does. Kubernetes doesn't allow changes to
  `volumeClaimTemplates`, so an upgrade could never make such a volume larger.
- **Choose claim names for good.** When a later chart version renames a claim, the
  app starts with a new, empty one. The old one stays, since the platform has Helm
  keep every claim, but the tenant's data has to be moved by hand.

One pod mounts each claim, and a Deployment with a claim uses the `Recreate`
strategy. Processes that share files, such as a web server and its worker, are
containers of the same pod, even if upstream runs them apart.

Nothing that has to survive a restart may be outside a volume. Look for state
that upstream keeps next to the data, such as plugins, keys and caches that are
slow to rebuild.

## 7. Let the image keep its privilege model

The most common instance of §2. Many images start as root and drop privileges
themselves: a supervisor such as s6-overlay as PID 1, `gosu` or `su-exec` in the
entrypoint, a uid and gid taken from environment variables. Imposing
`runAsUser` or dropping capabilities on such an image makes the container fail
to start. Find the image's own mechanism and use it; run as non-root through
the pod's security context only when the image supports that. No static check
catches this. Only a real deployment does.

Every claim starts as a freshly formatted ext4 volume: its root is owned by
root, mode 0755, and holds `lost+found`. Check what each image's entrypoint does
with a data directory like that:

- **It refuses a non-empty directory** (Postgres's `initdb`): point the data
  directory at a subdirectory of the mount, or clear an empty `lost+found` in an
  init container.
- **It fixes ownership only when the directory looks familiar** (`redis:8`
  skips its `chown` while `lost+found` is there): clear `lost+found` in an init
  container that runs the same image, as Docmost's and Discourse's Redis do.
  Otherwise Redis can't save snapshots and then refuses every write. The
  storage contract test enforces this for the official Redis image.
- **It runs as a fixed non-root uid and never chowns**: set the pod's
  `fsGroup` to that gid, as Mattermost's chart does, with
  `fsGroupChangePolicy: OnRootMismatch`.

Every pod sets these, whatever the image does:

- `automountServiceAccountToken: false`. No app needs the Kubernetes API.
- `enableServiceLinks: false` if the app reads its settings from environment
  variables. Kubernetes otherwise adds variables named after each Service, and
  they can collide with the app's own.
- `hostUsers: false`, unless the pod runs in the sandbox, which doesn't support it.
  Check that the image starts with it.

**The sandbox (gVisor) is for an app that runs code somebody else chose**: an
agent, a notebook, a plugin that executes scripts. It is a system value,
`runtimeClassName: gvisor`, next to `nodePool: tenant`. The chart then adds the
sandbox's own CPU and memory to the requests and puts `/tmp` on disk, as Hermes's
chart does.

## 8. Fit the platform

- **Network.** A pod reaches its own namespace, DNS, Freepod's mail relay and the
  public internet, and nothing else in the cluster. Traffic comes in only over
  HTTPS, through the Ingress. A feature that needs another port or protocol won't
  work, so find those early and say so in the docs page and the PR.
- **HTTPS ends before the app.** Tell the app its public URL and that it is behind a
  proxy, or it makes `http://` links and cookies that aren't secure.
- **Email** goes through the relay, without a password, from
  `<slug>@freepod.eu`. Copy the `smtp` block of an existing catalog file, and send a
  real email from the app on dev.
- **Resources.** Set the requests to what each container uses when idle, measured
  on dev after it has been used (§10). Tenants pay at least for the requests, so
  too high costs them money, and too low lets the node fill up. Every container has
  a memory limit with room for its heaviest task. Don't set a CPU limit.
  Look for settings that start fewer processes, since upstream's defaults are often
  for a whole server.
- **Stopping.** The platform stops an app by setting its workloads to 0 replicas. So
  charts render no Helm hooks. Do first-run work and migrations in an init
  container or in the app's own start.
- **Probes** use an endpoint that answers without signing in. A `startupProbe` covers
  a slow first start and migrations, so that the liveness probe doesn't kill the
  app in the middle of one.
- **Files.** A product with data of its own gives the tenant read-only file access:
  include the `ssh-sidecar` library chart with a `volume:/<path>` session root,
  and mount only what the tenant may read, never a database. Pin the version in
  `products/_lib/ssh-sidecar-image/VERSION`.

## 9. Split the values schema three ways

Every setting belongs to exactly one of:

- **The tenant**, through the catalog's `values_schema`: as few fields as the
  product can work with. Titles and descriptions are shown verbatim in the
  deploy dialog, so they are UI copy, not documentation. Exactly one field has the
  title `Hostname`: the platform finds the app's address by that title.
- **The catalog**, through `system_values`: the version pin and every
  deliberate configuration choice.
- **The reconciler**, through the injected `caelus.*` values: hostname and TLS,
  the disk limit, the owner, the release, and the other platform contracts.

Secrets the tenant chooses go through the runtime-var markers
(`x-caelus-target: runtime`, `x-caelus-sensitive: true`), so they never land in
chart values. Give them the app's own password rules, so that the dialog refuses
what the app would. A setting that only counts on the first start says so in its
description. Quote version pins that YAML would read as numbers, such as
date-style tags.

## 10. Prove it on the dev cluster

`helm lint`, `helm template`, and unit tests are necessary and catch none of
the interesting faults. Those appear only when a deployment runs: an init
container that needs credentials to probe its dependency, health probes that
must authenticate, a privilege drop that fails at startup, first-boot ordering
between the application and its database. A product isn't done until it has
been deployed on dev and used.

1. **Publish the chart** with `scripts/publish-charts.sh <slug>`. Published
   versions are immutable: bump `Chart.yaml`'s version for every iteration and
   never re-push one. Expect to burn several versions here; that's normal.
2. **Check that the cluster can pull it**, the way the cluster pulls it. Your
   local helm or docker may be authenticated and show a false green, so fetch
   without credentials. A newly created registry package can start out private;
   making it public is a human's action, so stop and ask.
3. **Create the product and template by hand** on dev with the `caelus`
   CLI inside the dev API pod (`kubectl exec -n caelus-dev deploy/caelus-api
   -c api -- caelus --as-user <email> …`), with the values of your catalog file.
   Use the CLI, never SQL against the database. Such a product has no disk limit,
   because `disk_claim` comes with the catalog file.
4. **Deploy it and use it through the browser.** Drive the freshly deployed
   application with Playwright, as a tenant would: fill in the deploy dialog,
   sign in, and exercise the core features with real data, such as real photos with
   EXIF data for a photo library. A running pod proves nothing; the application
   doing its job does. Also check:
   - email, and uploads of a large file;
   - live features that use a WebSocket, in two tabs at once;
   - a second person: invited, and one who shouldn't get in;
   - the first start, from outside: nobody else can reach a setup page;
   - file access: what is visible is right, and writing is refused.
5. **Read the logs of every container**, above all the datastores, for permission
   errors. A cache that can't persist can leave every pod Running while the
   application fails.
6. **Check where the data went.** After storing some, compare the volumes with `df`
   in the pods. What the tenant stored must be on the claim that `disk_claim`
   names. Then delete every pod, and check that nothing is lost.
7. **Upgrade it with its data**: move the deployment to a new template version
   (`caelus update-deployment`) and sign in again. This is what shows a generated
   password that changed.
8. **Stop and start it** (`caelus stop-deployment`, `start-deployment`), and check
   that everything is still there.
9. **Measure** the CPU and memory of every container after use and a quiet hour,
   and set the requests to it.

**Iterate freely.** During onboarding nothing on dev related to the new product
needs preserving: delete and recreate the deployment, product and template
whenever that's simpler, and rename or restructure as you like. Take the
screenshots for the listing while the app has good-looking data in it.

## 11. Hand off the pull request

The PR adds:

- **The chart and its README.** The README has an **Upstream references** section in
  the shape the existing ones use: where release notes live, which artifacts are
  the reference deployment, and the pitfalls you found. The upgrade skill depends
  on that section every night. Write down whatever a later version could break
  without anyone noticing, such as a callback path or a setting that locks the
  sign-in.
- **The catalog folder**, `products/catalog/<slug>/`:
  - `<slug>.yaml`. Its `upstream` block tells the nightly upgrader how to find new
    versions: test its `match` against upstream's real tags, old ones included. The
    listing has a one-sentence `tagline`, a Markdown `description`, `license`,
    `features`, `links` and `screenshots`. Describe only what the tenant gets, in
    plain and friendly words.
  - `typical_cost_cents`, what the storefront says the app costs in a month.
    Calculate it from what you measured on dev plus realistic storage, and let the
    human decide.
  - `icon.png` and `screenshots/`, with a phone layout too if the app has a good
    one. An image that isn't ours needs a license that allows it, and a `credit` with
    its source. See `product-catalog-format` for the size limits.
  - `releases.yaml`, the release notes on the app's page, with one entry for the
    first version: what the app is and what it can do.
- **The user docs page**, `ui/docs/apps/products/<slug>.mdx`: the settings, signing
  in, sharing, files and backups, and what doesn't work here. See `AGENTS.md`
  § User Documentation; the docs build fails without the page.
- **The tests**: the registrations from §1, and the product's own in
  `api/tests/products/test_<slug>.py`, the one file the upgrader runs for it. Test
  what would silently break the product: how the owner is made, the sign-in
  settings, and what isn't obvious in the chart.

The description states:

- whether the product fits the platform, and each deviation from upstream's
  packaging with its reason;
- the tenant-configuration findings from §5, especially anything that could
  not be locked down;
- what was verified on dev, and how, with the measured memory and CPU;
- any upstream requirement the platform doesn't meet.

Onboarding exercises paths no existing product has, so it tends to surface
platform bugs. Fix those in their own commits with their own tests, and call
them out in the description; don't work around them inside the product.

On merge, CI publishes the chart, and the next rollout adds the product for
administrators only; making it public is the human's. On dev, the reconciler adopts
the hand-made product by its name, so keep the catalog `name` identical to it. A
mismatch makes adoption miss and leaves a duplicate product on dev.

Before asking for review, check that:

- `caelus catalog lint` passes, as do `npm run build` in `ui/docs`, the full suite in
  `api/` and the one in `ops/upgrader/`;
- the chart renders cleanly with the values the reconciler injects, and with
  another disk limit only the size of the `disk_claim` changes;
- the catalog file names the chart version and image that you last tested on dev;
- the product was deployed on dev and its core features were used in a browser;
- every deviation, unmet requirement, and unconstrained setting is in the
  description.
