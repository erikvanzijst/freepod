variable "floating_ipv4" {
  description = "The floating IPv4 address of the API server and ingress (keepalived on the server VMs), on whichever node holds it."
  type        = string
  default     = "192.168.0.170"
}

variable "api_image" {
  description = "API container image incl. registry and tag (null = workspace default: :master prod, :latest dev)"
  type        = string
  default     = null
  nullable    = true
}

variable "ui_image" {
  description = "UI container image incl. registry and tag (null = workspace default: :master prod, :latest dev)"
  type        = string
  default     = null
  nullable    = true
}

variable "builder_image" {
  description = "Image that runs tenant builds, published by ./scripts/build-images.sh --builder on its own cadence (null = the default in locals.tf)"
  type        = string
  default     = null
  nullable    = true
}

variable "build_cache_volumes" {
  description = "Build cache volume pool size per Terraform workspace (default = dev). 0 runs every build on an emptyDir."
  type        = map(number)
  default = {
    default = 2
    prod    = 4
  }
}

variable "environment" {
  description = "Namespace label for environment (null = workspace default)"
  type        = string
  default     = null
  nullable    = true
}

variable "tenant_db" {
  description = "Tenant Postgres sizing, keyed by Terraform workspace (`default` is dev)"
  type = map(object({
    shared_buffers = string
    cpu_limit      = string
    storage_size   = string
  }))
  default = {
    default = {
      shared_buffers = "256MB"
      cpu_limit      = "400m"
      storage_size   = "10Gi"
    }
    prod = {
      shared_buffers = "512MB"
      cpu_limit      = "1500m"
      storage_size   = "50Gi"
    }
  }
}

variable "reserved_handles" {
  description = "Handles no account may claim: the platform's own service names, and names that would read as Freepod's own in `<app>-<handle>`. The same in every environment."
  type        = list(string)
  default = [
    "www", "login", "smtp", "imap", "ssh", "ftp", "grafana", "prometheus", "loki",
    "alerts", "alertmanager", "cr", "kube", "blob", "s3", "keycloak", "account",
    "auth", "dev", "fp", "freepod", "admin", "root", "support", "security", "billing",
    "official", "mail", "erik", "at", "from", "to", "of", "freepod", "office"
  ]
}

variable "legacy_tenant_redirects" {
  description = "Retired tenant hostnames (`<app>.<handle>.<domain>`) that permanently redirect to their replacements, keyed by Terraform workspace. Set in secrets.auto.tfvars, because it names tenants' applications."
  type        = map(list(string))
  sensitive   = true
  default     = {}
}

variable "platform_domains" {
  description = "Domains no custom hostname may be equal to or beneath: the platform's own and every tenant domain. The same in every environment, so one environment's names are refused in the other."
  type        = list(string)
  default     = ["freepod.eu", "freepod.app"]
}

# Keycloak client identity, keyed by Terraform workspace.
#
# These are maps rather than scalars because Terraform auto-loads
# `*.auto.tfvars` for EVERY workspace, so a single scalar cannot hold two
# per-environment values. Each environment has its own Keycloak clients
# (declared in tf/deps/keycloak-config), so a session minted for dev is not
# interchangeable with one minted for prod.
#
# The keys must be workspace names. **The dev workspace is named `default`, not
# `dev`** — see `local.is_prod_workspace`. A `dev` key would silently never
# match, so the validations below reject that mistake up front rather than
# failing later with an obscure index error.

variable "app_auth_client_ids" {
  description = "Keycloak client ID of the app-authentication broker per Terraform workspace, e.g. { default = \"freepod-apps-dev\", prod = \"freepod-apps-prod\" }. Read from tf/deps outputs."
  type        = map(string)

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.app_auth_client_ids), k)])
    error_message = "app_auth_client_ids must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }
}

variable "app_auth_client_secrets" {
  description = "Keycloak client secret of the app-authentication broker per Terraform workspace. Read with `terraform output -raw freepod_apps_{dev,prod}_client_secret` in tf/deps."
  type        = map(string)
  sensitive   = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.app_auth_client_secrets), k)])
    error_message = "app_auth_client_secrets must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }
}

variable "smtp_password" {
  description = "SMTP password for outbound email (use secrets.auto.tfvars)"
  type        = string
  sensitive   = true
}

variable "smtp_username" {
  description = "SMTP username for outbound email"
  type        = string
  default     = "noreply@freepod.eu"
}

variable "db_password" {
  description = "Postgres password (use secrets.auto.tfvars)"
  type        = string
  sensitive   = true
}

variable "var_encryption_keys" {
  description = <<-EOT
    Fernet keys for deployment vars, per workspace, newest first. Set in
    secrets.auto.tfvars, e.g.

      var_encryption_keys = {
        dev  = ["<newest>", "<previous>"]
        prod = ["<newest>"]
      }

    Generate one with:

      python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  EOT
  type        = map(list(string))
  default     = {}
  sensitive   = true
}

variable "mollie_api_key" {
  description = "Mollie API Key"
  type        = string
  sensitive   = true
}

