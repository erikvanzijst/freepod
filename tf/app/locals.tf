locals {
  is_prod_workspace = terraform.workspace == "prod"

  # Bearer tokens name this audience (tf/deps freepod-prod / freepod-dev): the
  # realm's for the CLI, and the API's own tokens too.
  api_audience = local.is_prod_workspace ? "freepod-prod" : "freepod-dev"

  ns_caelus = local.is_prod_workspace ? "caelus" : "caelus-dev"
  domain    = local.is_prod_workspace ? "freepod.eu" : "dev.freepod.eu"

  github_app = local.is_prod_workspace ? {
    id        = 5801257
    slug      = "freepod-developer-hosting"
    client_id = "Iv23lixLS3TEy6vAplDO"
    } : {
    id        = 5800037
    slug      = "freepod-developer-hosting-dev"
    client_id = "Iv23liNTdJOL76rHM0PI"
  }

  # Tenant hostnames are `<app>-<handle>.<tenant_domain>`, on a domain of their
  # own so no tenant shares a site with the platform.
  tenant_domain = local.is_prod_workspace ? "freepod.app" : "dev.freepod.app"

  environment = var.environment != null ? var.environment : (
    local.is_prod_workspace ? "prod" : "dev"
  )

  # Container images track a moving tag per environment: prod rolls to :master
  # (published by scripts/build-images.sh as the branch tag), dev to :latest.
  # var.api_image/var.ui_image override for pinning a specific SHA (rollback).
  image_tag = local.is_prod_workspace ? "master" : "latest"
  api_image = var.api_image != null ? var.api_image : "ghcr.io/erikvanzijst/freepod/api:${local.image_tag}"
  ui_image  = var.ui_image != null ? var.ui_image : "ghcr.io/erikvanzijst/freepod/ui:${local.image_tag}"

  # Dev runs these ahead of prod; prod moves once dev has validated them.
  builder_image = var.builder_image != null ? var.builder_image : (
    local.is_prod_workspace ? "ghcr.io/erikvanzijst/freepod/builder:0.7.1" : "ghcr.io/erikvanzijst/freepod/builder:0.7.2"
  )
  garage_image = local.is_prod_workspace ? "dxflrs/garage:v2.3.0" : "dxflrs/garage:v2.6.0"

  ns_garage   = local.is_prod_workspace ? "caelus-garage" : "caelus-garage-dev"
  garage_host = "blob.${local.domain}"

  ns_office           = local.is_prod_workspace ? "caelus-office" : "caelus-office-dev"
  office_base_domain  = "office.${local.tenant_domain}"
  office_cache_bucket = "office-cache"

  ns_builds = local.is_prod_workspace ? "caelus-builds" : "caelus-builds-dev"

  # Builds run in the gVisor sandbox (tf/deps/sandbox). The builds namespace's
  # Pod Security level follows: a sandboxed build needs no lifted profiles.
  build_runtime_class = "gvisor"

  # Each environment only its own Ceph pool (default-storage-class D1).
  storage_class   = local.is_prod_workspace ? "ceph-freepod" : "ceph-freepod-dev"
  storage_classes = [local.storage_class]

  # The tenant registry (authenticated-tenant-registry D2). The ClusterIPs come
  # from the service CIDR's low band, which dynamic allocation leaves alone.
  ns_registry           = local.is_prod_workspace ? "caelus-registry" : "caelus-registry-dev"
  registry_host         = "cr.${local.domain}"
  registry_cluster_ip   = local.is_prod_workspace ? "10.43.0.20" : "10.43.0.21"
  registry_token_issuer = "caelus-${local.environment}"

  # SFTP entry point (see the sftp-file-access OpenSpec change). The cluster
  # port is what the router forwards to on the floating address; internal hops
  # avoid 22 because the hosts' own sshd lives there.
  ns_sshpiper = local.is_prod_workspace ? "sshpiper" : "sshpiper-dev"
  sshpiper_port = var.sshpiper_port != null ? var.sshpiper_port : (
    local.is_prod_workspace ? 2222 : 2223
  )

  # User-facing SFTP endpoint the API/UI advertise: the public router values
  # (not the internal cluster ports). prod freepod.eu:22, dev
  # dev.freepod.eu:23.
  sftp_host = local.domain
  sftp_port = local.is_prod_workspace ? 22 : 23
}
