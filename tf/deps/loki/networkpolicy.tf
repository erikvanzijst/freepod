# Loki has no authentication and holds every tenant's logs along with the
# platform's, so only its own clients may connect to it: everything in this
# namespace (Alloy writes, Grafana queries, Prometheus scrapes, and Loki's own
# gateway, canary and caches), and the platform components listed here.
locals {
  platform_clients = {
    caelus-api      = ["caelus", "caelus-dev"]
    caelus-worker   = ["caelus", "caelus-dev"]
    bucket-exporter = ["caelus-garage", "caelus-garage-dev"]
  }
}

resource "kubernetes_network_policy" "loki" {
  metadata {
    name      = "loki-ingress"
    namespace = var.namespace

    labels = {
      "app.kubernetes.io/managed-by" = "terraform"
    }
  }

  spec {
    pod_selector {
      match_labels = {
        "app.kubernetes.io/name" = "loki"
      }
    }
    policy_types = ["Ingress"]

    ingress {
      from {
        pod_selector {}
      }
    }

    ingress {
      dynamic "from" {
        for_each = local.platform_clients
        content {
          namespace_selector {
            match_expressions {
              key      = "kubernetes.io/metadata.name"
              operator = "In"
              values   = from.value
            }
          }
          pod_selector {
            match_labels = {
              app = from.key
            }
          }
        }
      }
      ports {
        port     = "3100"
        protocol = "TCP"
      }
    }
  }
}
