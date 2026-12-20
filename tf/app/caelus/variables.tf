variable "namespace" {
  description = "Namespace to deploy into"
  type        = string
}

variable "environment" {
  description = "This environment's name (prod / dev). The API derives the tenant namespace suffix from it, which is what keeps both environments' namespaces disjoint in the cluster they share."
  type        = string
}

variable "ns_login" {
  description = "The login namespace, where app-auth runs"
  type        = string
}

variable "domain" {
  description = "The base domain name (e.g. freepod.eu)"
  type        = string
}

variable "api_image" {
  description = "API container image (including registry and tag)"
  type        = string
}

variable "ui_image" {
  description = "UI container image (including registry and tag)"
  type        = string
}

variable "rbac_name" {
  description = "Cluster-scoped RBAC object names must be unique per deployment."
  type        = string
}

variable "db_name" {
  description = "Postgres database name"
  type        = string
  default     = "caelus"
}

variable "db_user" {
  description = "Postgres username"
  type        = string
  default     = "caelus"
}

variable "db_password" {
  description = "Postgres password"
  type        = string
  sensitive   = true
}

variable "mailer_namespace" {
  description = "Namespace of the shared SMTP relay (a tf/deps singleton)"
  type        = string
  default     = "mailer"
}

variable "tenant_domain" {
  description = "The domain tenant hostnames are formed under, as `<app>-<handle>.<tenant_domain>`"
  type        = string
}

variable "platform_domains" {
  description = "Domains no custom hostname may be under"
  type        = list(string)
}

variable "storage_classes" {
  description = "StorageClasses a deployment may record (CAELUS_STORAGE_CLASSES)"
  type        = list(string)
  default     = []
}

variable "storage_class" {
  description = "StorageClass of the platform volumes and of every new deployment (CAELUS_STORAGE_CLASS); must be in storage_classes"
  type        = string
}

variable "tenant_db" {
  description = "Tenant Postgres sizing: shared_buffers, CPU limit and volume size"
  type = object({
    shared_buffers = string
    cpu_limit      = string
    storage_size   = string
  })
}

variable "tenant_db_node_pool" {
  description = "Node pool the tenant Postgres and its pooler prefer: nodes labeled and tainted caelus.dev/node-pool=<pool>"
  type        = string
  default     = "tenant"
}

variable "legacy_tenant_redirects" {
  description = "Retired `<app>.<handle>.<domain>` hostnames that permanently redirect to `<app>-<handle>.<tenant_domain>`"
  type        = list(string)
  sensitive   = true
  default     = []
}

variable "mollie_api_key" {
  description = "Mollie API Key"
  type        = string
  sensitive   = true
}

variable "github_app" {
  description = "This environment's GitHub App: its ID, slug and client ID"
  type = object({
    id        = number
    slug      = string
    client_id = string
  })
}

variable "github_app_secrets" {
  description = "This environment's GitHub App client secret and PEM private key"
  type = object({
    client_secret = string
    private_key   = string
  })
  sensitive = true
}

variable "reserved_handles" {
  description = "Handles no account may claim"
  type        = list(string)
}

variable "sshpiper_namespace" {
  description = "Namespace of this environment's sshpiper SFTP router (for the tenant NetworkPolicy carve-out)"
  type        = string
}

variable "sftp_platform_public_key" {
  description = "The SSH edge's public key. The reconciler injects it into every SFTP chart as caelus.sftp.platformPublicKey; charts refuse to render without it."
  type        = string
}

variable "ssh_edge_host_public_key" {
  description = "The SSH edge's own host public key (client->edge hop), published by the API at GET /api/ssh so clients can pin it. Not the upstream key in sftp_platform_public_key."
  type        = string
}

variable "sftp_host" {
  description = "User-facing SFTP host advertised by the API/UI (e.g. freepod.eu / dev.freepod.eu)"
  type        = string
}

variable "sftp_port" {
  description = "User-facing SFTP port advertised by the API/UI (22 prod, 23 dev)"
  type        = number
}

