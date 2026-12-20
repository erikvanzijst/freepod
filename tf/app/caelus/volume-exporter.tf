# The volume size exporter (daemons/volume-exporter): every claimed volume's
# allocated bytes in this environment's Ceph pool, listed through the Ceph
# dashboard's REST API at a fixed interval and published for Prometheus, where
# the usage sampler reads it. Its dashboard user's role reads RBD images and
# nothing else; it holds no Ceph key and no Kubernetes or database access.
#
# Not on the tenant node: no toleration for its taint, and its VM firewall
# doesn't reach the dashboard's port anyway.
#
# Spec: openspec/specs/volume-size-exporter/spec.md

resource "kubernetes_secret" "volume_exporter" {
  metadata {
    name      = "caelus-volume-exporter"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CEPH_DASHBOARD_PASSWORD     = var.ceph_dashboard_password
    CEPH_DASHBOARD_CERTIFICATES = var.ceph_dashboard_certificates
  }
}

resource "kubernetes_deployment" "volume_exporter" {
  metadata {
    name      = "volume-exporter"
    namespace = var.namespace
    labels    = { app = "volume-exporter" }
  }

  spec {
    replicas = 1

    # One exporter at a time: the load on the Ceph manager is one listing per
    # interval, not two.
    strategy {
      type = "Recreate"
    }

    selector {
      match_labels = { app = "volume-exporter" }
    }

    template {
      metadata {
        labels = { app = "volume-exporter" }
        annotations = {
          # A changed password or certificate restarts the exporter.
          "checksum/secret" = sha256(jsonencode(kubernetes_secret.volume_exporter.data))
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
          name    = "volume-exporter"
          image   = var.volume_exporter_image
          command = ["/volume-exporter"]

          port {
            name           = "metrics"
            container_port = 9100
          }

          env {
            name  = "CEPH_DASHBOARD_URLS"
            value = join(",", var.ceph_dashboard_urls)
          }

          env {
            name  = "CEPH_DASHBOARD_USER"
            value = var.ceph_dashboard_user
          }

          env {
            name = "CEPH_DASHBOARD_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.volume_exporter.metadata[0].name
                key  = "CEPH_DASHBOARD_PASSWORD"
              }
            }
          }

          env {
            name = "CEPH_DASHBOARD_CERTIFICATES"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.volume_exporter.metadata[0].name
                key  = "CEPH_DASHBOARD_CERTIFICATES"
              }
            }
          }

          env {
            name  = "CEPH_POOL"
            value = var.ceph_pool
          }

          readiness_probe {
            http_get {
              path = "/healthz"
              port = "metrics"
            }
            period_seconds = 10
          }

          security_context {
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          # Idle between listings, every 5 minutes; a listing holds one JSON
          # response of a few hundred KB.
          resources {
            requests = {
              cpu    = "5m"
              memory = "16Mi"
            }
            limits = {
              memory = "64Mi"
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

# Scraped through the annotation, like the bucket exporter. ClusterIP and never
# routed: sizes are for the cluster only.
resource "kubernetes_service" "volume_exporter" {
  metadata {
    name      = "volume-exporter"
    namespace = var.namespace
    annotations = {
      "prometheus.io/scrape" = "true"
      "prometheus.io/port"   = "9100"
    }
  }

  spec {
    selector = { app = "volume-exporter" }

    port {
      name        = "metrics"
      port        = 9100
      target_port = "metrics"
    }
  }
}
