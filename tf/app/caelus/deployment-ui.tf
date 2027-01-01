resource "kubernetes_deployment" "ui" {
  metadata {
    name      = "caelus-ui"
    namespace = var.namespace
    labels = {
      app = "caelus-ui"
    }
  }

  spec {
    replicas = 1

    selector {
      match_labels = {
        app = "caelus-ui"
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
          app = "caelus-ui"
        }
      }

      spec {
        container {
          image             = var.ui_image
          image_pull_policy = "Always"
          name              = "ui"

          port {
            name           = "http"
            container_port = 80
            protocol       = "TCP"
          }

          resources {
            requests = {
              cpu    = "5m"
              memory = "16Mi"
            }
          }

          # Holds the old pod in service until nginx answers, which takes one
          # good response.
          readiness_probe {
            http_get {
              path = "/"
              port = "http"
            }
            period_seconds    = 1
            timeout_seconds   = 1
            success_threshold = 1
            failure_threshold = 3
          }

          # Keeps a stopping pod serving while Traefik drops it from its endpoints.
          lifecycle {
            pre_stop {
              exec {
                command = ["sleep", "5"]
              }
            }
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
}