# The SSH edge's upstream keypair, keyed by Terraform workspace.
#
# Generate one with:
#
#   ssh-keygen -t ecdsa -b 384 -N "" -C freepod-upstream-<env> -f /tmp/k && cat /tmp/k
#
# (The keys in use today are Ed25519; P-384 is for the next rotation. This
# hop stays inside the cluster and already negotiates ML-KEM key exchange.)
#
# Rotating it is a fleet-wide operation -- every sidecar trusts the public half
# -- so plan it as a two-step chart change. See daemons/ssh-auth/README.md.
variable "sshpiper_upstream_private_keys" {
  description = "OpenSSH private key the edge authenticates to sidecars with, per Terraform workspace. Set in secrets.auto.tfvars."
  type        = map(string)
  sensitive   = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.sshpiper_upstream_private_keys), k)])
    error_message = "sshpiper_upstream_private_keys must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }

  validation {
    condition = (
      !alltrue([for k in ["default", "prod"] : contains(keys(var.sshpiper_upstream_private_keys), k)])
      || var.sshpiper_upstream_private_keys["default"] != var.sshpiper_upstream_private_keys["prod"]
    )
    error_message = "The dev and prod upstream keys must differ: one key for both environments would let the dev edge authenticate to a prod tenant's sidecar."
  }
}

# The edge's host keys, the ones it presents to clients, keyed by Terraform
# workspace. Two per environment: the ECDSA P-384 key every client is pointed
# at (GET /api/ssh publishes it first, and freepod pins it), and the Ed25519
# key the edge presented before it, kept so that clients which already trust
# it see no changed-host-key warning. Generate the P-384 one with:
#
#   ssh-keygen -t ecdsa -b 384 -N "" -C freepod-edge-<env> -f /tmp/k && cat /tmp/k
#
# Never rotate either casually: every client that has connected trusts it.
variable "sshpiper_host_private_keys" {
  description = "OpenSSH Ed25519 host private key the edge presents to clients that already trust it, per Terraform workspace. Set in secrets.auto.tfvars."
  type        = map(string)
  sensitive   = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.sshpiper_host_private_keys), k)])
    error_message = "sshpiper_host_private_keys must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }
}

variable "sshpiper_host_ecdsa_private_keys" {
  description = "OpenSSH ECDSA P-384 host private key the edge presents to clients, and the one the API publishes first, per Terraform workspace. Set in secrets.auto.tfvars."
  type        = map(string)
  sensitive   = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.sshpiper_host_ecdsa_private_keys), k)])
    error_message = "sshpiper_host_ecdsa_private_keys must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }

  validation {
    condition = (
      !alltrue([for k in ["default", "prod"] : contains(keys(var.sshpiper_host_ecdsa_private_keys), k)])
      || var.sshpiper_host_ecdsa_private_keys["default"] != var.sshpiper_host_ecdsa_private_keys["prod"]
    )
    error_message = "The dev and prod edge host keys must differ."
  }
}

variable "github_apps" {
  description = "The GitHub App's client secret and PEM private key, per Terraform workspace. Set in secrets.auto.tfvars."
  type = map(object({
    client_secret = string
    private_key   = string
  }))
  sensitive = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.github_apps), k)])
    error_message = "github_apps must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }

  validation {
    condition = (
      !alltrue([for k in ["default", "prod"] : contains(keys(var.github_apps), k)])
      || var.github_apps["default"].private_key != var.github_apps["prod"].private_key
    )
    error_message = "The dev and prod GitHub Apps must be different apps."
  }
}

# The tenant registry's keys, keyed by Terraform workspace
# (authenticated-tenant-registry D14). Generate the signing key and its JWKS
# with `caelus registry-keygen`, once per environment, and the pull HMAC key
# with:
#
#   python -c "import secrets; print(secrets.token_urlsafe(32))"
variable "registry_signing_private_keys" {
  description = "EC P-256 private key (PEM) the API and build worker sign registry tokens with, per Terraform workspace. Set in secrets.auto.tfvars."
  type        = map(string)
  sensitive   = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.registry_signing_private_keys), k)])
    error_message = "registry_signing_private_keys must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }

  validation {
    condition = (
      !alltrue([for k in ["default", "prod"] : contains(keys(var.registry_signing_private_keys), k)])
      || var.registry_signing_private_keys["default"] != var.registry_signing_private_keys["prod"]
    )
    error_message = "The dev and prod signing keys must differ: one key for both would let a token minted in dev authorize against the prod registry."
  }
}

variable "registry_jwks" {
  description = "JWKS each environment's registry trusts, per Terraform workspace: the public half of registry_signing_private_keys as printed by `caelus registry-keygen`."
  type        = map(string)

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.registry_jwks), k)])
    error_message = "registry_jwks must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }

  validation {
    condition     = alltrue([for v in values(var.registry_jwks) : can(jsondecode(v).keys)])
    error_message = "Each registry_jwks entry must be a JSON object with a \"keys\" array, as printed by `caelus registry-keygen`."
  }
}

