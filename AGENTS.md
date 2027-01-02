# Agent Instructions

This repository is a monorepo with:
- `api/`: FastAPI + SQLModel service with a Typer CLI for provisioning.
- `ui/`: React + TypeScript + MUI frontend for the API.
- `ui/docs/`: Docusaurus site for end users, served at `/docs/` from the UI image.
- `tf/`: Terraform infrastructure for deploying to Kubernetes.

## Project Goals
- Provision user-owned webapp instances on Kubernetes (pods, PVCs, ingress).
- Provide a REST API and CLI that are functionally identical.
- Model products, template versions, users, and deployments with clear ownership.

## Architecture Notes
- API and CLI are thin facades over services in `api/app/services/`.
- **Two different things are called "the CLI".** `caelus` (`api/app/cli.py`) is
  the *operator* tool: it runs in-process against the database and services, and
  every reference to "CLI" elsewhere in this file means that one. `freepod`
  (`cli/`) is the *end-user client*: a separately installable package that talks
  to a deployed platform over HTTP, imports nothing from `api/`, and shares no
  code with it.
- Provisioning is in `api/app/provisioner.py`: a `Provisioner` that drives
  kubectl and helm through adapters (namespaces, tenant network policy,
  secrets, Helm releases).
- **Builds** turn an uploaded project archive into a container image and
  **belong to a deployment**, addressed under it
  (`/users/{uid}/deployments/{id}/builds`); a build's owner is its deployment's
  owner, and a build outlives its deployment. So `freepod init` creates the
  deployment, serving the `custom` placeholder, before anything is built.
  Nothing auto-deploys a build — the client submits a successful build's `image`
  to the deployment update endpoint itself, and may pass that build's
  `build_id`, which must be that deployment's own and is recorded on the release
  row. Spec: [build-api](openspec/specs/build-api/spec.md),
  [build-data-model](openspec/specs/build-data-model/spec.md),
  [build-execution](openspec/specs/build-execution/spec.md),
  [build-worker](openspec/specs/build-worker/spec.md) · Rationale:
  [add-build-subsystem](openspec/changes/archive/2026-08-14-add-build-subsystem/design.md),
  [add-deployment-logs](openspec/changes/archive/2026-08-18-add-deployment-logs/design.md),
  [builds-belong-to-deployments](openspec/changes/archive/2026-09-25-builds-belong-to-deployments/design.md)
- **A deployment has an identity of its own**: a `name`,
  unique among the owner's live deployments, and an optional description and
  icon that fall back to the product's. Owners may change them only where
  the product's catalog file sets `own_identity`, as Custom's does; clients
  read that field and never check for a product. The `name` column keeps the generated
  Helm release name; the owner's name is `display_name`, which reads report
  as `name`. A project file claims top-level keys as `managed_fields`, which
  only a request carrying the list may change. An update releases only when
  the running app would change, so a rename is a row update. Spec:
  [deployment-identity](openspec/specs/deployment-identity/spec.md),
  [deployment-project-file](openspec/specs/deployment-project-file/spec.md),
  [edit-deployment-backend](openspec/specs/edit-deployment-backend/spec.md) ·
  Rationale:
  [deployment-identity-and-project-file](openspec/changes/archive/2026-11-16-deployment-identity-and-project-file/design.md)
- **Tenant images live in a per-environment registry where every operation
  authenticates**, reachable only inside the cluster. A build pushes with a
  short-lived capability the build worker mints for exactly its own
  repositories; a deployment's node pulls with a per-owner credential the
  reconciler publishes, exchanged at `/api/registry/token`, which mints pull
  access only. Spec:
  [tenant-image-registry](openspec/specs/tenant-image-registry/spec.md),
  [registry-authorization](openspec/specs/registry-authorization/spec.md),
  [registry-chart-contract](openspec/specs/registry-chart-contract/spec.md) ·
  Rationale:
  [authenticated-tenant-registry](openspec/changes/archive/2026-09-14-authenticated-tenant-registry/design.md)
- **Five worker processes.** `caelus worker` (reconcile queue), `caelus
  build-worker` (builds), `caelus db-worker` (housekeeping:
  measuring databases, disks and buckets against their limits, purging deleted
  deployments' databases after their grace period, reclaiming orphaned cluster
  objects), `caelus usage-worker` (usage
  sampling), and `caelus billing-worker` (monthly bills, and stopping and
  starting apps by what pays for them). Spec:
  [worker-process-pool](openspec/specs/worker-process-pool/spec.md),
  [build-worker](openspec/specs/build-worker/spec.md),
  [database-housekeeping-worker](openspec/specs/database-housekeeping-worker/spec.md),
  [usage-sampler-worker](openspec/specs/usage-sampler-worker/spec.md),
  [monthly-bills](openspec/specs/monthly-bills/spec.md).
  A new worker must also be added to `scripts/rollout.sh`, which restarts a
  hardcoded list and silently skips anything absent from it.
