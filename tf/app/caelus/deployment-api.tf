resource "kubernetes_deployment" "api" {
  metadata {
    name      = "caelus-api"
    namespace = var.namespace
    labels = {
      app = "caelus-api"
    }
  }

  spec {
    replicas = 1

    selector {
      match_labels = {
        app = "caelus-api"
      }
    }

    strategy {
      type = "RollingUpdate"
      rolling_update {
        max_surge       = 1
        max_unavailable = 0
      }
    }

    template {
      metadata {
        labels = {
          app = "caelus-api"
        }
        annotations = {
          "checksum/config" = sha256(jsonencode(kubernetes_config_map.api.data))
          "checksum/s3"     = sha256(jsonencode(kubernetes_secret.s3.data))
        }
      }

      spec {
        service_account_name = kubernetes_service_account.api.metadata[0].name

        init_container {
          name              = "migrate"
          image             = var.api_image
          image_pull_policy = "Always"
          command           = ["alembic", "upgrade", "head"]

          env_from {
            config_map_ref {
              name = "caelus-api-config"
            }
          }

          env_from {
            secret_ref {
              name = "caelus-db"
            }
          }
        }

        # Applies the catalog baked into the image at /app/products/catalog.
        # Init containers run in order, so this always follows `migrate` and can
        # rely on the schema being current. A malformed catalog exits non-zero,
        # which fails the init container: the new pod never becomes ready and
        # the previous ReplicaSet keeps serving the prior catalog.
        init_container {
          name              = "catalog"
          image             = var.api_image
          image_pull_policy = "Always"
          command           = ["caelus", "catalog", "apply"]

          env_from {
            config_map_ref {
              name = "caelus-api-config"
            }
          }

          env_from {
            secret_ref {
              name = "caelus-db"
            }
          }

          # The reconciler materializes product icons into CAELUS_STATIC_PATH,
          # so it needs the same persistent volume the API serves them from.
          # Without this mount the icons would be written to the init
          # container's ephemeral filesystem and vanish, leaving every curated
          # product with a stored rel_icon_path pointing at a missing file.
          volume_mount {
            name       = "static-data"
            mount_path = "/var/static"
          }
        }

        container {
          image             = var.api_image
          image_pull_policy = "Always"
          name              = "api"

          port {
            name           = "http"
            container_port = 8000
            protocol       = "TCP"
          }

          env_from {
            config_map_ref {
              name = "caelus-api-config"
            }
          }

          env_from {
            secret_ref {
              name = "caelus-db"
            }
          }

          # Garage S3 endpoint, bucket and access key for this environment.
          # Only the API gets these: it is the sole holder of the credentials
          # and the only thing that mints presigned URLs. Deliberately NOT on
          # the worker (worker.tf) — nothing there reads objects yet, and an
          # unused credential in a second pod is only extra exposure. Add it
          # there when, and only when, a worker task actually needs it.
          env_from {
            secret_ref {
              name = kubernetes_secret.s3.metadata[0].name
            }
          }

          # The var keyring. The API is where vars are written, and it verifies
          # this keyring covers everything already stored before it will serve
          # a single request -- a row whose key is gone can never be decrypted
          # again, and that has to surface here rather than inside a tenant's
          # later rollout.
          env_from {
            secret_ref {
              name = kubernetes_secret.var_keys.metadata[0].name
            }
          }

          env_from {
            secret_ref {
              name = kubernetes_secret.github_app.metadata[0].name
            }
          }

          # Both registry keys: the token endpoint verifies a pull credential
          # by recomputing it, then signs the token it issues.
          env_from {
            secret_ref {
              name = kubernetes_secret.registry_signing.metadata[0].name
            }
          }

          env_from {
            secret_ref {
              name = kubernetes_secret.registry_pull_hmac.metadata[0].name
            }
          }

          # Removing someone from an OIDC app's access list sends it a
          # back-channel logout token, signed as app-auth signs ID tokens.
          env_from {
            secret_ref {
              name = kubernetes_secret.app_auth_oidc_signing_keys.metadata[0].name
            }
          }

          # The token endpoint recomputes a deployment credential, then signs
          # the access token it issues.
          env_from {
            secret_ref {
              name = kubernetes_secret.deployment_credential_keys.metadata[0].name
            }
          }

          env_from {
            secret_ref {
              name = kubernetes_secret.platform_token_signing_keys.metadata[0].name
            }
          }

          volume_mount {
            name       = "static-data"
            mount_path = "/var/static"
          }

          resources {
            requests = {
              cpu    = "20m"
              memory = "224Mi"
            }
          }

          # Holds the old pod in service until Uvicorn answers. The docs page
          # touches no database, so a database outage never unreadies the API.
          # The Host header gets the probe past the parking-page host guard.
          readiness_probe {
            http_get {
              path = "/api/docs"
              port = 8000
              http_header {
                name  = "Host"
                value = var.domain
              }
            }
            period_seconds    = 1
            timeout_seconds   = 2
            success_threshold = 1
            failure_threshold = 3
          }

          # Keeps a stopping pod serving while Traefik drops it from its endpoints;
          # Uvicorn stops at SIGTERM, which would otherwise race that update.
          lifecycle {
            pre_stop {
              exec {
                command = ["sleep", "5"]
              }
            }
          }
        }
        volume {
          name = "static-data"
          persistent_volume_claim {
            claim_name = kubernetes_persistent_volume_claim.static_data.metadata[0].name
          }
        }
      }
    }
  }

  # Ignore restartedAt annotations written by `kubectl rollout restart`
  lifecycle {
    ignore_changes = [
      spec[0].template[0].metadata[0].annotations["kubectl.kubernetes.io/restartedAt"],
    ]
  }

  depends_on = [kubernetes_cluster_role_binding.api]
}
