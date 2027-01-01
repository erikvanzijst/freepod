resource "kubernetes_deployment" "billing_worker" {
  metadata {
    name      = "caelus-billing-worker"
    namespace = var.namespace
    labels = {
      app = "caelus-billing-worker"
    }
  }

  spec {
    # A second replica would buy nothing: making a bill locks its account, and
    # the loser finds the bill already made.
    replicas = 1

    selector {
      match_labels = {
        app = "caelus-billing-worker"
      }
    }

    strategy {
      type = "Recreate"
    }

    template {
      metadata {
        labels = {
          app = "caelus-billing-worker"
        }
        annotations = {
          "checksum/config" = sha256(jsonencode(kubernetes_config_map.api.data))
        }
      }

      spec {
        # Migrations run here as well as on the API, for the same reason
        # `caelus-worker` does: `api_image` is a moving tag, so a pod can start
        # on an image newer than the schema any other pod migrated to. Reaching
        # head itself is what makes this worker independent of rollout order.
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

        container {
          image             = var.api_image
          image_pull_policy = "Always"
          name              = "billing-worker"
          command           = ["caelus", "billing-worker"]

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

          # Deliberately no caelus-var-keys, as on usage-worker: it decrypts no
          # tenant secret.

          resources {
            requests = {
              memory = "160Mi"
              cpu    = "10m"
            }
            limits = {
              memory = "256Mi"
              cpu    = "200m"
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