- **Usage is recorded in a ledger, and priced when it is read.** `caelus
  usage-worker` samples OpenCost hourly and writes one row per subject, metric
  and window into a ledger. Tenant databases are a second source, each with its
  own resume position: their sizes are read from Prometheus directly
  (`postgres_exporter` beside the tenant cluster) and recorded as `database`
  subjects attributed through `deployment_database`
  (`app/services/usage/databases.py`). Object storage buckets are a third:
  `daemons/bucket-exporter/`, beside each environment's Garage, reads every
  `dep-<deployment id>` bucket's size one call at a time at a fixed rate,
  recently written buckets first, and publishes it to Prometheus; the sampler
  records each window's average as a `bucket` subject attributed through the
  name, confirmed against `deployment` (`app/services/usage/buckets.py`).
  Persistent volumes are a fourth: `daemons/volume-exporter/`, in each
  environment's `caelus` namespace, reads that environment's Ceph pool
  read-only through `librbd` and publishes every claimed volume's allocated bytes
  as `caelus_volume_bytes`, mounted or not; the sampler records each
  window's average as a `pv` subject attributed through the claim's namespace,
  confirmed against `deployment` (`app/services/usage/volumes.py`). No storage
  source consults power state, so a stopped deployment keeps paying for its
  databases, buckets and volumes. Each source resumes from the newest window
  of the metrics only it records. Builds are too short-lived to sample, so the
  sampler skips its own builds
  namespace: each build measures its own cgroup
  and reports it in its termination message, and `caelus build-worker` records
  it as a `build` subject attributed to the build's deployment once its windows
  settle (`app/services/usage/builds.py`). `app/services/usage/report.py`
  reads it back, bucketed and priced at read time: one report contract served
  per account (`GET /api/users/{id}/usage`, Account → Usage) and across
  accounts for admins (`GET /api/usage`, Admin → Usage), plus `caelus
  get-usage [--all]`.
  No dimension may grow with the customer base: accounts are a filter only,
  and deployments are a dimension only within one account. Spec:
  [usage-ledger-data-model](openspec/specs/usage-ledger-data-model/spec.md),
  [usage-sampler-worker](openspec/specs/usage-sampler-worker/spec.md),
  [build-usage-recording](openspec/specs/build-usage-recording/spec.md),
  [relational-storage-usage](openspec/specs/relational-storage-usage/spec.md),
  [object-storage-usage](openspec/specs/object-storage-usage/spec.md),
  [bucket-size-exporter](openspec/specs/bucket-size-exporter/spec.md),
  [volume-storage-usage](openspec/specs/volume-storage-usage/spec.md),
  [volume-size-exporter](openspec/specs/volume-size-exporter/spec.md) ·
  Rationale:
  [add-usage-ledger](openspec/changes/archive/2026-09-23-add-usage-ledger/design.md),
  [record-build-usage](openspec/changes/archive/2026-09-26-record-build-usage/design.md),
  [meter-relational-storage](openspec/changes/archive/2026-10-06-meter-relational-storage/design.md),
  [meter-object-storage](openspec/changes/archive/2026-10-07-meter-object-storage/design.md)
- **Accounts are billed monthly for their usage.** `caelus billing-worker` makes
  one bill per account and calendar month (UTC) once that month's usage is
  recorded: a line per app, then what pays for it. That is the free allowance,
  for products with `product.free_allowance`, and then the account's credit.
  The rest isn't charged. One query prices the ledger's daily totals, and the
  bill, Account → Billing, the emails and Admin → Billing are all calculated from
  it (`app/services/billing.py`). Every hour the same worker stops the apps
  that neither pays for anymore, starts them once something does, and emails
  their owner. Adding an app is refused when nothing would pay for it, or when
  the account has `free_max_apps` already. Settings: `free_allowance_cents`,
  `starting_credit_cents`, `billing_start` and `free_max_apps`. Spec:
  [app-funding](openspec/specs/app-funding/spec.md),
  [monthly-bills](openspec/specs/monthly-bills/spec.md),
  [account-credit](openspec/specs/account-credit/spec.md),
  [billing-api](openspec/specs/billing-api/spec.md),
  [billing-ui](openspec/specs/billing-ui/spec.md),
  [audit-log](openspec/specs/audit-log/spec.md)
- **Account SSH keys are the SSH credential.** A user registers SSH public keys
  on their account; they are owned by the user, scoped to no deployment, and are
  what authenticates every SSH connection. Adds are owner-only even for
  administrators, and a key is addressed by its `SHA256:` fingerprint. Spec:
  [ssh-key-api](openspec/specs/ssh-key-api/spec.md),
  [ssh-key-data-model](openspec/specs/ssh-key-data-model/spec.md) · Rationale:
  [account-ssh-keys](openspec/changes/archive/2026-08-28-account-ssh-keys/design.md)
- **SSH routing and authentication are resolved per connection.** The edge
  (sshpiperd) asks the SSH auth resolver — `daemons/ssh-auth/`, a gRPC plugin —
  rather than reading cluster objects, so the reconciler owns nothing for this
  feature.
  Spec: [sftp-edge-routing](openspec/specs/sftp-edge-routing/spec.md),
  [ssh-chart-contract](openspec/specs/ssh-chart-contract/spec.md),
  [ssh-auth-resolver](openspec/specs/ssh-auth-resolver/spec.md) · Rationale:
  [ssh-grpc-auth-plugin](openspec/changes/archive/2026-08-30-ssh-grpc-auth-plugin/design.md),
  [ssh-auth](daemons/ssh-auth/README.md)
