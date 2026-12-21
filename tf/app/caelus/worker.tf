resource "kubernetes_deployment" "worker" {
  metadata {
    name      = "caelus-worker"
    namespace = var.namespace
    labels = {
      app = "caelus-worker"
    }
  }

  spec {
    replicas = 1

    selector {
      match_labels = {
        app = "caelus-worker"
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
          app = "caelus-worker"
        }
        annotations = {
          "checksum/config" = sha256(jsonencode(kubernetes_config_map.api.data))
          "checksum/s3"     = sha256(jsonencode(kubernetes_secret.s3.data))
          # Without this a bootstrap edit would sit in the ConfigMap unapplied
          # until some unrelated restart happened to pick it up.
          "checksum/tenant-bootstrap" = sha256(kubernetes_config_map.tenant_db_bootstrap.data["tenant-bootstrap.sql"])
          # Same reason as the line above, for the platform database's side.
          "checksum/ssh-resolver-bootstrap"      = sha256(kubernetes_config_map.ssh_resolver_bootstrap.data["ssh-resolver-bootstrap.sql"])
          "checksum/app-auth-bootstrap"          = sha256(kubernetes_config_map.app_auth_bootstrap.data["app-auth-bootstrap.sql"])
          "checksum/notifier-bootstrap"          = sha256(kubernetes_config_map.notifier_bootstrap.data["notifier-bootstrap.sql"])
          "checksum/postgres-exporter-bootstrap" = sha256(kubernetes_config_map.postgres_exporter_bootstrap.data["postgres-exporter-bootstrap.sql"])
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

        # Creates the SSH auth resolver's read-only role on the *platform*
        # database and grants it the tables it reads. After `migrate`
        # because a grant needs the table to exist, and init containers run in
        # order.
        init_container {
          name    = "ssh-resolver-db-bootstrap"
          image   = local.platform_db_image
          command = ["/bin/sh", "-c"]
          args = [
            <<-EOT
              set -e
              echo 'Provisioning the SSH resolver database role...'
              psql -q -v ON_ERROR_STOP=1 \
                -v ssh_resolver_password="$SSH_RESOLVER_PASSWORD" \
                -f /ssh-resolver-bootstrap/ssh-resolver-bootstrap.sql
              echo 'SSH resolver role ready'
            EOT
          ]

          env {
            name  = "PGHOST"
            value = "caelus-postgres.${var.namespace}.svc.cluster.local"
          }

          env {
            name  = "PGPORT"
            value = "5432"
          }

          env {
            name  = "PGUSER"
            value = var.db_user
          }

          env {
            name  = "PGDATABASE"
            value = var.db_name
          }

          env {
            name = "PGPASSWORD"
            value_from {
              secret_key_ref {
                name = "caelus-db"
                key  = "password"
              }
            }
          }

          env {
            name = "SSH_RESOLVER_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.ssh_resolver_db_bootstrap.metadata[0].name
                key  = "SSH_RESOLVER_PASSWORD"
              }
            }
          }

          volume_mount {
            name       = "ssh-resolver-bootstrap"
            mount_path = "/ssh-resolver-bootstrap"
            read_only  = true
          }
        }

        # The app authentication service's role, likewise after `migrate`.
        init_container {
          name    = "app-auth-db-bootstrap"
          image   = local.platform_db_image
          command = ["/bin/sh", "-c"]
          args = [
            <<-EOT
              set -e
              echo 'Provisioning the app-auth database role...'
              psql -q -v ON_ERROR_STOP=1 \
                -v app_auth_password="$APP_AUTH_PASSWORD" \
                -f /app-auth-bootstrap/app-auth-bootstrap.sql
              echo 'app-auth role ready'
            EOT
          ]

          env {
            name  = "PGHOST"
            value = "caelus-postgres.${var.namespace}.svc.cluster.local"
          }

          env {
            name  = "PGPORT"
            value = "5432"
          }

          env {
            name  = "PGUSER"
            value = var.db_user
          }

          env {
            name  = "PGDATABASE"
            value = var.db_name
          }

          env {
            name = "PGPASSWORD"
            value_from {
              secret_key_ref {
                name = "caelus-db"
                key  = "password"
              }
            }
          }

          env {
            name = "APP_AUTH_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.app_auth_db_bootstrap.metadata[0].name
                key  = "APP_AUTH_PASSWORD"
              }
            }
          }

          volume_mount {
            name       = "app-auth-bootstrap"
            mount_path = "/app-auth-bootstrap"
            read_only  = true
          }
        }

        # The notifier's role, likewise after `migrate`.
        init_container {
          name    = "notifier-db-bootstrap"
          image   = local.platform_db_image
          command = ["/bin/sh", "-c"]
          args = [
            <<-EOT
              set -e
              echo 'Provisioning the notifier database role...'
              psql -q -v ON_ERROR_STOP=1 \
                -v notifier_password="$NOTIFIER_PASSWORD" \
                -f /notifier-bootstrap/notifier-bootstrap.sql
              echo 'notifier role ready'
            EOT
          ]

          env {
            name  = "PGHOST"
            value = "caelus-postgres.${var.namespace}.svc.cluster.local"
          }

          env {
            name  = "PGPORT"
            value = "5432"
          }

          env {
            name  = "PGUSER"
            value = var.db_user
          }

          env {
            name  = "PGDATABASE"
            value = var.db_name
          }

          env {
            name = "PGPASSWORD"
            value_from {
              secret_key_ref {
                name = "caelus-db"
                key  = "password"
              }
            }
          }

          env {
            name = "NOTIFIER_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.notifier_db_bootstrap.metadata[0].name
                key  = "NOTIFIER_PASSWORD"
              }
            }
          }

          volume_mount {
            name       = "notifier-bootstrap"
            mount_path = "/notifier-bootstrap"
            read_only  = true
          }
        }

        # The platform database's metrics sidecar role.
        init_container {
          name    = "postgres-exporter-db-bootstrap"
          image   = local.platform_db_image
          command = ["/bin/sh", "-c"]
          args = [
            <<-EOT
              set -e
              echo 'Provisioning the postgres_exporter role...'
              psql -q -v ON_ERROR_STOP=1 \
                -v postgres_exporter_password="$POSTGRES_EXPORTER_PASSWORD" \
                -f /postgres-exporter-bootstrap/postgres-exporter-bootstrap.sql
              echo 'postgres_exporter role ready'
            EOT
          ]

          env {
            name  = "PGHOST"
            value = "caelus-postgres.${var.namespace}.svc.cluster.local"
          }

          env {
            name  = "PGPORT"
            value = "5432"
          }

          env {
            name  = "PGUSER"
            value = var.db_user
          }

          env {
            name  = "PGDATABASE"
            value = var.db_name
          }

          env {
            name = "PGPASSWORD"
            value_from {
              secret_key_ref {
                name = "caelus-db"
                key  = "password"
              }
            }
          }

          env {
            name = "POSTGRES_EXPORTER_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.postgres_exporter.metadata[0].name
                key  = "POSTGRES_EXPORTER_PASSWORD"
              }
            }
          }

          volume_mount {
            name       = "postgres-exporter-bootstrap"
            mount_path = "/postgres-exporter-bootstrap"
            read_only  = true
          }
        }

        # Bootstraps the tenant PostgreSQL cluster: the PUBLIC revocations,
        # caelus_admin and its grants, and pgbouncer_auth with its lookup
        # function. Init containers run in order, so this follows `migrate`.
        #
        # It gates the worker deliberately (design D6): a failed bootstrap
        # fails the init container, the pod never becomes ready, and the
        # previous ReplicaSet keeps reconciling. The alternative -- a Terraform
        # Job -- would let a worker start and then fail every reconcile that
        # touches a database.
        #
        # The worker rather than the API because it is the first process to
        # write to the tenant cluster, and because gating the API on it would
        # couple control-plane startup to tenant-cluster availability.
        init_container {
          name    = "tenant-db-bootstrap"
          image   = local.tenant_db_image
          command = ["/bin/sh", "-c"]
          args = [
            <<-EOT
              set -e
              echo 'Starting tenant database bootstrap...'
              psql -q -v ON_ERROR_STOP=1 \
                -v caelus_admin_password="$CAELUS_ADMIN_PASSWORD" \
                -v pgbouncer_auth_password="$PGBOUNCER_AUTH_PASSWORD" \
                -v postgres_exporter_password="$POSTGRES_EXPORTER_PASSWORD" \
                -f /bootstrap/tenant-bootstrap.sql
              echo 'Bootstrap complete'
            EOT
          ]

          env {
            name  = "PGHOST"
            value = "caelus-tenant-postgres.${var.namespace}.svc.cluster.local"
          }

          env {
            name  = "PGPORT"
            value = "5432"
          }

          # The one place a superuser credential is used. Every long-running
          # process below connects as caelus_admin instead.
          env {
            name  = "PGUSER"
            value = "postgres"
          }

          env {
            name  = "PGDATABASE"
            value = "postgres"
          }

          env {
            name = "PGPASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.tenant_db_bootstrap.metadata[0].name
                key  = "POSTGRES_PASSWORD"
              }
            }
          }

          env {
            name = "CAELUS_ADMIN_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.tenant_db_bootstrap.metadata[0].name
                key  = "CAELUS_ADMIN_PASSWORD"
              }
            }
          }

          env {
            name = "PGBOUNCER_AUTH_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.tenant_db_bootstrap.metadata[0].name
                key  = "PGBOUNCER_AUTH_PASSWORD"
              }
            }
          }

          env {
            name = "POSTGRES_EXPORTER_PASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.tenant_db_bootstrap.metadata[0].name
                key  = "POSTGRES_EXPORTER_PASSWORD"
              }
            }
          }

          volume_mount {
            name       = "tenant-db-bootstrap"
            mount_path = "/bootstrap"
            read_only  = true
          }
        }

        container {
          image             = var.api_image
          image_pull_policy = "Always"
          name              = "worker"
          command           = ["caelus", "worker", "--concurrency", "4"]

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

          env_from {
            secret_ref {
              name = kubernetes_secret.s3.metadata[0].name
            }
          }

          # The same keyring the API holds, and it must be the same: the worker
          # decrypts the release snapshot the API encrypted. A worker missing a
          # key the API is already writing with fails every rollout -- which is
          # what makes introducing a key two-phase (see variables.tf).
          env_from {
            secret_ref {
              name = kubernetes_secret.var_keys.metadata[0].name
            }
          }

          # The tenant cluster's admin credential and addresses. The reconciler
          # provisions a database per deployment whose product opts in, so the
          # worker holds this for the same reason it holds the Garage admin
          # token next door.
          env_from {
            secret_ref {
              name = kubernetes_secret.tenant_db.metadata[0].name
            }
          }

          # Derives each deployment's pull credential when publishing its Secret.
          env_from {
            secret_ref {
              name = kubernetes_secret.registry_pull_hmac.metadata[0].name
            }
          }

          # Derives each SSO-enabled deployment's OIDC client secret, likewise.
          env_from {
            secret_ref {
              name = kubernetes_secret.app_auth_oidc_client_keys.metadata[0].name
            }
          }

          # Derives each office tenant's secret, likewise.
          env_from {
            secret_ref {
              name = kubernetes_secret.office_tenant_key.metadata[0].name
            }
          }

          # Derives each opted-in deployment's credential, likewise.
          env_from {
            secret_ref {
              name = kubernetes_secret.deployment_credential_keys.metadata[0].name
            }
          }

          resources {
            requests = {
              cpu    = "20m"
              memory = "384Mi"
            }
          }
        }
        volume {
          name = "tenant-db-bootstrap"
          config_map {
            name = kubernetes_config_map.tenant_db_bootstrap.metadata[0].name
          }
        }

        volume {
          name = "ssh-resolver-bootstrap"
          config_map {
            name = kubernetes_config_map.ssh_resolver_bootstrap.metadata[0].name
          }
        }

        volume {
          name = "app-auth-bootstrap"
          config_map {
            name = kubernetes_config_map.app_auth_bootstrap.metadata[0].name
          }
        }

        volume {
          name = "notifier-bootstrap"
          config_map {
            name = kubernetes_config_map.notifier_bootstrap.metadata[0].name
          }
        }

        volume {
          name = "postgres-exporter-bootstrap"
          config_map {
            name = kubernetes_config_map.postgres_exporter_bootstrap.metadata[0].name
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