# --- Garage S3 object store (this environment's slice) ---------------------

variable "s3_endpoint_url" {
  description = "Garage S3 endpoint URL"
  type        = string
}

variable "s3_region" {
  description = "SigV4 signing region for the Garage S3 API"
  type        = string
}

variable "s3_bucket" {
  description = "This environment's Garage bucket"
  type        = string
}

variable "s3_access_key_id" {
  description = "Access key ID scoped to this environment's bucket only"
  type        = string
}

variable "s3_secret_access_key" {
  description = "Secret access key for s3_access_key_id"
  type        = string
  sensitive   = true
}

variable "var_encryption_keys" {
  description = <<-EOT
    Fernet keys for deployment vars, newest first. Only the first encrypts;
    every key in the list can decrypt, and each stored row names the key that
    produced it by fingerprint, so prepending one leaves history readable.

    Introducing a key is two-phase: append it to the END everywhere and apply,
    then move it to the front and apply again. Skipping the first phase breaks
    the reconciler -- the API would encrypt with a key the worker does not
    hold, and every rollout would fail while building its Secret, after the
    release row already exists.
  EOT
  type        = list(string)
  default     = []
  sensitive   = true
}

variable "garage_admin_url" {
  description = "In-cluster Garage admin API URL, for per-deployment bucket provisioning"
  type        = string
}

variable "garage_admin_token" {
  description = "Scoped Garage admin token for per-deployment bucket provisioning"
  type        = string
  sensitive   = true
}

# --- Deployment logs --------------------------------------------------------

variable "opencost_base_url" {
  description = "In-cluster OpenCost allocation API URL, read by the usage sampler."
  type        = string
}

variable "prometheus_base_url" {
  description = "In-cluster Prometheus URL. The sampler asks it whether OpenCost's exporter covered a window; /allocation answers 200 with request-only numbers when it did not."
  type        = string
}

variable "garage_namespace" {
  description = "This environment's Garage namespace, where the bucket size exporter the usage sampler reads from runs."
  type        = string
}

variable "office_namespace" {
  description = "This environment's shared Document Server namespace, where the reconciler publishes each tenant's secret."
  type        = string
}

variable "office_base_domain" {
  description = "Parent of every office tenant's editor host."
  type        = string
}

variable "office_tenant_label" {
  description = "Label the Document Server's sidecar selects tenant Secrets by."
  type        = string
}

variable "office_tenant_key" {
  description = "Key the reconciler derives each office tenant's secret from."
  type        = string
  sensitive   = true
}

variable "loki_base_url" {
  description = "In-cluster Loki query API URL. Never routed by an Ingress: Loki runs auth_enabled=false over a single tenancy holding every tenant's logs and the platform's own, so only the API may reach it."
  type        = string
}

variable "log_keepalive_seconds" {
  description = "Interval between SSE keepalives on an open log stream. Must stay below the shortest connection timeout between the client and the API, which includes proxies outside this repo."
  type        = number
}

# --- Builds -----------------------------------------------------------------

variable "builds_namespace" {
  description = "Namespace per-build Kubernetes Jobs run in (per environment: caelus-builds / caelus-builds-dev)"
  type        = string
}

variable "builder_image" {
  type = string
}

variable "notifier_image" {
  description = "Daemons image (daemons/) that the notifier runs from, pinned to an immutable version"
  type        = string
}

variable "volume_exporter_image" {
  description = "Daemons image (daemons/) that the volume size exporter runs from, pinned to an immutable version"
  type        = string
}

variable "ceph_dashboard_urls" {
  description = "Every Ceph manager's dashboard address, which the volume size exporter tries in turn"
  type        = list(string)
}

variable "ceph_dashboard_certificates" {
  description = "PEM of the certificate(s) the Ceph dashboard presents; the volume size exporter accepts no other"
  type        = string
}

variable "ceph_dashboard_user" {
  description = "This environment's Ceph dashboard user, whose role reads RBD images and nothing else"
  type        = string
}