- **One SSH sidecar for every product, and a product declares one thing: its
  session root.** The `ssh-sidecar` library chart
  (`products/_lib/ssh-sidecar-chart`) renders the platform's own image
  (`products/_lib/ssh-sidecar-image`) for every deployment that has SSH access
  at all. `volume:/<path>` roots a session at a read-only mount of the data the
  product exposes; `app-container` roots it at the filesystem the tenant's code
  runs in. **Data-bearing products declare a volume root (App Studio: its
  project directory); `custom` declares `app-container`**, and a product that
  declares nothing renders no sidecar and is not routable. Spec:
  [ssh-chart-contract](openspec/specs/ssh-chart-contract/spec.md),
  [ssh-sidecar-image](openspec/specs/ssh-sidecar-image/spec.md),
  [ssh-session-dispatcher](openspec/specs/ssh-session-dispatcher/spec.md) ·
  Rationale:
  [unified-ssh-sidecar](openspec/changes/archive/2026-09-03-unified-ssh-sidecar/design.md)
- **The `-ssh` Service naming convention is shared between the charts and the
  resolver, and neither may change it alone.** The edge derives a deployment's
  upstream address as `<release>-ssh.<namespace>.svc` by string convention; that
  is the name every product chart renders. The coupling is invisible from both
  sides — the resolver never validates the Service, and nothing in a chart's own
  release consults it — so a unilateral change produces deployments that
  authenticate and then reach nothing. `daemons/ssh-auth/convention_test.go`
  renders both session roots and asserts the two agree; it is the only thing
  that fails when one side moves. Moving it costs a maintenance window with the
  fleet unroutable in between.
- **Vars are the single channel into a pod's environment.** A deployment's
  `vars` become environment variables in its container;
  `deployment.user_values_json` configures the **chart**, not the process, and
  nothing fans one out into the other. Which channel a property takes is a
  marker on the one template schema (`x-caelus-target`); a var marked
  `x-caelus-sensitive` is write-only. Spec:
  [deployment-vars-api](openspec/specs/deployment-vars-api/spec.md),
  [deployment-vars-data-model](openspec/specs/deployment-vars-data-model/spec.md),
  [deployment-vars-schema-routing](openspec/specs/deployment-vars-schema-routing/spec.md),
  [deployment-vars-reconciliation](openspec/specs/deployment-vars-reconciliation/spec.md) ·
  Rationale: [deployment-vars](openspec/changes/archive/2026-08-24-deployment-vars/design.md)
- **A deployment's database credentials are not vars.** The database password
  is platform-held and reaches the pod through a Kubernetes Secret the
  reconciler publishes; Helm values carry references only. Spec:
  [deployment-relational-storage](openspec/specs/deployment-relational-storage/spec.md),
  [tenant-database-cluster](openspec/specs/tenant-database-cluster/spec.md) ·
  Rationale: [relational-storage](openspec/changes/archive/2026-08-27-relational-storage/design.md)
- **Encrypted columns and the keyring.** Var values and database passwords are
  encrypted under one rotatable keyring; every encrypted column is declared in
  one registry, the API and `caelus worker` refuse to start when their keyring
  cannot cover what is stored, and `caelus db-worker` deliberately does not.
  `caelus keyring-rotate` re-encrypts every registered column — adding a new
  encrypted column means adding it to the registry, or a retired key strands it
  silently. Spec:
  [deployment-vars-data-model](openspec/specs/deployment-vars-data-model/spec.md)
  · Rationale:
  [relational-storage](openspec/changes/archive/2026-08-27-relational-storage/design.md)
- **Every account holds one permanent handle**, and every application it deploys
  is addressed at `<app>-<handle>.<tenant_domain>` (`freepod.app` in production,
  `dev.freepod.app` in development), a domain of its own so no tenant shares a
  site with the platform. The server completes a bare label beneath the owner's
  handle; clients treat the reported suffix as opaque. A handle is claimed once
  and never changed or released, not even on account deletion. Spec:
  [account-handle](openspec/specs/account-handle/spec.md),
  [account-handle-ui](openspec/specs/account-handle-ui/spec.md),
  [cli-handle-required](openspec/specs/cli-handle-required/spec.md),
  [hostname-validation](openspec/specs/hostname-validation/spec.md),
  [tenant-domain-edge](openspec/specs/tenant-domain-edge/spec.md) · Rationale:
  [flat-tenant-hostnames](openspec/changes/archive/2026-10-20-flat-tenant-hostnames/design.md)
- **One platform certificate serves Freepod and every tenant hostname**: the
  store's default certificate covers `freepod.eu` and both tenant domains, with
  their wildcards, issued over DNS-01 in two zones. The store and that
  certificate are **cluster singletons shared by dev and prod**, so a change to
  them is never environment-scoped. Spec:
  [freepod-tls-termination](openspec/specs/freepod-tls-termination/spec.md),
  [platform-tls-store](openspec/specs/platform-tls-store/spec.md)
- **The API refuses `freepod` CLIs older than `MIN_CLIENT_VERSION`** with 426,
  on every route. Raise the constant in the same change as any backend change a
  released client cannot survive. Spec:
  [client-version-gate](openspec/specs/client-version-gate/spec.md)
