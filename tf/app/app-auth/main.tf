# app-auth: "Sign in with Freepod" for tenant apps and the platform host. One
# process, two listeners:
#
#   :8080  the verifier, reached only in-cluster by Traefik's forward-auth from
#          every auth-enabled custom deployment (chart: app-auth middleware);
#   :8081  the broker and OpenID Provider, the only listener exposed, on
#          login.<domain>.
#
# See daemons/app-auth/README.md and the app-authentication and
# app-oidc-provider design docs.

locals {
  labels = { app = "app-auth" }
}

# The session keyring. Every key seals the same way; the first seals, all open.
# Rotating: add a new key in FRONT of this one (id k2), apply, and drop k1 once
# sessions sealed with it have expired (7 days). Replacing k1 outright signs
# everyone out of every app.
resource "random_bytes" "session_key_k1" {
  length = 32
}

# The OpenID Provider's client keyring: every SSO-enabled deployment's client
# secret is derived from it, here and by the reconciler, which gets the same
# keyring through the oidc_client_keys output. Rotating: add a key in FRONT
# (id c2), apply, let the reconciler republish every SSO deployment's Secret
# and the apps restart, then drop c1. Replacing c1 outright breaks every SSO
# app's sign-in until it restarts with its republished secret.
resource "random_bytes" "oidc_client_key_c1" {
  length = 32
}

# The provider's ID token signing key, which the API also signs back-channel
# logout tokens with, through the oidc_signing_keys output. Rotating: add a key
# in FRONT of this one in local.oidc_signing_keys, apply, and drop the old one
# after five minutes (the ID token lifetime).
resource "tls_private_key" "oidc_signing_s1" {
  algorithm = "RSA"
  rsa_bits  = 2048
}

# The key the API signs its own access tokens with (POST /api/oauth/token),
# separate from the provider's so the two issuers stay apart at the signature.
# app-auth trusts its public half for the API's issuer only. Rotating: add a
# key in FRONT of this one in both locals below, apply, and drop the old one
# after five minutes (the token lifetime).
resource "tls_private_key" "platform_token_t1" {
  algorithm = "RSA"
  rsa_bits  = 2048
}

locals {
  oidc_client_keys  = "c1:${random_bytes.oidc_client_key_c1.base64}"
  oidc_signing_keys = tls_private_key.oidc_signing_s1.private_key_pem

  platform_token_signing_keys = tls_private_key.platform_token_t1.private_key_pem
  platform_token_public_keys  = tls_private_key.platform_token_t1.public_key_pem
}

resource "kubernetes_secret" "app_auth" {
  metadata {
    name      = "app-auth"
    namespace = var.namespace
  }

  data = {
    APP_AUTH_DATABASE_URL       = var.database_url
    APP_AUTH_SESSION_KEYS       = "k1:${random_bytes.session_key_k1.base64}"
    APP_AUTH_OIDC_CLIENT_SECRET = var.oidc_client_secret
    APP_AUTH_OIDC_CLIENT_KEYS   = local.oidc_client_keys
    APP_AUTH_OIDC_SIGNING_KEYS  = local.oidc_signing_keys
  }
}

resource "kubernetes_deployment" "app_auth" {
  metadata {
    name      = "app-auth"
    namespace = var.namespace
    labels    = local.labels
  }

  # Two replicas, since app-auth fronts the platform as well as tenant apps.
  # A pod's state is caches it rebuilds; codes, consent and ended sessions are
  # in the database.
  spec {
    replicas = 2

    selector {
      match_labels = local.labels
    }

    template {
      metadata {
        labels = local.labels
        annotations = {
          "checksum/secret" = sha256(jsonencode(kubernetes_secret.app_auth.data))
        }
      }

      spec {
        automount_service_account_token = false

        security_context {
          run_as_non_root = true
          run_as_user     = 65534
          seccomp_profile {
            type = "RuntimeDefault"
          }
        }

        container {
          name    = "app-auth"
          image   = var.image
          command = ["/app-auth"]

          port {
            name           = "verify"
            container_port = 8080
          }

          port {
            name           = "broker"
            container_port = 8081
          }

          env {
            name  = "APP_AUTH_LOGIN_URL"
            value = "https://login.${var.domain}"
          }

          env {
            name  = "APP_AUTH_TENANT_DOMAIN"
            value = var.tenant_domain
          }

          # The platform host, served without a deployment record; also where
          # product icons are served from for Keycloak's sign-in page.
          env {
            name  = "APP_AUTH_PLATFORM_URL"
            value = "https://${var.domain}"
          }

          env {
            name  = "APP_AUTH_API_AUDIENCE"
            value = var.api_audience
          }

          env {
            name  = "APP_AUTH_PLATFORM_TOKEN_KEYS"
            value = local.platform_token_public_keys
          }

          dynamic "env" {
            for_each = var.platform_group == "" ? [] : [var.platform_group]
            content {
              name  = "APP_AUTH_PLATFORM_GROUP"
              value = env.value
            }
          }

          env {
            name  = "APP_AUTH_OIDC_ISSUER"
            value = var.oidc_issuer
          }

          env {
            name  = "APP_AUTH_OIDC_CLIENT_ID"
            value = var.oidc_client_id
          }

          env_from {
            secret_ref {
              name = kubernetes_secret.app_auth.metadata[0].name
            }
          }

          # Readiness only, on the process: sessions are checked without the
          # database, so a database outage must not pull the pods out of
          # service. No liveness probe, for the ssh resolver's reason --
          # restarting fixes no dependency outage.
          readiness_probe {
            http_get {
              path = "/healthz"
              port = "verify"
            }
            period_seconds = 5
          }

          security_context {
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          resources {
            requests = {
              cpu    = "10m"
              memory = "16Mi"
            }
            limits = {
              memory = "128Mi"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      spec[0].template[0].metadata[0].annotations["kubectl.kubernetes.io/restartedAt"],
    ]
  }
}

resource "kubernetes_service" "app_auth" {
  metadata {
    name      = "app-auth"
    namespace = var.namespace
  }

  spec {
    selector = local.labels

    port {
      name        = "verify"
      port        = 8080
      target_port = "verify"
    }

    port {
      name        = "broker"
      port        = 8081
      target_port = "broker"
    }
  }
}

# Only the broker is public. The verifier's port is reachable in-cluster alone:
# nothing routes to it, and it is not in this route.
resource "kubernetes_manifest" "broker_route" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "IngressRoute"
    metadata = {
      name      = "app-auth-broker"
      namespace = var.namespace
    }
    spec = {
      entryPoints = ["websecure"]
      routes = [{
        match = "Host(`login.${var.domain}`)"
        kind  = "Rule"
        services = [{
          name = kubernetes_service.app_auth.metadata[0].name
          port = 8081
        }]
      }]
    }
  }
}

resource "kubernetes_pod_disruption_budget_v1" "app_auth" {
  metadata {
    name      = "app-auth"
    namespace = var.namespace
    labels    = local.labels
  }

  spec {
    min_available = 1
    selector {
      match_labels = local.labels
    }
  }
}
