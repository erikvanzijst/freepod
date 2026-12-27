# The keycloak role's password, which Keycloak connects with. It exists only
# in the state and in the Postgres and Keycloak Secrets.
resource "random_password" "db" {
  length  = 32
  special = false
}

resource "kubernetes_config_map" "postgres" {
  metadata {
    name      = "postgres"
    namespace = var.namespace
  }

  data = {
    PGDATA        = "/var/lib/postgresql/data/pgdata"
    POSTGRES_DB   = "keycloak"
    POSTGRES_USER = "keycloak"
  }
}

resource "kubernetes_secret" "postgres" {
  metadata {
    name      = "postgres"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    POSTGRES_PASSWORD = random_password.db.result
  }
}

resource "kubernetes_deployment" "postgres" {
  metadata {
    name      = "postgres"
    namespace = var.namespace
    labels = {
      app = "postgres"
    }
  }

  spec {
    replicas = 1

    selector {
      match_labels = {
        app = "postgres"
      }
    }

    # The claim is ReadWriteOncePod: a rolling update's new pod could never mount it.
    strategy {
      type = "Recreate"
    }

    template {
      metadata {
        labels = {
          app = "postgres"
        }
        # A new password restarts the pod, so the init container applies it.
        annotations = {
          "checksum/password" = sha256(random_password.db.result)
        }
      }

      spec {
        # POSTGRES_PASSWORD sets the role's password only when the image
        # creates the database. On an existing one, this sets it before the
        # server starts, in single-user mode, which needs no login. Error
        # statements are kept out of the log, since they would hold it.
        init_container {
          name  = "set-password"
          image = "postgres:17.12-alpine"
          command = ["sh", "-ec", <<-EOT
            [ -s "$PGDATA/PG_VERSION" ] || exit 0
            printf "ALTER ROLE keycloak PASSWORD '%s';\n" "$POSTGRES_PASSWORD" |
              postgres --single -D "$PGDATA" -c log_min_error_statement=panic keycloak >/dev/null
          EOT
          ]

          security_context {
            run_as_user  = 70
            run_as_group = 70
          }

          env_from {
            config_map_ref {
              name = kubernetes_config_map.postgres.metadata[0].name
            }
          }

          env_from {
            secret_ref {
              name = kubernetes_secret.postgres.metadata[0].name
            }
          }

          volume_mount {
            name       = "postgres-storage"
            mount_path = "/var/lib/postgresql/data"
          }
        }

        container {
          name  = "postgres"
          image = "postgres:17.12-alpine"

          env_from {
            config_map_ref {
              name = kubernetes_config_map.postgres.metadata[0].name
            }
          }

          env_from {
            secret_ref {
              name = kubernetes_secret.postgres.metadata[0].name
            }
          }

          port {
            container_port = 5432
          }

          resources {
            requests = {
              cpu    = "5m"
              memory = "64Mi"
            }
          }

          volume_mount {
            name       = "postgres-storage"
            mount_path = "/var/lib/postgresql/data"
          }
        }

        volume {
          name = "postgres-storage"
          persistent_volume_claim {
            claim_name = kubernetes_persistent_volume_claim.postgres_data.metadata[0].name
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

resource "kubernetes_service" "postgres" {
  metadata {
    name      = "postgres"
    namespace = var.namespace
  }

  spec {
    selector = {
      app = "postgres"
    }

    port {
      port        = 5432
      target_port = 5432
    }
  }
}