- Products are either **curated** (declared in `products/catalog/<slug>/<slug>.yaml`,
  reconciled into the database on rollout, and read-only through the API, CLI,
  and admin UI apart from `visibility`) or **non-curated** (database-authored).
  Only `CatalogReconciler` writes `product.curated` and `product.slug`.
  Moving existing deployments to a new template is an administrator action (the
  admin deployment dialog renders the canonical schema); a tenant's Edit dialog
  stays on its deployment's template. So a field newly made required on an
  existing product MUST carry a `default`, or every older deployment's upgrade
  is blocked until someone fills it in by hand. Spec:
  [product-catalog-format](openspec/specs/product-catalog-format/spec.md),
  [catalog-reconciliation](openspec/specs/catalog-reconciliation/spec.md),
  [curated-product-governance](openspec/specs/curated-product-governance/spec.md) ·
  Rationale:
  [curated-product-catalog](openspec/changes/archive/2026-08-03-curated-product-catalog/design.md)
- **Curated products are kept current by an agent the platform hosts.**
  `ops/upgrader/` runs the upgrade skill (`products/UPGRADING/SKILL.md`) once per
  curated product each night, each in a fresh session and a fresh clone of
  `master`, and opens one reviewed pull request per product. It is an ordinary
  Freepod `custom` deployment on the owner's account rather than a platform
  component, and it imports nothing from `api/`. Spec:
  [product-upgrade-service](openspec/specs/product-upgrade-service/spec.md),
  [product-upgrade-runs](openspec/specs/product-upgrade-runs/spec.md),
  [product-upgrade-history](openspec/specs/product-upgrade-history/spec.md),
  [product-upgrade-dashboard](openspec/specs/product-upgrade-dashboard/spec.md),
  [product-upgrade-guardrails](openspec/specs/product-upgrade-guardrails/spec.md),
  [product-upgrade-notifications](openspec/specs/product-upgrade-notifications/spec.md),
  [product-upgrade-skill](openspec/specs/product-upgrade-skill/spec.md) ·
  Rationale:
  [product-upgrade-service](openspec/changes/archive/2026-09-17-product-upgrade-service/design.md),
  [ops/upgrader/README.md](ops/upgrader/README.md)
- **A deployment is stopped or started beside its releases, not through
  them.** Power is a second append-only ledger, `deployment_power`, with
  nullable desired and applied pointers on the deployment (null is running),
  changed only while the deployment is `ready`. The reconciler is a rollout
  only when the applied release differs from the desired one; every apply
  renders the desired power, so a release applied to a stopped deployment stays
  stopped. The stopped render is a post-renderer mode (`--render=stopped`):
  workloads at 0 replicas owned by Helm, then a sweep scales anything left to
  0, and the deployment's own hostname is routed through a per-release
  ExternalName Service to the environment's API, whose outermost middleware
  (`app/parking.py`) answers every request for a host that is not the
  platform's own with the 503 parking page and never reaches a route. Catalog
  charts may render no Helm hooks. A `maintenance` stop is set and lifted
  only by the platform: while it holds, start and update are refused
  (`under_maintenance`), and lifting it restores the power before it. A
  `payment` stop is set and lifted by the billing worker, and only start is
  refused (`not_startable`). Spec:
  [deployment-power-data-model](openspec/specs/deployment-power-data-model/spec.md),
  [deployment-power-api](openspec/specs/deployment-power-api/spec.md),
  [deployment-power-reconciliation](openspec/specs/deployment-power-reconciliation/spec.md),
  [parking-page](openspec/specs/parking-page/spec.md),
  [cli-power](openspec/specs/cli-power/spec.md),
  [deployment-power-ui](openspec/specs/deployment-power-ui/spec.md) ·
  Rationale: [stop-and-start-deployments](openspec/changes/archive/2026-11-06-stop-and-start-deployments/design.md),
  [migrate-deployment-storage](openspec/changes/archive/2026-11-14-migrate-deployment-storage/design.md)
- **Storage class.** A deployment records the StorageClass its volumes are
  provisioned on when it is created (`deployment.storage_class`, the
  environment's `CAELUS_STORAGE_CLASS`, which must be in its
  `CAELUS_STORAGE_CLASSES`), and nothing through the API changes it. The
  post-renderer applies it (`--storage-class`) to every claim with
  `ReadWriteOncePod`; null leaves the chart's volumes untouched. After
  every successful Helm run the reconciler marks the claims for Helm to keep
  (`keep_volumes`), so only removing the app deletes one. Spec:
  [deployment-storage-class](openspec/specs/deployment-storage-class/spec.md),
  [storage-chart-contract](openspec/specs/storage-chart-contract/spec.md) ·
  Rationale: [deployment-storage-class](openspec/changes/archive/2026-11-11-deployment-storage-class/design.md),
  [migrate-deployment-storage](openspec/changes/archive/2026-11-14-migrate-deployment-storage/design.md),
  [default-storage-class](openspec/changes/archive/2026-11-15-default-storage-class/design.md)
