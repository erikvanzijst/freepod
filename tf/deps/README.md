# Shared Dependencies

This Terraform project manages cluster-wide singleton services that are
shared across all Caelus environments (dev and prod). It has its own
independent state and does not use Terraform workspaces.

## What It Creates

- `keycloak` namespace, deployment, Postgres database, PVC, service, ingress.
  Keycloak runs a **custom image** (`var.keycloak_image`) with the Freepod
  login/account/email theme baked in — see [Keycloak theming](#keycloak-theming).
- The **`freepod` Keycloak realm** and its clients, client scopes and groups,
  declared as Terraform in `keycloak-config/` — see
  [Keycloak configuration](#keycloak-configuration).
- `echo` namespace, deployment, service, ingress
- `mx` namespace (`mx/`): a [Maddy](https://maddy.email) inbound MX for
  `freepod.eu` at `mx.freepod.eu`. Every address in the domain is delivered to
  one mailbox (`mx_account`), served over IMAPS on :993. It accepts SMTP on :25
  for `freepod.eu` only and has no submission port; outbound mail leaves through
  the `mailer` relay. Both ports enter through Traefik's `smtp` and `imaps` entry
  points: SMTP with PROXY protocol, so Maddy sees the sender's address for SPF and
  DMARC, and IMAPS passed through with its TLS intact.
- `ipv6-relay` namespace (`ipv6-relay/`): HAProxy on the host network of every
  node labeled `caelus.dev/edge=true`, the cluster's IPv6 entry points. It
  binds `[::]:80`/`:443` and relays to the Traefik pods with PROXY protocol, and
  `[::]:22`/`:23` to the prod/dev sshpiper Services. A second container checks the
  nftables table `ip6 freepod_edge` on the node every minute and restores it if
  it is missing or outdated.
  The table drops IPv6 arriving on the uplink, or on the VMAC holding the
  floating address, unless it is a reply, ICMPv6,
  link-local or ULA, or bound for a relayed port or Tailscale. The node's own sshd must not listen on `[::]:22`; on Ubuntu
  that is an `ssh.socket` drop-in setting `ListenStream=0.0.0.0:22`. Never
  enable Ubuntu's `nftables.service`: its `/etc/nftables.conf` begins with
  `flush ruleset`, which removes the k3s and Tailscale rules.
- `monitoring` namespace with the cluster-wide observability stack (Loki +
  Alloy, Prometheus + node-exporter + kube-state-metrics + Alertmanager,
  Grafana) — see [Monitoring stack](#monitoring-stack).
- `ceph-csi` namespace (`ceph-csi/`): the Ceph RBD CSI driver and one
  StorageClass per pool on an external Ceph cluster — see
  [Block storage](#block-storage).
- The `gvisor` RuntimeClass (`sandbox/`): tenant-code pods that name it run
  inside a gVisor sandbox on the nodes labeled `caelus.dev/gvisor=true` — see
  [Sandboxed runtime](#sandboxed-runtime).
- TLS passthrough (`tls-passthrough/`): Traefik hands the TLS connections whose SNI
  belongs to another host on the LAN to that host, untouched, with PROXY protocol
  v2 so it keeps the client's address. The hosts and their domains come from
  `var.tls_passthrough`, set in `secrets.auto.tfvars`; Traefik matches these TLS
  TCP routers before its HTTPS routers. Port 80 needs no route: freepod's
  catch-all redirects any host to HTTPS.
- `caelus-tls` namespace (`tls/`) holding the platform certificate and the
  `TLSStore/default` Traefik serves from, plus `TLSOption/default`: TLS 1.2+
  with only AEAD (GCM, ChaCha20) ECDHE suites. One certificate covers `freepod.eu`
  and the tenant domains `freepod.app` and `dev.freepod.app`, with their
  wildcards, issued over DNS-01 through deSEC. The store is platform-owned rather
  than rendered by the Traefik release, and Traefik is pinned to this namespace
  with `providers.kubernetesCRD.defaultTLSResourcesNamespace` — a `default` store
  anywhere else is then ignored instead of making Traefik honour none of them.
  Terraform owns the store and declares its membership list empty. Spec:
  [platform-tls-store](../../openspec/specs/platform-tls-store/spec.md),
  [freepod-tls-termination](../../openspec/specs/freepod-tls-termination/spec.md)
  · Rationale:
  [per-user-tls-certificates](../../openspec/changes/archive/2026-09-08-per-user-tls-certificates/design.md)

## Prerequisites

- Terraform `>= 1.0`
- Access to the Kubernetes cluster via `../../k8s/kubeconfigs/dev-k3s.yaml`

## Configuration

Create `secrets.auto.tfvars` (gitignored):

```hcl
keycloak_admin_password = "replace-with-actual-password"

# Sign in with Google: the OAuth web client in the Google Cloud console
# (see "Sign in with Google" under Keycloak configuration)
google_client_id     = "....apps.googleusercontent.com"
google_client_secret = "GOCSPX-..."

# Mailer relay's upstream SMTP account (Scaleway Transactional Email)
smtp_host     = "smtp.tem.scaleway.com"
smtp_port     = "587"
smtp_username = "<scaleway-project-id>"
smtp_password = "<scaleway-api-secret-key>"

# Inbound mail: the catch-all mailbox and its IMAP password hash
# (docker run --rm -i foxcpp/maddy:0.9.6 hash, then type the password)
mx_account       = "someone@freepod.eu"
mx_password_hash = "bcrypt:$2a$10$..."

# TLS: DNS-01 issuance through deSEC for freepod.eu and freepod.app (a token
# whose policies allow TXT RRsets in those two zones only)
desec_api_token   = "replace-with-actual-token"
letsencrypt_email = "ops@example.com"

# Monitoring stack
grafana_admin_password = "replace-with-actual-password" # break-glass local admin
alert_email_to         = "ops@example.com"              # Alertmanager recipient

# Block storage: the external Ceph cluster (`ceph fsid`, monitor addresses) and
# one cephx key per pool client (`ceph auth print-key client.<name>`)
ceph_cluster_id = "<fsid>"
ceph_monitors   = ["<host>:6789", "<host>:6789", "<host>:6789"]
ceph_user_keys = {
  "freepod"     = "<key>"
  "freepod-dev" = "<key>"
}

# Unbound exporters, one per resolver; the key becomes the `instance` label
unbound_exporter_targets = {
  "unbound-1" = "<host>:9167"
}

# Uptime heartbeats: healthchecks.io ping URL per check in main.tf's module.uptime
uptime_ping_urls = {
  freepod-eu  = "https://hc-ping.com/<uuid>"
  freepod-app = "https://hc-ping.com/<uuid>"
}
```

Grafana's OIDC client ID and secret are **not** configured here. The `grafana`
client is Terraform-managed (see [Keycloak configuration](#keycloak-configuration)),
so `module.prometheus` reads them straight from `module.keycloak_config`.

The monitoring stack needs no external SMTP credentials: Alertmanager relays
email through the in-cluster `mailer` service.

## Deploy

```bash
cd tf/deps
terraform init
terraform apply
```

## Monitoring stack

A **cluster-wide** observability stack in the `monitoring` namespace, shared by
all Caelus environments (it is *not* duplicated per env). Modules:

- `loki/` — Loki (SingleBinary, filesystem-backed, ~10Gi PVC) + a Grafana Alloy
  DaemonSet that ships every pod's logs to Loki, including parsed Traefik
  access logs. **Retention is enforced** — see below.

  > **The `namespace`, `instance` and `release_id` stream labels are a contract,
  > not operator convenience.** The Caelus API builds every LogQL selector for
  > `freepod log` out of exactly those three: `namespace` is the per-user
  > namespace, `instance` is `deployment.name` (the Helm release name), and
  > `release_id` comes from the `caelus.dev/release-id` pod label that every
  > product chart renders on its application pods. Renaming or dropping any of
  > them breaks a user-facing feature, not a dashboard. A pod without the
  > release label collects exactly as before, with no `release_id` and no
  > error, which is how every platform pod and every product datastore behaves.
  >
  > Retention is `limits_config.retention_period` plus
  > `compactor.retention_enabled`. Note that `compactor.replicas` at the top
  > level is **inert** in SingleBinary mode — the chart only renders that
  > StatefulSet when `deploymentMode` is `Distributed`, and the compactor
  > already runs in-process under `-target=all`. Raising it would start a
  > second compactor competing over the same filesystem store. Enabling
  > retention without `compactor.delete_request_store` is a hard startup
  > `CONFIG ERROR`.
  >
  > Alloy's pipeline is `loki/config.alloy`; the live copy is the `alloy` ConfigMap, and each
  > pod's UI (`kubectl -n monitoring port-forward ds/alloy 12345`) shows the component graph.
- `prometheus/` — the `prometheus-community/prometheus` chart (bundles
  node-exporter for node CPU/mem/net/disk, kube-state-metrics for workload
  state, and Alertmanager), plus **Grafana** (mirrors the homelab layout). A
  forked `prometheus/scrape_configs.yaml` drops high-cardinality control-plane
  histogram buckets for the single node, and takes per-container CPU and memory
  usage from the kubelet's `/metrics/resource` instead of cAdvisor, so OpenCost
  also meters gVisor-sandboxed pods — **reconcile it when bumping the chart
  version**.
- `uptime/` — one CronJob per [healthchecks.io](https://healthchecks.io) check,
  every minute: it requests the check's public URL through the public edge
  (2xx/3xx is up) and pings `<ping URL>/<curl exit code>`. A failing site
  reports a failure right away; a cluster that stops running jobs goes quiet,
  and the check times out. An `ipv6` probe requests its URL over IPv6 only,
  from a node's host network; the connection stays on the local network,
  so it does not cover the router or the upstream route. Probes run on the
  system nodes, except those given another `node_pool`. Ping URLs live in
  `uptime_ping_urls`.

Runtime dependencies on other `tf/deps` singletons:

- **`keycloak`** — Grafana authenticates via OIDC and whitelists users by
  Keycloak group (see bootstrap below).
- **`mailer`** — Alertmanager delivers alert email through
  `smtp.mailer.svc.cluster.local:25` (no external SMTP secrets here).

### Access

Only **Grafana** is exposed, at `https://grafana.freepod.eu` (bare Traefik
ingress, no forward-auth — Grafana runs its own Keycloak login).

Prometheus and Alertmanager are **ClusterIP only** — reach them with
`kubectl port-forward`:

```bash
kubectl -n monitoring port-forward svc/prometheus-server 9090:80        # Prometheus UI → http://localhost:9090
kubectl -n monitoring port-forward svc/prometheus-alertmanager 9093:9093 # Alertmanager  → http://localhost:9093
```

### Grafana OIDC (Terraform-managed)

Nothing to bootstrap by hand. The `grafana` client, the
`freepod-observability` group and the `groups` client scope with its
group-membership mapper are all declared in `keycloak-config/` — see
[Keycloak configuration](#keycloak-configuration). `module.prometheus` reads
the client ID and generated secret directly from `module.keycloak_config`, so
no Grafana OIDC secret is maintained by hand.

Granting Grafana access is pure group membership: add the user to
`freepod-observability` in the Keycloak admin console. No Terraform apply.

Two settings that look optional but are not, both in
`prometheus/grafana.tf`:

- `groups_attribute_path = "groups"` — Grafana's `extractGroups()` returns an
  empty list without it, so the `groups` claim is never read and every login
  is rejected as "not a member of one of the required groups".
- **No `use_pkce`**, matched by no `pkce_code_challenge_method` on the
  `grafana` client. Grafana only sends a code challenge when `use_pkce` is
  true; setting the client attribute alone makes PKCE mandatory at Keycloak
  and fails every Grafana login. Enable both together or neither.

## Floating address

The API server and all ingress share one IPv4 and one IPv6 address that moves
between the server nodes. keepalived on each server, configured with the hosts
rather than here, runs one VRRP instance. The master puts both addresses on a
macvlan interface with the VRRP virtual MAC (`00:00:5e:00:01:<virtual router id>`),
so the router and the rest of the LAN see one device wherever the addresses live.
The instance doesn't preempt: the addresses move when their node fails, or its
ingress check does, but not back when a node recovers. The check looks for a local
Traefik and the IPv6 relay only, so a k3s restart doesn't move the addresses.

The node holding the addresses must serve every port on them, so the servers are
edge nodes, and every ingress path has to work from any edge node: none may depend
on a pod that runs on a single node. Nothing binds the floating addresses:

- Traefik's and sshpiper's Services list the IPv4 address under `externalIPs`, so
  kube-proxy on every node routes it. Traefik's `externalTrafficPolicy: Local`
  keeps the client's source address. The Services are of type `ClusterIP`: nothing
  needs a load balancer to assign an address. Kubernetes has deprecated `externalIPs`
  and plans to turn it off by default in 1.40 at the earliest, and to remove it in
  1.43 at the earliest: replace it before a k3s upgrade gets there.
- The IPv6 relay binds `[::]`, and k3s listens on every address.

Replies to the router and beyond leave with the virtual MAC: routed by source
address, or by a connection mark for connections kube-proxy forwards to pods.
Replies to the rest of the LAN leave from the node's own interface. The
`ipv6-relay` firewall covers the virtual MAC's interface as well as the uplink, so
only the relayed ports are open on the floating IPv6 address.

The IPv4 address must be outside the LAN's DHCP range. Every server lists it under
`tls-san`, so the serving certificate covers it, and pins its own `node-ip`, so
k3s never takes the floating address for the node's IP. Both go in
`/etc/rancher/k3s/config.yaml`:

```yaml
node-ip: <the node's own address>
tls-san:
  - <the floating IPv4 address>
```

Joining servers and agents, kubeconfigs and the Terraform providers use
`https://<the floating IPv4 address>:6443`. Once joined, k3s agents reach the
servers through their own client-side load balancer, so they don't depend on the
floating address.

## Block storage

`ceph-csi/` installs the [ceph-csi](https://github.com/ceph/ceph-csi) RBD driver
against a Ceph cluster that runs outside Kubernetes. `main.tf` maps each
StorageClass to an RBD pool and a cephx client scoped to that pool:
`ceph-freepod` provisions into `freepod`, `ceph-freepod-dev` into
`freepod-dev`. Volumes are ext4, mounted with `discard`, and can be expanded.
The node plugin tolerates every taint, so volumes mount on the tenant pool too.
`local-path` remains the cluster's default class.

Every node needs Linux 7.0 or newer and a shutdown unit that releases RBD
volumes before the network stops: [ceph-csi/README.md](ceph-csi/README.md).

## Sandboxed runtime

`sandbox/` declares the `gvisor` RuntimeClass. A pod that sets
`runtimeClassName: gvisor` runs inside a gVisor sandbox: a user-space kernel
between its containers and the host's. Charts opt in through their
`runtimeClassName` system value, which the catalog sets. The class pins its pods
to the nodes labeled `caelus.dev/gvisor=true` and tolerates the tenant pool's
taint. It declares no overhead: each sandboxed workload adds the sandbox's own
80Mi / 10m to its main container's requests and limits, because OpenCost prices
containers and would never bill a pod overhead. Every node gets
the runtime, but only labeled nodes run sandboxed pods, so they don't
drift onto a node just because it could run them. While no labeled node is
schedulable, sandboxed pods stay Pending; they never fall back to another node.

Spec: [tenant-sandbox-runtime](../../openspec/specs/tenant-sandbox-runtime/spec.md)
· Rationale:
[gvisor-tenant-sandbox](../../openspec/changes/archive/2026-11-04-gvisor-tenant-sandbox/design.md)

### Node setup

The runtime lives on the node, outside Terraform. Every node gets it, so the
nodes stay alike; a node runs sandboxed pods only once step 5 labels it.

1. Install a pinned gVisor release (the tarball holds `runsc`,
   `containerd-shim-runsc-v1` and `gvisor-bin/`; keep them side by side):

   ```bash
   URL=https://storage.googleapis.com/gvisor/releases/release/20261026/x86_64
   curl -fsSLO $URL/gvisor.tar.zstd && curl -fsSLO $URL/gvisor.tar.zstd.sha512
   sha512sum -c gvisor.tar.zstd.sha512
   sudo tar --zstd -xf gvisor.tar.zstd -C /usr/local/bin
   ```

2. Register it with k3s's containerd by extending the generated config, in
   `/var/lib/rancher/k3s/agent/etc/containerd/config-v3.toml.tmpl`:

   ```toml
   {{ template "base" . }}

   [plugins.'io.containerd.cri.v1.runtime'.containerd.runtimes.runsc]
     runtime_type = "io.containerd.runsc.v1"

   [plugins.'io.containerd.cri.v1.runtime'.containerd.runtimes.runsc.options]
     TypeUrl = "io.containerd.runsc.v1.options"
     ConfigPath = "/etc/containerd/runsc.toml"
   ```

3. Configure the sandbox in `/etc/containerd/runsc.toml`. `systemd-cgroup`
   matches the kubelet's cgroup driver, so each sandbox is accounted to its
   pod's cgroup. `allow-suid` makes exec honor setuid/setgid bits as Linux
   does, which runsc otherwise ignores, so `sudo` and `su` work inside a
   sandbox. Elevation stays within the sandbox, and a pod with
   `allowPrivilegeEscalation: false` still cannot elevate.

   ```toml
   [runsc_config]
     systemd-cgroup = "true"
     allow-suid = "true"
   ```

   The shim reads this file for every new sandbox. A change takes effect when
   a pod is recreated, without a restart of k3s.

4. Restart k3s (`k3s-agent` on an agent, `k3s` on a server). Running
   containers survive the restart. Check with `runsc --version` and by finding
   the `runsc` runtime in
   `/var/lib/rancher/k3s/agent/etc/containerd/config.toml`.

5. On a node that should run sandboxed pods, add `caelus.dev/gvisor=true` to
   `node-label` in `/etc/rancher/k3s/config.yaml`. k3s applies `node-label`
   at registration and on every start, but only adds labels, never removes
   them. To label a running node without a restart, also run
   `kubectl label node <node> caelus.dev/gvisor=true`; to take the label away,
   remove it from the config and `kubectl label node <node> caelus.dev/gvisor-`.

To upgrade, extract a newer release over the old one. A running sandbox keeps
the binary it started with until its pod restarts.

## Keycloak configuration

The `freepod` realm — the realm Freepod end users authenticate against — is
declared as Terraform in `keycloak-config/`, using the `keycloak/keycloak`
provider. This is separate from the `keycloak/` module, which deploys the
Keycloak *server*; `keycloak-config/` configures what runs inside it.

What it manages:

- The `freepod` realm: registration open, email verification required,
  self-service password reset, the `freepod` login/email/account themes, and
  SMTP pointed at the in-cluster mailer relay.
- `freepod-prod` and `freepod-dev`, the per-environment API audiences. They
  sign nobody in: no flow is enabled and no redirect URI is registered.
- `freepod-apps-prod` and `freepod-apps-dev`, app-auth's broker clients, which
  sign users in to the dashboard and to tenant apps. The dev one also carries
  `groups`, so the broker admits only `freepod-dev` members to dev.
- `grafana`.
- Public clients `freepod-cli-prod` and `freepod-cli-dev` for external API
  clients: no secret, PKCE `S256` required, device authorization grant on,
  loopback redirect URIs.
- The `groups` client scope and its group-membership mapper.
- The `freepod-api-prod` / `freepod-api-dev` audience scopes, which put the
  environment's API audience (`freepod-prod` / `freepod-dev`) into a CLI
  access token's `aud` claim.
- Groups `freepod-dev` and `freepod-observability`.
- The `google` identity provider (Sign in with Google), below.

**Apply `tf/deps` before `tf/app`.** app-auth reads the realm's OIDC discovery
and signing keys at startup, so the realm, clients and scopes must exist
before the edge is configured to use them.

**Admin-console edits to any managed attribute are reverted on the next
`terraform apply`.** Change these in code.

Deliberately *not* managed, and safe to change by hand:

- **End-user accounts.** There is no `keycloak_user` resource. Users live in
  Keycloak's own Postgres, and self-registration causes no drift.
- **Group membership.** Terraform owns the groups, not who is in them.

### Sign in with Google

`keycloak-config/identity-providers.tf` registers Google on the realm, so every
client (both environments, the CLI, app-auth, Grafana) offers it on the login
page. The Google side is not in Terraform:

- **Where:** Google Cloud console, project `freepod`, Google Auth Platform.
  *Clients* holds the web client `Keycloak freepod realm`; *Branding* holds the
  consent screen (published and brand-verified, with the privacy policy and
  terms links pointing at `https://freepod.eu/legal/{privacy,terms}.md`, which
  Google's checker can read without running the SPA).
- **Credentials:** `google_client_id` / `google_client_secret` in
  `secrets.auto.tfvars`. Google shows a secret only once, at creation; to
  rotate, add a new secret to the client, update the tfvars, apply, then delete
  the old one.
- **Redirect URI:** `https://keycloak.freepod.eu/realms/freepod/broker/google/endpoint`,
  registered on the Google client. It is derived from the provider alias
  `google`, so renaming the alias breaks sign-in until the client is updated.

Behavior that is deliberate (openspec `keycloak-google-identity-provider`):

- `trust_email = true`: a first Google sign-in creates an account whose email
  is already verified.
- The stock `first broker login` flow: an email that already has an account
  must confirm the link and prove ownership (emailed link or password). Never
  switch to an auto-link flow; it lets a squatter's unverified account capture
  the real owner.
- `sync_mode = "IMPORT"`: Google attributes are copied once. `FORCE` would
  rewrite the email whenever the Google address changes, which moves the person
  to a new, empty Freepod account while the API resolves callers by email.

### Things that will bite you

- **`groups` is not a Keycloak built-in client scope.** None of Keycloak's
  default scopes carries group membership, so the scope and its mapper are
  declared here rather than merely attached. The mapper sets
  `full_path = false`, so the claim carries bare names (`freepod-dev`), which
  is what app-auth's platform group and Grafana compare against.
- **`basic` must stay in every client's default scopes.** It carries the
  mapper that puts `sub` into access tokens. The default-scope lists are
  authoritative, so dropping it strips the subject from CLI bearer tokens, and
  the API silently falls back to resolving callers by email.
- **The browser flow is a copy.** `keycloak-config/authentication.tf` binds
  `freepod browser`, a copy of the built-in `browser` flow with a condition
  that skips OTP after a passkey sign-in. Terraform tracks only that condition
  and the binding, not the copied steps, and Keycloak upgrades do not update
  the copy: after an upgrade, compare it with the new built-in flow.
- **The provider and the server move together.** Provider 5.8 and later need
  Keycloak 26 or newer; they send realm fields older servers reject.
- **The realm carries two destroy guards.** `prevent_destroy` guards the plan
  but only while the resource block exists in the configuration;
  `terraform_deletion_protection` is enforced by the provider at the delete
  call and survives the block being removed. Deleting the realm on purpose
  means clearing both.
- **The `freepod-api-*` audience scopes are load-bearing for authentication.**
  A Keycloak access token otherwise carries `aud: ["account"]` and names the
  requesting client only in `azp`, which the platform edge's audience check
  rejects.
  They are also what stops a dev token working on prod: both CLI clients
  register identical loopback redirect URIs, so `aud` is the only thing
  separating the environments. Never assign one environment's audience scope to
  the other's client, and never add them to `local.default_client_scopes` —
  that local is applied to every client, which would hand each one both
  audiences.
- **`kubectl rollout restart` is safe on the Keycloak deployment.** The
  `kubectl.kubernetes.io/restartedAt` annotation it writes is in
  `ignore_changes` (as on every deployment here), so the next apply does not
  restart the pod again. Keycloak does return `502 Bad Gateway` at the edge for
  roughly 25 seconds after the rollout reports Ready, so wait for
  `/realms/freepod/.well-known/openid-configuration` to answer before applying
  Keycloak provider resources.

### Reading client secrets

Secrets are generated by Keycloak and surfaced as outputs:

```bash
terraform output -raw freepod_apps_dev_client_secret   # -> tf/app app_auth_client_secrets "default"
terraform output -raw freepod_apps_prod_client_secret  # -> tf/app app_auth_client_secrets "prod"
```

The two root modules are deliberately not coupled with
`terraform_remote_state`; paste these into `tf/app/secrets.auto.tfvars`.

### Off-boarding a user

Disabling a user in Keycloak, or removing them from `freepod-dev`, ends their
access by itself, but not at once:

- A dashboard session lives on until its 12-hour lifetime ends. Disabling a
  user sends no logout to app-auth, so the session keeps working until then.
- A CLI or App Studio credential stops at its next token refresh, within
  5 minutes: a disabled user's refresh is refused, and a token without
  `freepod-dev` in `groups` is refused on dev with `403 insufficient_scope`.

For an immediate cut-off, in the admin console (realm `freepod`):

1. *Users* → the user → **Enabled** off, or *Groups* → **Leave**
   `freepod-dev`. This stops new sign-ins and token refreshes.
2. *Sessions* tab → **Sign out** (or *Sessions* → ⋮ → **Sign out** for each
   session). Keycloak sends app-auth a back-channel logout, which ends the
   dashboard session and the user's app sessions within seconds.

To check, open the dashboard as the user (or call `GET /api/me` with their
session cookie): it answers `401` once both steps are done.


## Keycloak theming

Keycloak's login, account console and transactional emails are themed to match
the freepod.eu landing page (dark "digital sovereignty" look, Fraunces/Schibsted
Grotesk type, gradient CTAs).

### Where the theme lives

```
keycloak/theme/freepod/
  login/     # FreeMarker + CSS: sign-in, register, reset, OTP, errors
  account/   # PatternFly-v4 SPA skin: profile / "Personal info" pages
  email/     # FreeMarker: password reset, verify email, admin actions
keycloak/provider/   # Java: the app a sign-in is for, for login/ and email/
```

Each type has its own `resources/` (the fonts are self-hosted per type, copied
from the UI's `@fontsource` packages — no Google Fonts calls). One stylesheet
per type rebrands every screen of that type, because all screens share the
type's `template.ftl`.

### App-branded sign-in

A sign-in that app-auth starts for an app leads with that app: its name and
icon, or for a `custom` app its hostname, with "on Freepod" beneath, and the
verification and password reset emails of that flow name it too, as does the
logout confirmation when the app signs out. app-auth passes the app in a
signed `freepod_app` parameter on the authorization and logout requests.
Keycloak keeps an authorization request's on the authentication session for
every page and email of the flow; the provider notes a logout request's on its
logout session itself. `keycloak/provider/` replaces Keycloak's FreeMarker login and email
providers with subclasses that verify it, with a key derived from the
requesting client's secret, and expose it to templates as `freepodApp`.
Unsigned or forged values are ignored, so any other sign-in looks as before.

Those classes are Keycloak internals, not a public SPI (Keycloak logs
`KC-SERVICES0047` for them at startup), and `login/template.ftl` is a copy of
`keycloak.v2`'s with the app header added. So a Keycloak upgrade also takes:

- the image build, which compiles the provider against the new base image's
  jars and runs its signature check (CI builds the image on every push);
- a diff of `login/template.ftl` against the new `keycloak.v2/login/template.ftl`
  (in `lib/lib/main/org.keycloak.keycloak-themes-<version>.jar`);
- a look at an app-branded sign-in, register, reset and logout page and both emails.

### How it's deployed (production)

The theme is **baked into the Keycloak image** rather than mounted (it's ~22
files / ~400KB — too much for a ConfigMap). `keycloak/Dockerfile` copies
`theme/freepod` onto a pinned `quay.io/keycloak/keycloak` release, after a small build stage
that appends `?v=<content hash>` to each stylesheet in its theme's `styles`
line. Keycloak serves theme resources with a 30-day `max-age` under a path that
changes only with the Keycloak version, so without that hash browsers keep the
old CSS for a month after a theme change. Fonts and images referenced from the
CSS are not hashed: give a changed asset a new file name.

The image also runs `kc.sh build`, with the provider, theme and Keycloak's
build-time options (`KC_DB`, `KC_HEALTH_ENABLED`, the provider SPIs) in
place, and the deployment runs `start --optimized`, so a container start
does not rebuild the server. A new build-time option goes in the Dockerfile.

Images are tagged `<Keycloak version>-<build>`, for example `26.8.1-1`, and a
tag is never re-pushed: every theme or base-image change takes the next build
number. Build, push and roll out:

```bash
./scripts/build-images.sh 26.8.2-1 --keycloak  # build + push ghcr.io/<owner>/freepod/keycloak
# set keycloak_image in variables.tf to the new tag, then:
cd tf/deps && terraform apply -target=module.keycloak
```

The deployment uses the `Recreate` strategy, so the old pod is gone before the
new one starts: a new Keycloak version migrates the database on startup, one
way. Take a `pg_dump` of the `keycloak` database before raising the version;
rolling back means restoring it with the previous image. Startup, readiness
and liveness probes use `/health/*` on the management port 9000.

### Assigning the theme to the realm

Baking the theme into the image only makes it *available*; the realm must
select it. For the `freepod` realm this is **Terraform-managed** — see
`keycloak-config/realm.tf`:

```hcl
login_theme   = "freepod"
email_theme   = "freepod"
account_theme = "freepod"
```

Setting it by hand in the admin console (Realm settings → Themes) works, but
is reverted on the next `terraform apply`. For an unmanaged realm such as
`master`, set it manually:

```bash
kcadm.sh update realms/master -s loginTheme=freepod -s accountTheme=freepod -s emailTheme=freepod
```

### Local theme development

There is no Keycloak in the local dev stack, so iterate against a **throwaway
Keycloak container**. Two quirks of running Docker from inside the dev container
(sibling containers via the mounted Docker socket) shape the commands below:

- **Bind-mount sources are *host* paths**, not dev-container paths — so we mount
  the host directory backing `/workspace/src`.
- **Port publishing happens on the host**, where the dev container already owns
  the forwarded ports (`8501`, `8000`). So instead of `-p`, the throwaway
  containers **share the dev container's network namespace**
  (`--network container:<devcontainer>`) and listen on those ports directly.

```bash
DEVCTR=caelus-app-1   # this dev container, as the Docker host sees it
HOST_WS=$(docker inspect "$DEVCTR" --format \
  '{{range .Mounts}}{{if eq .Destination "/workspace/src"}}{{.Source}}{{end}}{{end}}')

docker run -d --name freepod-kc \
  --network "container:$DEVCTR" \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD=admin \
  -v "$HOST_WS/tf/deps/keycloak/theme/freepod:/opt/keycloak/themes/freepod:ro" \
  quay.io/keycloak/keycloak:26.8.2 \
  start-dev --http-port=8501 \
    --spi-theme--cache-themes=false --spi-theme--cache-templates=false \
    --spi-theme--static-max-age=-1
```

Then point the `master` realm at the theme and add a permissive client so the
login/account pages can be opened directly (`start-dev` uses an **in-memory DB**,
so this must be re-applied after every restart):

```bash
K="docker exec freepod-kc /opt/keycloak/bin/kcadm.sh"
$K config credentials --server http://localhost:8501 --realm master --user admin --password admin
$K update realms/master -s loginTheme=freepod -s accountTheme=freepod -s emailTheme=freepod \
    -s registrationAllowed=true -s resetPasswordAllowed=true
$K create clients -r master -s clientId=theme-preview -s enabled=true -s publicClient=true \
    -s standardFlowEnabled=true -s 'redirectUris=["*"]' -s 'webOrigins=["*"]'
```

Preview from the host (forwarded on `8501`):

- **Login** (and register / forgot-password): `http://localhost:8501/realms/master/protocol/openid-connect/auth?client_id=theme-preview&response_type=code&scope=openid&redirect_uri=http://localhost:8501/`
- **Account**: `http://localhost:8501/realms/master/account/` (sign in as `admin`/`admin`)

> **Caching gotcha.** Keycloak caches theme *resources* in memory even with
> `--spi-theme-cache-themes=false`. Login-CSS edits show on a normal reload, but
> account/email resource changes may keep serving stale bytes — recreate the
> container (`docker rm -f freepod-kc` + the `run` above) to flush, and add a
> `?cb=1` query to the URL so the browser refetches the new resource-version URL.

#### Previewing emails (Mailpit)

Emails are only produced by sending over SMTP — there's no in-browser preview.
Run [Mailpit](https://mailpit.axllent.org/) as a local SMTP sink (web inbox on
the forwarded `8000`):

```bash
docker run -d --name freepod-mailpit --network "container:$DEVCTR" \
  -e MP_SMTP_BIND_ADDR=0.0.0.0:1025 -e MP_UI_BIND_ADDR=0.0.0.0:8000 \
  axllent/mailpit
```

Point the realm's SMTP at it and give the test user an email address (kcadm
can't set the SMTP map, so use the REST API for that part):

```bash
TOKEN=$(curl -s -d client_id=admin-cli -d username=admin -d password=admin \
  -d grant_type=password \
  http://localhost:8501/realms/master/protocol/openid-connect/token | \
  python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
curl -s -X PUT http://localhost:8501/admin/realms/master \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"smtpServer":{"host":"localhost","port":"1025","from":"no-reply@freepod.eu","fromDisplayName":"Freepod","ssl":"false","starttls":"false","auth":"false"}}'

AID=$($K get users -r master -q username=admin --fields id --format csv --noquotes | head -1)
$K update users/$AID -r master -s email=admin@freepod.eu -s emailVerified=true
```

Trigger sends, then read the rendered HTML at `http://localhost:8000`:

```bash
# password reset: use "Forgot Password?" on the login page, OR trigger admin emails:
curl -s -X PUT "http://localhost:8501/admin/realms/master/users/$AID/send-verify-email" \
  -H "Authorization: Bearer $TOKEN"
curl -s -X PUT "http://localhost:8501/admin/realms/master/users/$AID/execute-actions-email" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '["UPDATE_PASSWORD"]'
```

#### Cleanup

```bash
docker rm -f freepod-kc freepod-mailpit
```

## Notes

- Keycloak always uses the production domain (`keycloak.freepod.eu`).
- Echo uses `echo.freepod.eu`.
- This project must be deployed before `tf/app/`, since the app's
  OAuth2-proxy depends on a running Keycloak instance.
- Do NOT run `terraform destroy` here without understanding that it will
  take down Keycloak for all environments.
- A cluster-wide HSTS middleware (`headers-hsts`, `traefik.io/v1alpha1`) is
  defined in `system/hsts.tf` and attached as a default middleware on the
  `websecure` entrypoint only — see `system/helm/traefik/values.yaml.tftpl`.
  The `web` (:80) entrypoint is deliberately left untouched so ACME HTTP-01
  and the HTTP->HTTPS redirect are unaffected.
