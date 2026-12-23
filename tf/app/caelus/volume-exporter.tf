# The volume size exporter (daemons/volume-exporter): every claimed volume's
# allocated bytes in this environment's Ceph pool, read at a fixed interval and
# published for Prometheus, where the usage sampler reads it. Its Ceph login can
# only read that pool; it holds no Kubernetes or database access.
#
# Spec: openspec/specs/volume-size-exporter/spec.md

resource "kubernetes_secret" "volume_exporter" {
  metadata {
    name      = "caelus-volume-exporter"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CEPH_KEY = var.ceph_volume_exporter_key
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

    # One exporter at a time: the load on the storage cluster is one listing per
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
          # A changed key restarts the exporter.
          "checksum/secret" = sha256(jsonencode(kubernetes_secret.volume_exporter.data))
        }
      }

      spec {
        automount_service_account_token = false

        # Any of the three system nodes; if one fails, Kubernetes moves it to another.
        node_selector = {
          "caelus.dev/node-pool" = "system"
        }

        toleration {
          key      = "node-role.kubernetes.io/control-plane"
          operator = "Exists"
          effect   = "NoSchedule"
        }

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
            name  = "CEPH_MONITORS"
            value = join(",", var.ceph_monitors)
          }

          env {
            name  = "CEPH_USER"
            value = var.ceph_volume_exporter_user
          }

          env {
            name = "CEPH_KEY"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.volume_exporter.metadata[0].name
                key  = "CEPH_KEY"
              }
            }
          }

          # Ceph starts dozens of threads per refresh. With glibc's default of
          # arenas per core, memory settles at 88 MB instead of 55.
          env {
            name  = "MALLOC_ARENA_MAX"
            value = "2"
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

          # 55 MB resident, most of it Ceph's libraries, and steady over 380
          # refreshes; idle between them.
          resources {
            requests = {
              cpu    = "5m"
              memory = "64Mi"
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