- **Storage limits.** A deployment records a limit for each kind of storage it
  has: disk, database and objects. Limits only go up, through
  `PATCH …/storage-limits`, which reconciles without a restart. The disk is the
  one claim a catalog file names in `product.disk_claim`, and its chart may use
  the limit (`caelus.plan`) for nothing but that claim's size. `caelus db-worker`
  keeps the last size of each in `deployment_storage` and emails the owner at 80%
  and when it is full (`app/services/storage.py`). Spec:
  [deployment-storage-limits](openspec/specs/deployment-storage-limits/spec.md),
  [storage-fullness](openspec/specs/storage-fullness/spec.md),
  [storage-limits-ui](openspec/specs/storage-limits-ui/spec.md),
  [database-quota-enforcement](openspec/specs/database-quota-enforcement/spec.md)
- **"Sign in with Freepod" is an edge feature any chart can render, served by
  `daemons/app-auth/`** (Go): a Traefik forward-auth verifier and a broker on
  `login.<domain>`, the only party that talks to Keycloak for tenant apps (one
  client per environment, never one per app). A deployment opts in with
  `auth.enabled`, a user value (`custom`) or a template system value
  (`appstudio`); its chart then routes every request through the verifier,
  whose address the reconciler injects (`caelus.appAuth.verifyUrl`), and strips
  client-supplied identity headers. Sessions are host-bound cookies the app
  never sees. Any Freepod account may sign in unless the serving release has
  `auth.access: listed` (App Studio always does): then only the owner and the
  deployment's access list, kept in the platform database and edited through
  the API without a redeploy; the verifier re-reads it at most every 30
  seconds. `preview-<label>.<rest>` signs in as the deployment at
  `<label>.<rest>`. The broker is also an **OpenID Provider** (issuer
  `https://login.<domain>`) for apps that speak OIDC rather than read headers:
  a deployment whose template declares `auth.oidc.redirectPaths` and that has
  `auth.protocol: oidc` is a client with no client record, under its
  deployment ID, with a derived secret the reconciler publishes in a Secret
  (`caelus.oidc.secretName`); removing someone from such an app's list sends it
  a back-channel logout token, signed by the API. Ending a Keycloak SSO session
  signs that browser out of every app it signed in to: Keycloak tells app-auth,
  which refuses the browser's header-app sessions and sends each OIDC app a
  logout token for that session. A template's `auth.*` values
  are chart defaults a user value overrides, except `auth.oidc`, read from
  system values only; a template forces one by leaving it out of its user
  schema. Spec:
  [app-auth-verifier](openspec/specs/app-auth-verifier/spec.md),
  [app-auth-broker](openspec/specs/app-auth-broker/spec.md),
  [app-auth-chart-contract](openspec/specs/app-auth-chart-contract/spec.md),
  [app-auth-data-model](openspec/specs/app-auth-data-model/spec.md),
  [app-studio-access](openspec/specs/app-studio-access/spec.md),
  [app-oidc-provider](openspec/specs/app-oidc-provider/spec.md),
  [app-oidc-chart-contract](openspec/specs/app-oidc-chart-contract/spec.md),
  [app-access-list](openspec/specs/app-access-list/spec.md),
  [app-access-dialog](openspec/specs/app-access-dialog/spec.md),
  [app-sign-out](openspec/specs/app-sign-out/spec.md) ·
  Rationale: [app-authentication](openspec/changes/archive/2026-09-28-app-authentication/design.md),
  [app-auth-owner-and-preview](openspec/changes/archive/2026-10-16-app-auth-owner-and-preview/design.md),
  [app-oidc-provider](openspec/changes/archive/2026-10-26-app-oidc-provider/design.md),
  [app-access-list](openspec/changes/archive/2026-10-30-app-access-list/design.md),
  [app-session-logout](openspec/changes/archive/2026-11-01-app-session-logout/design.md),
  [daemons/app-auth/README.md](daemons/app-auth/README.md)
- **The platform's Go daemons ship in one image and are pinned per consumer.**
  Each is its own module under `daemons/` and becomes `/<directory>` in
  `ghcr.io/…/daemons`, which has no entrypoint: Terraform names the binary as
  the container `command` and pins each consumer's version separately, so one
  daemon's release never moves another. Adding a daemon is adding a directory.
  Spec: [daemons-image](openspec/specs/daemons-image/spec.md) · Rationale:
  [daemons-image](openspec/changes/archive/2026-10-07-daemons-image/design.md),
  [daemons/README.md](daemons/README.md)
- **Platform services never send mail themselves; they queue it.** A producer
  inserts one row per recipient in `notification_outbox`, in the transaction
  that causes it, with a Markdown body whose interpolated values it escapes
  (`app.services.notifications.md`). `daemons/notifier` is the only sender: it
  wakes on the table's LISTEN channel, renders Freepod's mail layout, and
  records each row as `sent`, `failed` or `suppressed`. Producer roles get
  INSERT on the producer columns only; `origin` is the inserting role. The
  notifier also adds the unsubscribe link, to kinds marked `unsubscribable`,
  and skips recipients who used it. Spec:
  [notification-outbox](openspec/specs/notification-outbox/spec.md),
  [notification-sender](openspec/specs/notification-sender/spec.md)
