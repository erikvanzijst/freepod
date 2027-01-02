locals {
  # Prod is free for now: the allowance pays for everything. Dev bills by the
  # defaults in api/app/config.py.
  billing_settings = {
    prod = {
      CAELUS_FREE_ALLOWANCE_CENTS  = "10000"
      CAELUS_STARTING_CREDIT_CENTS = "0"
    }
    dev = {
      CAELUS_BILLING_START = "2026-12-01"
    }
  }
}

resource "kubernetes_config_map" "api" {
  metadata {
    name      = "caelus-api-config"
    namespace = var.namespace
  }

  data = merge(lookup(local.billing_settings, var.environment, {}), {
    CAELUS_BASE_URL                 = "https://${var.domain}"
    CAELUS_BASE_URL_API             = "https://${var.domain}/api/"
    CAELUS_STATIC_PATH              = "/var/static"
    CAELUS_DATABASE_URL             = "postgresql+psycopg://${var.db_user}:${var.db_password}@caelus-postgres:5432/${var.db_name}"
    CAELUS_ENVIRONMENT              = var.environment
    CAELUS_FREE_MAX_APPS            = "50"
    CAELUS_FEEDBACK_EMAIL           = "feedback@freepod.eu"
    CAELUS_DOMAIN                   = var.domain
    CAELUS_TENANT_DOMAIN            = var.tenant_domain
    CAELUS_PLATFORM_DOMAINS         = jsonencode(var.platform_domains)
    CAELUS_RESERVED_HANDLES         = jsonencode(var.reserved_handles)
    CAELUS_STORAGE_CLASSES          = jsonencode(var.storage_classes)
    CAELUS_STORAGE_CLASS            = var.storage_class
    CAELUS_APP_AUTH_VERIFY_URL      = var.app_auth_verify_url
    CAELUS_APP_AUTH_OIDC_ISSUER     = var.app_auth_oidc_issuer
    CAELUS_API_AUDIENCE             = var.api_audience
    CAELUS_GITHUB_APP_ID            = tostring(var.github_app.id)
    CAELUS_GITHUB_APP_SLUG          = var.github_app.slug
    CAELUS_GITHUB_CLIENT_ID         = var.github_app.client_id
    CAELUS_SSHPIPER_NAMESPACE       = var.sshpiper_namespace
    CAELUS_SFTP_PLATFORM_PUBLIC_KEY = var.sftp_platform_public_key
    CAELUS_SSH_EDGE_HOST_PUBLIC_KEY = var.ssh_edge_host_public_key
    CAELUS_SFTP_HOST                = var.sftp_host
    CAELUS_SFTP_PORT                = tostring(var.sftp_port)
    CAELUS_OFFICE_NAMESPACE         = var.office_namespace
    CAELUS_OFFICE_BASE_DOMAIN       = var.office_base_domain
    CAELUS_OFFICE_TENANT_LABEL      = var.office_tenant_label

    # The tenant database pooler. Addresses, not credentials -- the admin
    # credential rides in the caelus-tenant-db Secret, on the worker only.
    # These are here because two different things need them and neither is a
    # secret: the published DATABASE_URL points a tenant pod at the pooler, and
    # the tenant NetworkPolicy scopes its one database egress rule to that
    # namespace, pod label and port.
    CAELUS_TENANT_DB_POOLER_HOST      = "${kubernetes_service.tenant_pooler.metadata[0].name}.${var.namespace}.svc.cluster.local"
    CAELUS_TENANT_DB_POOLER_PORT      = "6432"
    CAELUS_TENANT_DB_POOLER_NAMESPACE = var.namespace
    CAELUS_TENANT_DB_POOLER_POD_LABEL = local.tenant_pooler_app_label

    # Where a stopped deployment's hostname is routed: this environment's own
    # API, which answers it with the parking page (parking-page spec).
    CAELUS_PARKING_HOST = "${kubernetes_service.api.metadata[0].name}.${var.namespace}.svc.cluster.local"
    CAELUS_PARKING_PORT = "8000"

    CAELUS_ARTIFACT_MAX_BYTES        = 200 * 1024 * 1024
    CAELUS_BUILDER_IMAGE             = var.builder_image
    CAELUS_BUILDS_NAMESPACE          = var.builds_namespace
    CAELUS_BUILD_MAX_IN_FLIGHT       = tostring(var.build_max_in_flight)
    CAELUS_BUILD_CACHE_VOLUMES       = tostring(var.build_cache_volumes)
    CAELUS_BUILD_CACHE_STORAGE_CLASS = var.build_cache_storage_class
    CAELUS_BUILD_CACHE_RESERVED      = var.build_cache_gc.reserved
    CAELUS_BUILD_CACHE_MAX_USED      = var.build_cache_gc.max_used
    CAELUS_BUILD_CACHE_MIN_FREE      = var.build_cache_gc.min_free
    CAELUS_BUILD_NODE_POOL           = var.build_node_pool
    CAELUS_BUILD_RUNTIME_CLASS       = var.build_runtime_class

    CAELUS_REGISTRY_HOST         = var.registry_host
    CAELUS_REGISTRY_TOKEN_ISSUER = var.registry_token_issuer

    # Deployment logs. Loki is a singleton in tf/deps, shared by both
    # workspaces, and is reached in-cluster -- it is deliberately not routed by
    # an Ingress, so a tenant cannot query it directly. It has
    # `auth_enabled = false` and holds every tenant's output *and* the
    # platform's own in one tenancy, which is why the API builds every selector
    # itself and accepts none from a client.
    #
    # Without this the API answers every log request with "log store is not
    # configured" -- the setting defaults to empty so that migrations, tests
    # and the operator CLI still construct settings without it.
    # The usage sampler's sources. Prometheus answers whether OpenCost's
    # exporter published over a window, which /allocation cannot say for
    # itself, and is read directly for tenant database sizes, published by the
    # exporter sidecar in tenant-db.tf in this namespace.
    CAELUS_OPENCOST_BASE_URL         = var.opencost_base_url
    CAELUS_PROMETHEUS_BASE_URL       = var.prometheus_base_url
    CAELUS_USAGE_TENANT_DB_NAMESPACE = var.namespace
    # Bucket sizes, published by the bucket size exporter beside Garage.
    CAELUS_USAGE_BUCKET_NAMESPACE = var.garage_namespace
    # Where the volume size exporter runs (volume-exporter.tf).
    CAELUS_USAGE_VOLUME_NAMESPACE = var.namespace

    CAELUS_LOKI_BASE_URL = var.loki_base_url
    # Below the shortest connection timeout in the path, which is not a
    # property of this repository: proxies on the client's side count too.
    # Re-measure against the live edge before raising it.
    CAELUS_LOG_KEEPALIVE_SECONDS = tostring(var.log_keepalive_seconds)

    # CAELUS_LOG_LEVEL    = "info"
    PYTHONUNBUFFERED = "1"

    # Trust X-Forwarded-For/Proto from the in-cluster Traefik pod so uvicorn
    # reports the real client IP instead of the proxy's pod IP. Value is the
    # k3s pod CIDR; uvicorn walks the XFF chain in reverse and returns the
    # first host outside this range.
    FORWARDED_ALLOW_IPS = "10.42.0.0/16"
  })
}
