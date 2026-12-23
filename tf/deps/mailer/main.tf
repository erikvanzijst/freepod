resource "kubernetes_config_map" "smtp_config" {
  metadata {
    name      = "smtp-config"
    namespace = var.namespace
  }

  data = {
    RELAY_HOST = var.smtp_host
    RELAY_PORT = var.smtp_port
    RELAY_USER = var.smtp_username
    # Longer than the 4d queue ttl, so delay warnings are never sent:
    # Scaleway TEM refuses the null sender they use.
    OPENSMTPD_BOUNCE_WARN = "5d"
  }
}

resource "kubernetes_secret" "relay_password" {
  metadata {
    name      = "smtp-relay-password"
    namespace = var.namespace
  }

  data = {
    RELAY_PASSWORD = var.smtp_password
  }
}

resource "kubernetes_deployment" "smtp" {
  metadata {
    name      = "smtp"
    namespace = var.namespace
    labels = {
      app = "smtp"
    }
  }

  spec {
    replicas = 1
    selector {
      match_labels = {
        app = "smtp"
      }
    }

    template {
      metadata {
        labels = {
          app = "smtp"
        }
      }

      spec {
        node_selector = {
          "caelus.dev/node-pool" = "system"
        }

        toleration {
          key      = "node-role.kubernetes.io/control-plane"
          operator = "Exists"
          effect   = "NoSchedule"
        }

        container {
          name  = "smtp"
          image = "wodby/opensmtpd:7.8@sha256:3e45bb12a89e6fd2fc68219eca59da3114e223002c809d883317c7be328dfbc6"

          port {
            container_port = 25
          }

          env_from {
            config_map_ref {
              name = kubernetes_config_map.smtp_config.metadata[0].name
            }
          }
          env_from {
            secret_ref {
              name = kubernetes_secret.relay_password.metadata[0].name
            }
          }

          readiness_probe {
            tcp_socket {
              port = 25
            }
            period_seconds = 30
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

resource "kubernetes_service" "smtp_relay_service" {
  metadata {
    name      = "smtp"
    namespace = var.namespace
  }

  spec {
    selector = {
      app = "smtp"
    }

    port {
      name        = "smtp"
      port        = 25
      target_port = 25
      protocol    = "TCP"
    }

    type = "ClusterIP"
  }
}