- **Feedback is sent from the page and triaged in Admin.** One Feedback tab,
  mounted at the app root, opens a dialog that sends a topic, a message, the
  page, a browser-side screenshot and the page's recent errors to
  `POST /api/feedback` (signed-in users only); each submission emails the
  environment's `CAELUS_FEEDBACK_EMAIL` through the outbox, and Admin →
  Feedback lists, shows and resolves them. Spec:
  [feedback-data-model](openspec/specs/feedback-data-model/spec.md),
  [feedback-api](openspec/specs/feedback-api/spec.md),
  [feedback-notification](openspec/specs/feedback-notification/spec.md),
  [feedback-widget](openspec/specs/feedback-widget/spec.md),
  [admin-feedback-panel](openspec/specs/admin-feedback-panel/spec.md) ·
  Rationale: [add-feedback](openspec/changes/archive/2026-11-26-add-feedback/design.md)
- Authentication: the API reads the caller from `X-Freepod-Email`,
  `X-Freepod-User` (Keycloak subject) and `X-Freepod-Credential`
  (`session` or `bearer`), which the platform edge (app-auth's verifier) sets
  in production and the frontend sets in local dev; the caller resolves to the
  user record bound to the subject, and an unbound record holding the email is
  adopted. It authorizes on `X-Freepod-Scope`, the caller's scopes (`*` for
  sessions and CLI tokens, unrestricted; missing means none): every route that
  resolves a caller declares the scopes that open it with
  `openapi_extra=requires(...)` (`app/scopes.py`), a route that declares none
  admits only `*`, and `tests/test_route_scopes.py` pins each declaration.
  Administrator rights need the `admin` scope too, through `deps.acts_as_admin`.
  A caller may act through a delegate (`X-Freepod-Delegate`,
  `deployment:<id>`), which reaches only the deployments in its selection:
  every route with `{deployment_id}` carries `deps.require_in_selection`, which
  `tests/test_route_scopes.py` enforces, and a route that names a deployment
  any other way must check the selection itself. `GET /api/me` is the session
  initialization endpoint. The CLI uses `CAELUS_USER_EMAIL` with an optional
  `--as-user` override. Spec:
  [platform-authentication](openspec/specs/platform-authentication/spec.md),
  [api-scopes](openspec/specs/api-scopes/spec.md),
  [deployment-selection](openspec/specs/deployment-selection/spec.md),
  [caller-identity-resolution](openspec/specs/caller-identity-resolution/spec.md),
  [user-endpoint-authorization](openspec/specs/user-endpoint-authorization/spec.md)

## Quick Start
Each project owns its own `.venv`, which uv resolves from the working
directory. There is no shared environment: run tooling through `uv run` from
the directory it belongs to.

### API (`api/`)
- `cd api/`
- Install deps: `uv sync`
- Run API: `uv run --no-sync uvicorn app.main:app --reload`
- Run CLI: `uv run --no-sync python -m app.cli --help`
- Tests: `uv run --no-sync pytest`
For details, see `api/README.md`.

### Client CLI (`cli/`)
- `cd cli/`
- Install deps: `uv sync`
- Run: `uv run freepod --help`
- Tests: `uv run pytest`
Targets the environment recorded in `.freepod.json` when run from a project,
and `prod` otherwise. `--env dev` overrides both; `FREEPOD_ENV=dev` only moves
the default for directories that hold no project, so it cannot pull a command
away from the environment its project lives on. For details, see
`cli/DEVELOPMENT.md` — the invariants, the platform contracts, and the
reasoning. `cli/README.md` is the package's PyPI landing page, written for end
users; keep internals out of it.

Published to PyPI as `freepod`, on its own release cadence: bump
`__version__` in `cli/src/freepod/__init__.py` — the single source, which
`pyproject.toml` reads through Hatch — and push a `freepod-v*` tag. No commit
to `master` publishes the client. See `cli/DEVELOPMENT.md` § CI and releasing.

**Every change under `cli/` bumps `__version__` in the same change**, however
small: PyPI never accepts a version twice, so an unbumped change cannot be
released at all. Patch for fixes and internal changes, minor for new commands
or flags. The tag is still pushed separately, after merge.

### UI (`ui/`)
- `cd ui/`
- Install deps: `npm install`
- Run UI: `npm run dev`
- Build: `npm run build`
For details, see `ui/README.md`.

### Terraform (`tf/`)

The Terraform infrastructure is split into two independent root modules:

- `tf/app/`: Caelus application resources (API, UI, worker, OAuth2-proxy,
  Postgres, Garage). Uses Terraform workspaces for dev (`default`) and prod
  (`prod`) environment separation.
- `tf/deps/`: Shared singleton dependencies (Keycloak, Echo, monitoring). No
  workspaces; single instance shared across all environments.

Both deploy to the same k3s cluster. Deploy `tf/deps/` first, then
`tf/app/`. Each has its own `secrets.auto.tfvars` (gitignored).

Use `tofu` (OpenTofu), never `terraform`: state is encrypted and stored remotely.
It needs gitignored credentials; see "State" in `tf/README.md`.

For details, see `tf/README.md`, `tf/app/README.md`, `tf/deps/README.md`.

