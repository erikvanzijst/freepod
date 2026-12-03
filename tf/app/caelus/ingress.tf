# The SPA reads no cookies, so none are forwarded to nginx.
resource "kubernetes_manifest" "strip_cookie" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "Middleware"
    metadata = {
      name      = "strip-cookie"
      namespace = var.namespace
    }
    spec = {
      headers = {
        customRequestHeaders = {
          Cookie = ""
        }
      }
    }
  }
}

# Response headers for every route on the apex.
resource "kubernetes_manifest" "apex_headers" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "Middleware"
    metadata = {
      name      = "apex-headers"
      namespace = var.namespace
    }
    spec = {
      headers = {
        customFrameOptionsValue = "SAMEORIGIN"
        contentSecurityPolicy   = "frame-ancestors 'self'"
        contentTypeNosniff      = true
      }
    }
  }
}

# First on every route to the API, so the only identity the API sees is the one
# forward-auth set.
resource "kubernetes_manifest" "strip_identity" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "Middleware"
    metadata = {
      name      = "strip-identity"
      namespace = var.namespace
    }
    spec = {
      headers = {
        customRequestHeaders = { for h in local.identity_headers : h => "" }
      }
    }
  }
}

locals {
  identity_headers = [
    "X-Freepod-User",
    "X-Freepod-Email",
    "X-Freepod-Name",
    "X-Freepod-Username",
    "X-Freepod-Jwt",
    "X-Freepod-Credential",
    "X-Freepod-Scope",
    "Remote-User",
    "X-Forwarded-User",
    "X-Forwarded-Email",
    "X-Forwarded-Preferred-Username",
    "X-Auth-Request-User",
    "X-Auth-Request-Email",
  ]
  apex_headers_middleware   = "${var.namespace}-${kubernetes_manifest.apex_headers.manifest.metadata.name}@kubernetescrd"
  strip_identity_middleware = "${var.namespace}-${kubernetes_manifest.strip_identity.manifest.metadata.name}@kubernetescrd"
}

# Callers such as Mollie authenticate in the request itself, so no forward-auth.
resource "kubernetes_ingress_v1" "webhooks" {
  metadata {
    name      = "caelus-webhooks-ingress"
    namespace = var.namespace

    annotations = {
      "traefik.ingress.kubernetes.io/router.entrypoints" = "websecure"
      "traefik.ingress.kubernetes.io/router.middlewares" = "${local.strip_identity_middleware},${local.apex_headers_middleware}"
    }
  }

  spec {
    rule {
      host = var.domain

      http {
        path {
          path      = "/api/webhooks"
          path_type = "Prefix"

          backend {
            service {
              name = kubernetes_service.api.metadata[0].name
              port {
                number = 8000
              }
            }
          }
        }
      }
    }
  }
}

# The tenant registry's token realm. The node's container runtime sends its
# Basic credential, which must reach the API intact, and has no session, so
# this exact path bypasses authentication.
resource "kubernetes_ingress_v1" "registry_token" {
  metadata {
    name      = "caelus-registry-token-ingress"
    namespace = var.namespace

    annotations = {
      "traefik.ingress.kubernetes.io/router.entrypoints" = "websecure"
      "traefik.ingress.kubernetes.io/router.middlewares" = "${local.strip_identity_middleware},${local.apex_headers_middleware}"
    }
  }

  spec {
    rule {
      host = var.domain

      http {
        path {
          path      = "/api/registry/token"
          path_type = "Exact"

          backend {
            service {
              name = kubernetes_service.api.metadata[0].name
              port {
                number = 8000
              }
            }
          }
        }
      }
    }
  }
}

resource "kubernetes_ingress_v1" "caelus" {
  metadata {
    name      = "caelus-ingress"
    namespace = var.namespace

    annotations = {
      "traefik.ingress.kubernetes.io/router.entrypoints" = "websecure"
      # Public API reads are let through by oauth2-proxy's skip_auth_routes
      # (tf/app/login). Anonymous calls get a 401, which the SPA answers with
      # the landing page.
      "traefik.ingress.kubernetes.io/router.middlewares" = "${local.strip_identity_middleware},${var.ns_login}-forward-auth@kubernetescrd,${local.apex_headers_middleware}"
    }
  }

  spec {
    rule {
      host = var.domain

      http {
        path {
          path      = "/api"
          path_type = "Prefix"

          backend {
            service {
              name = kubernetes_service.api.metadata[0].name
              port {
                number = 8000
              }
            }
          }
        }
      }
    }
  }
}

# The SPA is served anonymously, so the landing page loads before sign-in. It
# decides between landing page and dashboard from GET /api/me.
resource "kubernetes_ingress_v1" "caelus_ui" {
  metadata {
    name      = "caelus-ui-ingress"
    namespace = var.namespace

    annotations = {
      "traefik.ingress.kubernetes.io/router.entrypoints" = "websecure"
      "traefik.ingress.kubernetes.io/router.middlewares" = "${local.apex_headers_middleware},${var.namespace}-${kubernetes_manifest.strip_cookie.manifest.metadata.name}@kubernetescrd"
    }
  }

  spec {
    rule {
      host = var.domain

      http {
        path {
          path      = "/"
          path_type = "Prefix"

          backend {
            service {
              name = kubernetes_service.ui.metadata[0].name
              port {
                number = 80
              }
            }
          }
        }
      }
    }
  }
}
