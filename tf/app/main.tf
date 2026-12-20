# The public half of this environment's upstream key. Derived here rather than
# inside the sshpiper module because both modules need it and that module
# already depends on module.caelus for the resolver's database URL -- deriving
# it there and passing it back would be a cycle.
data "tls_public_key" "sshpiper_upstream" {
  private_key_openssh = var.sshpiper_upstream_private_keys[terraform.workspace]
}

# The public halves of this environment's edge host keys -- the keys the edge
# presents to clients, which the API publishes at GET /api/ssh, P-384 first.
data "tls_public_key" "sshpiper_host" {
  private_key_openssh = var.sshpiper_host_private_keys[terraform.workspace]
}

data "tls_public_key" "sshpiper_host_ecdsa" {
  private_key_openssh = var.sshpiper_host_ecdsa_private_keys[terraform.workspace]

  lifecycle {
    postcondition {
      condition     = startswith(self.public_key_openssh, "ecdsa-sha2-nistp384 ")
      error_message = "sshpiper_host_ecdsa_private_keys must hold ECDSA P-384 keys (ssh-keygen -t ecdsa -b 384)."
    }
  }
}

module "sshpiper" {
  source       = "./sshpiper"
  namespace    = kubernetes_namespace.sshpiper.metadata[0].name
  ssh_port     = local.sshpiper_port
  external_ips = [var.floating_ipv4]
  rbac_name    = "sshpiper-${local.ns_sshpiper}"

  # This environment's private keys for both upstream and downstream:
  sshpiper_host_private_key       = var.sshpiper_host_private_keys[terraform.workspace]
  sshpiper_host_ecdsa_private_key = var.sshpiper_host_ecdsa_private_keys[terraform.workspace]
  upstream_private_key            = var.sshpiper_upstream_private_keys[terraform.workspace]

  resolver_image = var.ssh_resolver_image

  resolver_database_url = format(
    "postgresql://%s:%s@%s:5432/%s",
    module.caelus.ssh_resolver_db_role,
    module.caelus.ssh_resolver_db_password,
    module.caelus.database_host,
    module.caelus.database_name,
  )
}

module "registry" {
  source       = "./registry"
  namespace    = kubernetes_namespace.registry.metadata[0].name
  host         = local.registry_host
  cluster_ip   = local.registry_cluster_ip
  token_realm  = "https://${local.domain}/api/registry/token"
  token_issuer = local.registry_token_issuer
  jwks         = var.registry_jwks[terraform.workspace]

  storage_class = local.storage_class
  storage_size  = local.is_prod_workspace ? "40Gi" : "15Gi"
}

# The verifier's in-cluster address. Derived here rather than output by
# module.app_auth, which needs module.caelus's database role: the reverse edge
# would be a cycle. The Service name is module.app_auth's.
locals {
  app_auth_verify_url = "http://app-auth.${kubernetes_namespace.login.metadata[0].name}.svc.cluster.local:8080/verify"
}

module "app_auth" {
  source        = "./app-auth"
  namespace     = kubernetes_namespace.login.metadata[0].name
  domain        = local.domain
  tenant_domain = local.tenant_domain
  image         = var.app_auth_image

  oidc_issuer    = "https://keycloak.freepod.eu/realms/freepod"
  oidc_client_id = var.app_auth_client_ids[terraform.workspace]

  # Dev is gated on Keycloak group membership, as the realm is shared.
  api_audience       = local.api_audience
  platform_group     = local.is_prod_workspace ? "" : "freepod-dev"
  oidc_client_secret = var.app_auth_client_secrets[terraform.workspace]

  database_url = format(
    "postgresql://%s:%s@%s:5432/%s",
    module.caelus.app_auth_db_role,
    module.caelus.app_auth_db_password,
    module.caelus.database_host,
    module.caelus.database_name,
  )
}

module "garage" {
  source       = "./garage"
  namespace    = kubernetes_namespace.garage.metadata[0].name
  host         = local.garage_host
  garage_image = local.garage_image

  storage_class = local.storage_class
  meta_pvc_size = local.is_prod_workspace ? "8Gi" : "4Gi"
  data_pvc_size = local.is_prod_workspace ? "150Gi" : "10Gi"

  bucket_exporter_image = var.bucket_exporter_image
  prometheus_base_url   = var.prometheus_base_url
  loki_base_url         = var.loki_base_url

  service_buckets = {
    (local.office_cache_bucket) = {
      key            = "office"
      expiry_days    = 7
      max_size_bytes = (local.is_prod_workspace ? 20 : 2) * 1024 * 1024 * 1024
    }
  }
}

module "office" {
  source        = "./office"
  namespace     = kubernetes_namespace.office.metadata[0].name
  base_domain   = local.office_base_domain
  storage_class = local.storage_class