## Conventions
- Keep CLI and REST functionality in lockstep. **Exception**: the `caelus
  catalog` command group (`apply`, `curate`, `lint`), the long-running worker
  entry points (`caelus worker`, `caelus build-worker`, `caelus db-worker`,
  `caelus billing-worker`),
  `caelus keyring-rotate`, and `caelus registry-keygen` / `caelus
  registry-token` are intentionally CLI-only and require no REST equivalent.
  Conversely, feedback (`/api/feedback`) is intentionally REST- and UI-only:
  it is sent from a page and triaged by reading screenshots, neither of which
  has a terminal form; its rules live in `app/services/feedback.py`. So is
  `/api/unsubscribe`, which serves the link in an email.
  These are operator and build tooling rather than tenant-facing surface —
  `catalog apply` is invoked by an init container during rollout, `lint` runs in
  CI with no database, the workers are processes rather than requests,
  `keyring-rotate` is a maintenance sweep an operator runs while rotating an
  encryption key, and the registry commands generate a key and mint a seeding
  token where the signing key already is. The write guards they depend on live in
  `api/app/services/`, so REST, CLI, and the admin UI still enforce identical
  rules and no parity gap is introduced.
- Put all DB/ORM logic in `api/app/services/` and call from API + CLI (DRY).
- Build logs are stored as `bytea`, not text, and served as raw bytes:
  container output is tenant-controlled and may contain invalid UTF-8 or NUL
  bytes, which Postgres `text` cannot store at all. Do not decode it on the
  way in or out.
- Prefer nested routes:
  - Templates under products: `/products/{product_id}/templates`
  - SSH keys under users: `/users/{user_id}/ssh-keys`, one key addressed by its
    `SHA256:` fingerprint as a **path-converter** segment
  - Deployments under users: `/users/{user_id}/deployments`
  - Releases under deployments:
    `/users/{user_id}/deployments/{deployment_id}/releases`, addressed by the
    per-deployment release **number** rather than the `uuid4`
  - Builds under users: `/users/{user_id}/builds`
  - Vars under deployments, by **phase** and key:
    `/users/{user_id}/deployments/{deployment_id}/vars/{phase}[/{key}]`. The
    phase (`runtime`, the only one so far) is a path segment because it is part
    of a var's identity, not a filter over a set — and it is a phase, never an
    environment: a staging app is its own deployment.
- Git worktrees live at /workspace/trees/<branch-name>. Create with:
  `git worktree add /workspace/trees/<name> -b <name>`.

## Documentation Layering

OpenSpec is the source of truth for behavior and for the reasoning behind it.
Prose docs point at it; they do not restate it.

- `openspec/specs/<capability>/spec.md` — **what must be true**. Requirements
  and scenarios. Normative.
- `openspec/changes/archive/<date>-<slug>/design.md` — **why it is that way**:
  the decision, the alternatives weighed, the measurements. Archive paths are
  dated and immutable, so link them directly.
- READMEs and `cli/DEVELOPMENT.md` — **how to work with the code today**: how
  to run, test and operate it, the codebase map, troubleshooting, and
  narrative that spans several capabilities.
- `.agents/skills/<name>/SKILL.md` — **repo-maintained agent skills**: the
  procedure an agent follows for a recurring task. Harness-agnostic; check
  here for a skill before starting such a task.

- `ui/docs/` — **the public user documentation** at `freepod.eu/docs/`: what
  a customer can do and what the platform guarantees, for two audiences —
  catalog app users (`apps/`) and developers using `freepod` (`developers/`).
  It describes the product, never the implementation. See § User
  Documentation.

Capability directories under `openspec/specs/` are not immutable the way
archive paths are: `openspec sync` can rename or merge them. Renaming or
merging a capability directory is a link-breaking operation — update the prose
links pointing at it in the same change.

When a feature was built through an OpenSpec change, its entry in a prose doc
is a terse orientation — a few sentences, enough that a reader knows the
feature exists and roughly what shape it has — followed by links:

````markdown
### Account SSH Keys

A user registers SSH public keys on their account. They are owned by the user
and scoped to no deployment; nothing consumes them yet.

Spec: [ssh-key-api](../openspec/specs/ssh-key-api/spec.md),
[ssh-key-data-model](../openspec/specs/ssh-key-data-model/spec.md) ·
Rationale: [account-ssh-keys](../openspec/changes/archive/2026-08-28-account-ssh-keys/design.md)
````

Do not restate requirements, endpoint tables, field lists, validation rules,
state transitions, error codes, or decision rationale that a linked document
already carries. If the linked document is wrong or unclear, fix it there.
A second copy is not a workaround, it is the failure mode this rule exists to
prevent: two texts that drift until neither can be trusted.

Anything that genuinely belongs in prose and nowhere else gets said once, in
one file, with the others linking to it.

Inline comments follow the same rule. Comment what the code does when that is
not obvious; cite the decision (`# D6`, or the capability name) instead of
re-explaining it. The design document holds the argument.

## User Documentation

`ui/docs/` is its own npm project (`npm start` serves it locally). It is
public and customer-facing, so it follows rules the internal docs do not:

- Neutral and factual. No marketing, mission statements, comparisons with
  other providers, or politics.
- Present tense only: document what exists. State limitations flatly; no
  "yet", no roadmap.
- Catalog pages say **app**; developer pages say **deployment**.
- Never mention internal environments, internal hostnames, or internal
  components (workers, reconcilers, charts, Kubernetes).
