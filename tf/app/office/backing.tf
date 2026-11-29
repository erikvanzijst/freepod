# Postgres and RabbitMQ, each the Document Server's alone, each on a volume.
# RabbitMQ holds the tasks that build and save documents, among others.
#
# No Redis: this version keeps editing sessions in docservice's memory and
# never connects to one.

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