variable "ceph_dashboard_password" {
  description = "Password of ceph_dashboard_user"
  type        = string
  sensitive   = true
}

variable "ceph_pool" {
  description = "The RBD pool this environment's tenant volumes are provisioned into"
  type        = string
}

variable "dns_cluster_ip" {
  description = "CoreDNS ClusterIP, allowed explicitly by the builds NetworkPolicy (k3s default)"
  type        = string
  default     = "10.43.0.10"
}

variable "build_runtime_class" {
  description = "RuntimeClass build pods run under, such as gvisor. Empty runs them on the default runtime with both container profiles lifted."
  type        = string
  default     = ""
}

variable "build_node_pool" {
  description = "Node pool builds prefer: nodes labeled and tainted caelus.dev/node-pool=<pool>. Empty schedules builds like any other pod."
  type        = string
  default     = "tenant"
}

variable "build_cache_volumes" {
  description = "Build cache volume pool size. 0 runs every build on an emptyDir and has the build worker delete any pool volumes left."
  type        = number
  default     = 0
}

variable "build_cache_storage_class" {
  description = "Storage class of the build cache pool volumes. Node-local: every pool volume lives on the build pool's node."
  type        = string
  default     = "local-path"
}

variable "build_cache_gc" {
  description = "BuildKit GC sizes for a pool volume (reserved, max_used, min_free), in any unit CAELUS_BUILD_CACHE_* accepts. min_free applies to the filesystem the storage class writes to and should exceed the free space at which the node's kubelet starts reclaiming it."
  type = object({
    reserved = string
    max_used = string
    min_free = string
  })
  default = {
    reserved = "2GB"
    max_used = "6GB"
    min_free = "10GB"
  }
}

variable "build_max_in_flight" {
  description = <<-EOT
    How many builds may run at once. An ops knob rather than a code constant:
    the right value depends on observed build durations and node headroom, and
    a single k3s node shared with tenant traffic starts at 1.
  EOT
  type        = number
  default     = 1
}

# --- Tenant registry --------------------------------------------------------

variable "registry_signing_private_key" {
  description = "EC P-256 private key (PEM) registry tokens are signed with"
  type        = string
  sensitive   = true
}

variable "registry_pull_hmac_key" {
  description = "Key each deployment's registry pull credential is derived from by HMAC"
  type        = string
  sensitive   = true
}

variable "registry_host" {
  description = "The tenant registry's name, e.g. cr.dev.freepod.eu; also every token's audience"
  type        = string
}

variable "registry_token_issuer" {
  description = "The one issuer the registry trusts, shared by every token signer"
  type        = string
}

variable "registry_namespace" {
  description = "Namespace the tenant registry runs in, for the builds NetworkPolicy"
  type        = string
}

variable "registry_pod_labels" {
  description = "Labels selecting the tenant registry pod, for the builds NetworkPolicy"
  type        = map(string)
}

variable "registry_cluster_ip" {
  description = "The tenant registry's pinned ClusterIP, for the builds NetworkPolicy's pre-DNAT match"
  type        = string
}

variable "app_auth_oidc_issuer" {
  description = "app-auth's OpenID Provider issuer; the reconciler injects it into SSO-enabled deployments."
  type        = string
}

variable "app_auth_oidc_client_keys" {
  description = "Keyring OIDC client secrets are derived from, shared with app-auth"
  type        = string
  sensitive   = true
}

variable "app_auth_oidc_signing_keys" {
  description = "app-auth's OpenID Provider signing keys, current first; the API signs back-channel logout tokens with them"
  type        = string
  sensitive   = true
}

variable "api_audience" {
  description = "The audience app-auth requires of bearer tokens; the API's own access tokens carry it."
  type        = string
}

variable "platform_token_signing_keys" {
  description = "PEM keys the API signs its access tokens with, current first; app-auth trusts their public halves."
  type        = string
  sensitive   = true
}

variable "app_auth_verify_url" {
  description = "The app authentication verifier's forward-auth address; the reconciler injects it into custom deployments as caelus.appAuth.verifyUrl."
  type        = string
}