  garage_namespace  = kubernetes_namespace.garage.metadata[0].name
  kube_api_cidrs    = var.kube_api_cidrs
  s3_region         = var.s3_region
  cache_bucket      = local.office_cache_bucket
  cache_credentials = module.garage.service_bucket_credentials[local.office_cache_bucket]
}

module "caelus" {
  source           = "./caelus"
  namespace        = kubernetes_namespace.caelus.metadata[0].name
  environment      = local.environment
  domain           = local.domain
  api_image        = local.api_image
  ui_image         = local.ui_image
  rbac_name        = "caelus-api-${kubernetes_namespace.caelus.metadata[0].name}"
  ns_login         = kubernetes_namespace.login.metadata[0].name
  db_password      = var.db_password
  tenant_domain    = local.tenant_domain
  platform_domains = var.platform_domains
  reserved_handles = var.reserved_handles

  legacy_tenant_redirects = lookup(var.legacy_tenant_redirects, terraform.workspace, [])
  mollie_api_key          = var.mollie_api_key
  github_app              = local.github_app
  github_app_secrets      = var.github_apps[terraform.workspace]
  sshpiper_namespace      = kubernetes_namespace.sshpiper.metadata[0].name
  builds_namespace        = kubernetes_namespace.builds.metadata[0].name
  builder_image           = local.builder_image
  build_cache_volumes     = var.build_cache_volumes[terraform.workspace]
  notifier_image          = var.notifier_image
  build_runtime_class     = local.build_runtime_class
  storage_class           = local.storage_class
  storage_classes         = local.storage_classes
  tenant_db               = var.tenant_db[terraform.workspace]
  sftp_host               = local.sftp_host
  sftp_port               = local.sftp_port

  volume_exporter_image       = var.volume_exporter_image
  ceph_dashboard_urls         = var.ceph_dashboard_urls
  ceph_dashboard_certificates = var.ceph_dashboard_certificates
  ceph_dashboard_user         = var.ceph_dashboard_credentials[terraform.workspace].user
  ceph_dashboard_password     = var.ceph_dashboard_credentials[terraform.workspace].password
  ceph_pool                   = local.ceph_pool

  # Every sidecar trusts this; the edge holds the private half. The reconciler
  # injects it into each chart as caelus.sftp.platformPublicKey.
  sftp_platform_public_key = trimspace(data.tls_public_key.sshpiper_upstream.public_key_openssh)
  # One key per line, the one clients should pin first (see ssh-edge-host-key).
  ssh_edge_host_public_key = join("\n", [
    trimspace(data.tls_public_key.sshpiper_host_ecdsa.public_key_openssh),
    trimspace(data.tls_public_key.sshpiper_host.public_key_openssh),
  ])

  s3_endpoint_url      = module.garage.s3_endpoint
  s3_region            = var.s3_region
  s3_bucket            = module.garage.bucket
  s3_access_key_id     = module.garage.access_key_id
  s3_secret_access_key = module.garage.secret_access_key

  garage_admin_url   = module.garage.admin_url
  garage_admin_token = module.garage.caelus_api_admin_token
  garage_namespace   = kubernetes_namespace.garage.metadata[0].name

  office_namespace    = kubernetes_namespace.office.metadata[0].name
  office_base_domain  = local.office_base_domain
  office_tenant_label = module.office.tenant_secret_label
  office_tenant_key   = module.office.tenant_key

  # Per workspace, like the Garage key above and for the same reason: a dev key
  # must not decrypt a prod tenant's secrets. Defaults to empty so a workspace
  # that has not been given one still plans -- legal only while no product
  # template declares vars.
  var_encryption_keys = lookup(var.var_encryption_keys, terraform.workspace, [])

  registry_signing_private_key = var.registry_signing_private_keys[terraform.workspace]
  registry_pull_hmac_key       = var.registry_pull_hmac_keys[terraform.workspace]
  registry_host                = local.registry_host
  registry_token_issuer        = local.registry_token_issuer
  registry_namespace           = kubernetes_namespace.registry.metadata[0].name
  registry_pod_labels          = module.registry.pod_labels
  registry_cluster_ip          = module.registry.cluster_ip

  # Loki is a tf/deps singleton shared by both workspaces.
  loki_base_url         = var.loki_base_url
  opencost_base_url     = var.opencost_base_url
  prometheus_base_url   = var.prometheus_base_url
  log_keepalive_seconds = var.log_keepalive_seconds

  app_auth_verify_url        = local.app_auth_verify_url
  app_auth_oidc_issuer       = module.app_auth.oidc_issuer
  app_auth_oidc_client_keys  = module.app_auth.oidc_client_keys
  app_auth_oidc_signing_keys = module.app_auth.oidc_signing_keys

  api_audience                = local.api_audience
  platform_token_signing_keys = module.app_auth.platform_token_signing_keys

  depends_on = [kubernetes_namespace.caelus, kubernetes_namespace.builds]
}
