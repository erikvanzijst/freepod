resource "kubernetes_namespace" "keycloak" {
  metadata {
    name = "keycloak"
  }
}

resource "kubernetes_namespace" "mailer" {
  metadata {
    name = "mailer"
  }
}

resource "kubernetes_namespace" "mx" {
  metadata {
    name = "mx"
  }
}

resource "kubernetes_namespace" "ceph_csi" {
  metadata {
    name = "ceph-csi"
    labels = {
      # The node plugin maps and mounts RBD images on the host.
      "pod-security.kubernetes.io/enforce" = "privileged"
    }
  }
}

resource "kubernetes_namespace" "ipv6_relay" {
  metadata {
    name = "ipv6-relay"
    labels = {
      "pod-security.kubernetes.io/enforce" = "privileged"
    }
  }
}

resource "kubernetes_namespace" "monitoring" {
  metadata {
    name = "monitoring"
  }
}

module "keycloak" {
  source                  = "./keycloak"
  namespace               = kubernetes_namespace.keycloak.metadata[0].name
  keycloak_admin_password = var.keycloak_admin_password
  keycloak_image          = var.keycloak_image
  domain                  = "freepod.eu"
  storage_class           = "ceph-freepod"
}

# Realm, client, client-scope and group configuration for the Keycloak instance
# deployed by module.keycloak above. Kept as a separate module because it talks
# to Keycloak's admin API rather than to Kubernetes, and because it must not be
# applied until Keycloak is actually serving.
#
# Realm email is deliberately NOT wired from var.smtp_* here. Those are the
# mailer relay's own upstream Scaleway TEM credentials (see module.mailer below);
# the realm sends through the relay instead and defaults to it.
module "keycloak_config" {
  source = "./keycloak-config"

  google_client_id     = var.google_client_id
  google_client_secret = var.google_client_secret

  depends_on = [module.keycloak, module.mailer]
}

module "certmanager" {
  source               = "./certmanager"
  cloudflare_api_token = var.cloudflare_api_token
  desec_api_token      = var.desec_api_token
  letsencrypt_email    = var.letsencrypt_email
}

# Cluster singleton shared by dev and prod: Traefik honours one TLSStore named
# `default`, and only in the namespace module.system pins it to.
module "tls" {
  source = "./tls"

  depends_on = [module.system]
}

module "system" {
  source                          = "./system"
  floating_ipv4                   = local.floating_ipv4
  ipv6_relay_source_ips           = var.ipv6_relay_source_ips
  default_tls_resources_namespace = "caelus-tls"

  # Traefik's default cert store points at the wildcard secret cert-manager issues.
  depends_on = [module.certmanager]
}

module "ipv6_relay" {
  source    = "./ipv6-relay"
  namespace = kubernetes_namespace.ipv6_relay.metadata[0].name
  ssh_ports = {
    22 = "sshpiper.sshpiper.svc.cluster.local:2222"
    23 = "sshpiper.sshpiper-dev.svc.cluster.local:2223"
  }
}

# The floating IPv4 address of the API server and ingress, held by keepalived on the
# server VMs (outside Terraform).
locals {
  floating_ipv4 = "192.168.0.170"
}

# Cluster singleton shared by dev and prod: the sandboxed container runtime.
module "sandbox" {
  source    = "./sandbox"
  node_pool = "tenant"
}

module "mailer" {
  source        = "./mailer"
  namespace     = kubernetes_namespace.mailer.metadata[0].name
  smtp_host     = var.smtp_host
  smtp_port     = var.smtp_port
  smtp_username = var.smtp_username
  smtp_password = var.smtp_password
}

module "tls_passthrough" {
  source = "./tls-passthrough"
  routes = var.tls_passthrough

  # The traefik.io CRDs come with the Traefik release.
  depends_on = [module.system]
}

# Inbound mail for freepod.eu. Outbound mail still leaves through module.mailer.
module "mx" {
  source               = "./mx"
  namespace            = kubernetes_namespace.mx.metadata[0].name
  hostname             = "mx.freepod.eu"
  domain               = "freepod.eu"
  account              = var.mx_account
  password_hash        = var.mx_password_hash
  storage_class        = "ceph-freepod"
  monitoring_namespace = kubernetes_namespace.monitoring.metadata[0].name

  depends_on = [module.certmanager]
}

# Replicated block storage on the external Ceph cluster, one StorageClass per pool.
module "ceph_csi" {
  source     = "./ceph-csi"
  namespace  = kubernetes_namespace.ceph_csi.metadata[0].name
  cluster_id = var.ceph_cluster_id
  monitors   = var.ceph_monitors
  user_keys  = var.ceph_user_keys

  snapshot_user_id = "freepod-snapshots"

  storage_classes = {
    ceph-freepod     = { pool = "freepod", user_id = "freepod", reclaim_policy = "Delete" }
    ceph-freepod-dev = { pool = "freepod-dev", user_id = "freepod-dev", reclaim_policy = "Delete" }
  }
}

resource "kubernetes_namespace" "velero" {
  metadata {
    name = "velero"
    labels = {
      # The node agent reads pod volumes from the host.
      "pod-security.kubernetes.io/enforce" = "privileged"
    }
  }
}

module "velero" {
  source               = "./velero"
  namespace            = kubernetes_namespace.velero.metadata[0].name
  bucket               = "freepod-velero"
  s3_url               = var.velero_s3_url
  s3_access_key_id     = var.velero_s3_access_key_id
  s3_secret_access_key = var.velero_s3_secret_access_key
  repo_password        = var.velero_repo_password
  sse_c_key            = var.velero_sse_c_key

  depends_on = [module.ceph_csi]
}

# --- Monitoring stack (cluster-wide observability) ---

module "loki" {
  source        = "./loki"
  namespace     = kubernetes_namespace.monitoring.metadata[0].name
  storage_class = "ceph-freepod"
}

module "prometheus" {
  source                 = "./prometheus"
  namespace              = kubernetes_namespace.monitoring.metadata[0].name
  grafana_admin_password = var.grafana_admin_password
  alert_email_to         = var.alert_email_to
  # Sourced from the Terraform-managed `grafana` client in the freepod realm,
  # not from a hand-maintained tfvar: the client is declared in
  # ./keycloak-config, so its ID and generated secret are already known here.
  # This removes the last manual Keycloak secret from tf/deps.
  grafana_oidc_client_id     = module.keycloak_config.grafana_client_id
  grafana_oidc_client_secret = module.keycloak_config.grafana_client_secret
  ceph_mgr_targets           = var.ceph_mgr_targets
  unbound_exporter_targets   = var.unbound_exporter_targets
  storage_class              = "ceph-freepod"

  # Alertmanager delivers via the in-cluster mailer relay.
  depends_on = [module.mailer]
}

# Heartbeats for the public hostnames; keys name the healthchecks.io checks.
module "uptime" {
  source    = "./uptime"
  namespace = kubernetes_namespace.monitoring.metadata[0].name
  probes = {
    freepod-eu = { url = "https://freepod.eu/" }
    # Tenant apps run on the tenant pool.
    freepod-app    = { url = "https://freepod.app/", node_pool = "tenant" }
    freepod-eu-v6  = { url = "https://freepod.eu/", ipv6 = true }
    freepod-app-v6 = { url = "https://freepod.app/", ipv6 = true }
  }
  ping_urls = var.uptime_ping_urls
}

module "opencost" {
  source    = "./opencost"
  namespace = kubernetes_namespace.monitoring.metadata[0].name

  depends_on = [module.prometheus]
}
