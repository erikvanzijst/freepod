# Postgres, Redis and RabbitMQ, each the Document Server's alone, each on a
# volume. Redis holds who is editing what and the timers that save documents
# their editors left; RabbitMQ holds the tasks that build and save them. Losing
# either loses unsaved edits.

resource "kubernetes_stateful_set" "postgres" {
  metadata {
    name      = "office-postgres"
    namespace = var.namespace
  }

  spec {
    service_name = "office-postgres"
    replicas     = 1

    selector {
      match_labels = { app = "office-postgres" }
    }

    template {
      metadata {
        labels = { app = "office-postgres" }
      }

      spec {
        dynamic "toleration" {
          for_each = var.node_pool != "" ? [var.node_pool] : []
          content {
            key      = "caelus.dev/node-pool"
            operator = "Equal"
            value    = toleration.value
            effect   = "NoSchedule"
          }
        }

        dynamic "affinity" {
          for_each = var.node_pool != "" ? [var.node_pool] : []
          content {
            node_affinity {
              preferred_during_scheduling_ignored_during_execution {
                weight = 100
                preference {
                  match_expressions {
                    key      = "caelus.dev/node-pool"
                    operator = "In"
                    values   = [affinity.value]
                  }
                }
              }
            }
          }
        }

        container {
          name  = "postgres"
          image = var.postgres_image

          env {
            name  = "POSTGRES_DB"
            value = local.db_name
          }
          env {
            name  = "POSTGRES_USER"
            value = local.db_user
          }
          env {
            name = "POSTGRES_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.office.metadata[0].name
                key  = "DB_PWD"
              }
            }
          }
          env {
            name  = "PGDATA"
            value = "/var/lib/postgresql/data/pgdata"
          }

          port {
            name           = "postgres"
            container_port = 5432
          }

          resources {
            requests = {
              cpu    = "20m"
              memory = "64Mi"
            }
            limits = {
              memory = "512Mi"
            }
          }

          readiness_probe {
            exec {
              command = ["pg_isready", "-U", local.db_user, "-d", local.db_name]
            }
            period_seconds = 10
          }

          volume_mount {
            name       = "data"
            mount_path = "/var/lib/postgresql/data"
          }
        }
      }
    }

    volume_claim_template {
      metadata {
        name = "data"
      }

      spec {
        access_modes       = ["ReadWriteOncePod"]
        storage_class_name = var.storage_class
        resources {
          requests = {
            storage = "2Gi"
          }
        }
      }
    }
  }
}

resource "kubernetes_service" "postgres" {
  metadata {
    name      = "office-postgres"
    namespace = var.namespace
  }

  spec {
    selector = { app = "office-postgres" }

    port {
      port        = 5432
      target_port = "postgres"
    }
  }
}

resource "kubernetes_stateful_set" "redis" {
  metadata {
    name      = "office-redis"
    namespace = var.namespace
  }

  spec {
    service_name = "office-redis"
    replicas     = 1

    selector {
      match_labels = { app = "office-redis" }
    }

    template {
      metadata {
        labels = { app = "office-redis" }
      }

      spec {
        # A new volume holds lost+found, so the image leaves its ownership alone.
        security_context {
          fs_group               = 1000
          fs_group_change_policy = "OnRootMismatch"
        }

        dynamic "toleration" {
          for_each = var.node_pool != "" ? [var.node_pool] : []
          content {
            key      = "caelus.dev/node-pool"
            operator = "Equal"
            value    = toleration.value
            effect   = "NoSchedule"
          }
        }

        dynamic "affinity" {
          for_each = var.node_pool != "" ? [var.node_pool] : []
          content {
            node_affinity {
              preferred_during_scheduling_ignored_during_execution {
                weight = 100
                preference {
                  match_expressions {
                    key      = "caelus.dev/node-pool"
                    operator = "In"
                    values   = [affinity.value]
                  }
                }
              }
            }
          }
        }

        container {
          name  = "redis"
          image = var.redis_image
          args = [
            "redis-server", "--requirepass", "$(REDIS_PASSWORD)",
            "--save", "", "--appendonly", "yes", "--appendfsync", "everysec",
          ]

          env {
            name = "REDIS_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.office.metadata[0].name
                key  = "REDIS_SERVER_PWD"
              }
            }
          }

          port {
            name           = "redis"
            container_port = 6379
          }

          resources {
            requests = {
              cpu    = "10m"
              memory = "16Mi"
            }
            limits = {
              memory = "256Mi"
            }
          }

          readiness_probe {
            tcp_socket {
              port = "redis"
            }
            period_seconds = 10
          }

          volume_mount {
            name       = "data"
            mount_path = "/data"
          }
        }
      }
    }

    volume_claim_template {
      metadata {
        name = "data"
      }

      spec {
        access_modes       = ["ReadWriteOncePod"]
        storage_class_name = var.storage_class
        resources {
          requests = {
            storage = "1Gi"
          }
        }
      }
    }
  }
}

resource "kubernetes_service" "redis" {
  metadata {
    name      = "office-redis"
    namespace = var.namespace
  }

  spec {
    selector = { app = "office-redis" }

    port {
      port        = 6379
      target_port = "redis"
    }
  }
}

resource "kubernetes_stateful_set" "rabbitmq" {
  metadata {
    name      = "office-rabbitmq"
    namespace = var.namespace
  }

  spec {
    service_name = "office-rabbitmq"
    replicas     = 1

    selector {
      match_labels = { app = "office-rabbitmq" }
    }

    template {
      metadata {
        labels = { app = "office-rabbitmq" }
      }

      spec {
        dynamic "toleration" {
          for_each = var.node_pool != "" ? [var.node_pool] : []
          content {
            key      = "caelus.dev/node-pool"
            operator = "Equal"
            value    = toleration.value
            effect   = "NoSchedule"
          }
        }

        dynamic "affinity" {
          for_each = var.node_pool != "" ? [var.node_pool] : []
          content {
            node_affinity {
              preferred_during_scheduling_ignored_during_execution {
                weight = 100
                preference {
                  match_expressions {
                    key      = "caelus.dev/node-pool"
                    operator = "In"
                    values   = [affinity.value]
                  }
                }
              }
            }
          }
        }

        container {
          name  = "rabbitmq"
          image = var.rabbitmq_image

          env {
            name  = "RABBITMQ_DEFAULT_USER"
            value = local.amqp_user
          }
          env {
            name = "RABBITMQ_DEFAULT_PASS"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.office.metadata[0].name
                key  = "AMQP_PWD"
              }
            }
          }

          port {
            name           = "amqp"
            container_port = 5672
          }

          resources {
            requests = {
              cpu    = "20m"
              memory = "128Mi"
            }
            limits = {
              memory = "512Mi"
            }
          }

          readiness_probe {
            exec {
              command = ["rabbitmq-diagnostics", "-q", "check_port_connectivity"]
            }
            period_seconds  = 15
            timeout_seconds = 10
          }

          volume_mount {
            name       = "data"
            mount_path = "/var/lib/rabbitmq"
          }
        }
      }
    }

    volume_claim_template {
      metadata {
        name = "data"
      }

      spec {
        access_modes       = ["ReadWriteOncePod"]
        storage_class_name = var.storage_class
        resources {
          requests = {
            storage = "1Gi"
          }
        }
      }
    }
  }
}

resource "kubernetes_service" "rabbitmq" {
  metadata {
    name      = "office-rabbitmq"
    namespace = var.namespace
  }

  spec {
    selector = { app = "office-rabbitmq" }

    port {
      port        = 5672
      target_port = "amqp"
    }
  }
}