variable "registry_pull_hmac_keys" {
  description = "Key each deployment's registry pull credential is derived from by HMAC, per Terraform workspace. Set in secrets.auto.tfvars."
  type        = map(string)
  sensitive   = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.registry_pull_hmac_keys), k)])
    error_message = "registry_pull_hmac_keys must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }

  validation {
    condition = (
      !alltrue([for k in ["default", "prod"] : contains(keys(var.registry_pull_hmac_keys), k)])
      || var.registry_pull_hmac_keys["default"] != var.registry_pull_hmac_keys["prod"]
    )
    error_message = "The dev and prod pull HMAC keys must differ: one key for both would make a dev pull credential valid in prod."
  }
}

# The auth-path daemons' images. Immutable tags, never re-pushed, and
# deliberately not moving tags like the API's: app-auth and the SSH edge must not
# roll because the API rolled. Bump one here to deploy a new version of it.
variable "app_auth_image" {
  description = "Daemons image (daemons/) that app-auth runs from, pinned to an immutable version"
  type        = string
  default     = "ghcr.io/erikvanzijst/freepod/daemons:0.24.0"
}

variable "ssh_resolver_image" {
  description = "Daemons image (daemons/) that the SSH auth resolver runs from, pinned to an immutable version"
  type        = string
  default     = "ghcr.io/erikvanzijst/freepod/daemons:0.21.0"
}

variable "notifier_image" {
  description = "Daemons image (daemons/) that the notifier runs from, pinned to an immutable version"
  type        = string
  default     = "ghcr.io/erikvanzijst/freepod/daemons:0.13.0"
}

variable "bucket_exporter_image" {
  description = "Daemons image (daemons/) that the bucket size exporter runs from, pinned to an immutable version"
  type        = string
  default     = "ghcr.io/erikvanzijst/freepod/daemons:0.13.0"
}

variable "volume_exporter_image" {
  description = "Daemons image (daemons/) that the volume size exporter runs from, pinned to an immutable version"
  type        = string
  default     = "ghcr.io/erikvanzijst/freepod/daemons:0.23.0"
}

variable "ceph_dashboard_urls" {
  description = "Every Ceph manager's dashboard, as https://<address>:8443, for the volume size exporter (use secrets.auto.tfvars). runbooks/storage/runbook.md, section 31, in the Ansible repo."
  type        = list(string)

  validation {
    condition     = length(var.ceph_dashboard_urls) > 0 && alltrue([for u in var.ceph_dashboard_urls : startswith(u, "https://")])
    error_message = "ceph_dashboard_urls must list at least one https:// address."
  }
}

variable "ceph_dashboard_certificates" {
  description = "PEM of the certificate(s) the Ceph dashboard presents, which the volume size exporter pins (use secrets.auto.tfvars). `ceph config-key get mgr/dashboard/crt` on a storage host."
  type        = string

  validation {
    condition     = strcontains(var.ceph_dashboard_certificates, "-----BEGIN CERTIFICATE-----")
    error_message = "ceph_dashboard_certificates must hold at least one PEM certificate."
  }
}

variable "ceph_dashboard_credentials" {
  description = "The volume size exporter's Ceph dashboard user per Terraform workspace (use secrets.auto.tfvars). The passwords are in the Ansible vault, inventory/group_vars/proxmox_storage/vault.yml."
  type = map(object({
    user     = string
    password = string
  }))
  sensitive = true

  validation {
    condition     = alltrue([for k in ["default", "prod"] : contains(keys(var.ceph_dashboard_credentials), k)])
    error_message = "ceph_dashboard_credentials must have both a \"default\" (dev) and a \"prod\" key. The dev workspace is named `default`, not `dev`."
  }
}

variable "sshpiper_port" {
  description = "Cluster-side SSH port for the SFTP entry point (null = workspace default: 2222 prod, 2223 dev)"
  type        = number
  default     = null
  nullable    = true
}

variable "s3_region" {
  description = "SigV4 signing region. Garage's default; must match tf/app/garage."
  type        = string
  default     = "garage"
}

variable "opencost_base_url" {
  description = "In-cluster OpenCost allocation API URL. Read only by the usage sampler; never Ingress-routed."
  type        = string
  default     = "http://opencost.monitoring.svc.cluster.local:9003"
}

variable "prometheus_base_url" {
  description = "In-cluster Prometheus URL. The sampler queries it for one thing only: whether OpenCost's own exporter published over a window, which /allocation cannot report -- it answers 200 with request-only numbers when the scrape is missing."
  type        = string
  default     = "http://prometheus-server.monitoring.svc.cluster.local"
}

variable "loki_base_url" {
  description = "In-cluster Loki query API URL. Never Ingress-routed; only the API may reach it."
  type        = string
  default     = "http://loki.monitoring.svc.cluster.local:3100"
}

variable "log_keepalive_seconds" {
  description = "Interval between SSE keepalives on an open log stream. Must stay below the shortest connection timeout between the client and the API, which includes proxies outside this repo, so this is a variable rather than a constant -- measure against the live edge before changing it."
  type        = number
  default     = 15
}


variable "kube_api_cidrs" {
  description = "Where the Kubernetes API answers after the Service's DNAT: the control-plane nodes. Set in secrets.auto.tfvars."
  type        = list(string)
}