- No price lists: link to the pricing page. Approximate figures that help a reader
  estimate ("about €0.35 per month") are fine.
- Language-specific code goes in Docusaurus tabs (`<Tabs groupId="language" queryString>`)
  with Node.js, Python and Go, in that order (`node`, `python`, `go`), in a `.mdx`
  page. Run each snippet against a real deployment before publishing it.
- American English.
- Link to pages of the app (`/`, `/legal/…`, `/#pricing`) as `app:/path`, never as
  `https://freepod.eu/…` (always production) or `/path` (gets `/docs/` prepended).

Keep it current in the same change as the code:

- A change to `freepod` commands, options or help text: run `npm run
  cli:reference` in `ui/docs` and update any guide that shows the command.
  CI fails on a stale `developers/cli-reference.md`.
- A new product in `products/catalog/` needs `apps/products/<slug>.mdx`; the
  docs build reads the catalog directly and fails without one.
- The developer sidebar is listed explicitly in `ui/docs/sidebars/developers.ts`:
  add a new developer page there, or it builds but appears in no menu.
- A change to the developer runtime contract (port, replicas, networking,
  storage, limits) or to a user-visible UI flow: update the matching page.

## Database & Migrations
- Migrations: Alembic in `api/alembic/` with `alembic.ini`.

## Testing
- API tests use FastAPI `TestClient` against a real Postgres database that
  `tests/conftest.py` creates and migrates with the Alembic chain, then
  empties before every test. It needs `CAELUS_TEST_DATABASE_URL` (already
  set by `docker-compose.yml`) and a user holding `CREATEDB`; a run without
  a reachable Postgres fails rather than skipping. It runs on eight
  `pytest-xdist` workers, each with its own database; `-n 0` runs serially.
  See `api/README.md` § Testing.
- CLI tests use `typer.testing.CliRunner`.
- UI uses Vite with Vitest + Testing Library (`cd ui && npm test`).

## Quality
- Validate inputs; return stable errors. When several conditions share a status
  code, give the exception a `code` and let `app/api/util.py` emit it, so
  clients branch on an identifier rather than on prose. Anything without one
  keeps the plain `{"detail": ...}` body.
- Write tests for all new behavior.
- No secrets in code.

## Comments
Do NOT add explanatory inline comments to code. Only comment on non-obvious 'why', never 'what'.
Never duplicate a docstring or restate the line below it. If you find yourself writing a comment
for a self-evident line, delete it.

## Commit Messages
- Follow standard Git commit message style:
  - Short imperative subject line, followed by an empty line.
  - Wrap all lines at 78 characters max.
- **Quote the whole command** – wrap the entire `git commit` call in single quotes (or use `-F <file>`).
  ```bash
  git commit -m 'subject line' -m $'body line 1\nbody line 2…'
  ```
- **Escape back‑ticks/quotes** – never place unescaped `` ` `` or " " inside a `-m` argument; use `\\` or `$'…'` quoting.
- **Check exit status** – after `git commit …` verify `$? == 0`; on error abort and report before retrying.
- Explain why and what changed in the body.

## UI Conventions
- Extract React components into focused, single-responsibility files under
  `ui/src/components/`. Avoid inlining complex functionality into page-level
  components (`Dashboard.tsx`, `Admin.tsx`).
- Form field components with specialized behavior (e.g., `HostnameField`)
  should be their own component files, not inlined into the form.
- Schema-driven fields in `UserValuesForm` can be overridden by matching on
  `field.title` (case-insensitive) and rendering a custom component instead
  of the default `<TextField>`.
- `UserValuesForm` partitions its submission by each field's `target`:
  chart values through `onChange`, runtime vars through `onVarsChange`. A
  sensitive field renders empty and submits **no entry at all** when untouched
  — an empty string is a real value and would wipe the stored secret.
- `UserValuesForm` hides a field the schema's root conditionals mention until
  a branch mentioning it applies, and a hidden field submits nothing. Spec:
  [deploy-dialog-shared](openspec/specs/deploy-dialog-shared/spec.md).

## Contribution Checklist
- Update or add tests for new behavior.
- Keep API + `caelus` CLI parity (same features and validations).
- Extract a UI component before duplicating it. `SectionSidebar` and
  `CopyButton` exist because a second copy was about to.
- Any change under `cli/` bumps `freepod.__version__` (see § Client CLI).
- When an API contract changes, check whether `freepod` (`cli/`) depends on it.
  It ships on its own cadence, so it must learn values from the platform at
  runtime rather than embedding them — a constant baked into the client is
  wrong the first time the platform retunes it.
- Update migrations for schema changes.
- Update `ui/docs/` when user-visible behavior changes (§ User Documentation).
- When behavior changes, the spec is the update that matters. Touch
  api/README.md, ui/README.md, cli/DEVELOPMENT.md, tf/README.md or AGENTS.md
  only when the *workflow* changes — how to run, build, test or operate the
  thing — or to add a new capability's terse entry and links per
  § Documentation Layering. Prose that restates a spec is a regression, not a
  doc update. `cli/README.md` changes only when the end-user surface does — it
  ships to PyPI as the package's landing page.
