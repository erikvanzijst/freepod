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
    "X-Freepod-Delegate",
    "Remote-User",
    "X-Forwarded-User",
    "X-Forwarded-Email",
    "X-Forwarded-Preferred-Username",
    "X-Auth-Request-User",
    "X-Auth-Request-Email",
  ]
  # The API paths anonymous callers may reach, base64url (no padding) of their
  # JSON array, as the verifier reads its `p` parameter.
  # tests/test_public_paths.py holds the file against the API's route table.
  platform_public_paths = jsondecode(file("${path.module}/platform-public-paths.json"))
  platform_public_param = replace(replace(replace(base64encode(jsonencode(local.platform_public_paths)), "=", ""), "+", "-"), "/", "_")

  apex_headers_middleware   = "${var.namespace}-${kubernetes_manifest.apex_headers.manifest.metadata.name}@kubernetescrd"
  strip_identity_middleware = "${var.namespace}-${kubernetes_manifest.strip_identity.manifest.metadata.name}@kubernetescrd"
}

# app-auth's verifier as forward-auth for the platform host (dashboard and API).
# authResponseHeaders lists every header the verifier may set, X-Freepod-Scope
# and X-Freepod-Delegate among them, plus Authorization, which it never sets, so
# Traefik deletes the client's copy on the way to the API. trustForwardHeader
# stays unset: the verifier binds sessions to X-Forwarded-Host and must get
# Traefik's own. authRequestHeaders stays unset too, so the verifier sees every
# header it reads (Cookie, Authorization, Accept, Sec-Fetch-*, Origin).
resource "kubernetes_manifest" "platform_auth" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "Middleware"
    metadata = {
      name      = "platform-auth"
      namespace = var.namespace
    }
    spec = {
      forwardAuth = {
        address = "${var.app_auth_verify_url}?p=${local.platform_public_param}"
        authResponseHeaders = [
          "Cookie",
          "X-Freepod-User",
          "X-Freepod-Email",
          "X-Freepod-Name",
          "X-Freepod-Jwt",
          "Remote-User",
          "X-Forwarded-User",
          "X-Forwarded-Email",
          "X-Freepod-Username",
          "X-Forwarded-Preferred-Username",
          "X-Freepod-Credential",
          "X-Freepod-Scope",
          "X-Freepod-Delegate",
          "Authorization",
        ]
      }
    }
  }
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

# Where a deployment redeems its credential for an access token
# (deployment-credentials D4). The client authenticates in the request, which
# must reach the API intact, and has no session, so this exact path bypasses
# authentication.
resource "kubernetes_ingress_v1" "oauth_token" {
  metadata {
    name      = "caelus-oauth-token-ingress"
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
          path      = "/api/oauth/token"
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
      # Public API reads are let through by platform-public-paths.json.
      # Anonymous calls elsewhere get a 401, which the SPA answers with the
      # landing page. The verifier answers /.freepod/auth itself, so that
      # path's backend is never reached.
      "traefik.ingress.kubernetes.io/router.middlewares" = "${local.strip_identity_middleware},${var.namespace}-${kubernetes_manifest.platform_auth.manifest.metadata.name}@kubernetescrd,${local.apex_headers_middleware}"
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
        path {
          path      = "/.freepod/auth"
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
    # news.<domain> is the news site, served by the same nginx (ui/nginx.conf).
    dynamic "rule" {
      for_each = [var.domain, "news.${var.domain}"]

      content {
        host = rule.value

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
}

# www.<domain> permanently redirects to the apex, path and query kept.
resource "kubernetes_manifest" "redirect_www" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "Middleware"
    metadata = {
      name      = "redirect-www"
      namespace = var.namespace
    }
    spec = {
      redirectRegex = {
        regex       = "^https://www\\.${replace(var.domain, ".", "\\.")}(.*)"
        replacement = "https://${var.domain}$${1}"
        permanent   = true
      }
    }
  }
}

resource "kubernetes_manifest" "www_route" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "IngressRoute"
    metadata = {
      name      = "www-redirect"
      namespace = var.namespace
    }
    spec = {
      entryPoints = ["websecure"]
      routes = [{
        match = "Host(`www.${var.domain}`)"
        kind  = "Rule"
        middlewares = [{
          name = kubernetes_manifest.redirect_www.manifest.metadata.name
        }]
        # Never reached: the redirect answers first.
        services = [{
          name = kubernetes_service.ui.metadata[0].name
          port = 80
        }]
      }]
      tls = {}
    }
  }
}
