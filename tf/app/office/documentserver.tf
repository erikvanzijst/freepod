locals {
  upgrade_script = <<-EOT
    set -euo pipefail
    db="-v ON_ERROR_STOP=1 -q -h office-postgres -U ${local.db_user} -d ${local.db_name}"
    inactive="http://${kubernetes_service.docservice.metadata[0].name}:8000/internal/cluster/inactive"
    until pg_isready -q -h office-postgres -U ${local.db_user}; do sleep 2; done
    if [ "$(psql $db -tAc "select to_regclass('task_result') is not null")" = t ]; then
      echo "saving open documents"
      result=$(curl -sS -X PUT --max-time 2100 "$inactive") || result="unreachable"
      if [ "$result" != true ]; then
        echo "the Document Server could not save its open documents: $result" >&2
        exit 1
      fi
      psql $db -f /scripts/schema/postgresql/removetbl.sql
    fi
    psql $db -f /scripts/schema/postgresql/createdb.sql
    echo "schema of ${var.utils_image} in place"
  EOT

  # Only the tenants sidecar talks to the Kubernetes API, so only it mounts a token.
  sidecar_container = {
    name  = "tenants"
    image = var.sidecar_image
    env = {
      LABEL             = var.tenant_secret_label
      LABEL_VALUE       = "true"
      RESOURCE          = "secret"
      METHOD            = "WATCH"
      FOLDER            = "/tenants"
      DEFAULT_FILE_MODE = "400"
    }
  }

  # The schema is rebuilt for every new Document Server version, and the pods
  # roll with it, which also clears the inactive flag the upgrade Job sets.
  upgrade_hash       = substr(sha256(join("\n", [var.docs_image, var.utils_image])), 0, 10)
  upgrade_annotation = { "caelus.dev/office-upgrade" = local.upgrade_hash }
}

resource "kubernetes_service" "docservice" {
  metadata {
    name      = "office-docservice"
    namespace = var.namespace
  }

  spec {
    selector = { app = "office-docservice" }

    port {
      name        = "docservice"
      port        = 8000
      target_port = "docservice"
    }
  }
}

# Upstream's own upgrade path: the database holds only the state of documents
# being edited, so instead of migrating it, a running server is made to save
# every open document to its tenant and go inactive, and the tables are dropped
# and created anew from the new version's schema.
resource "kubernetes_job" "upgrade" {
  metadata {
    name      = "office-upgrade-${local.upgrade_hash}"
    namespace = var.namespace
  }

  spec {
    backoff_limit = 2

    template {
      metadata {
        labels = { app = "office-upgrade" }
      }

      spec {
        restart_policy = "Never"

        container {
          name    = "upgrade"
          image   = var.utils_image
          command = ["/bin/bash", "-c", local.upgrade_script]

          env {
            name = "PGPASSWORD"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.office.metadata[0].name
                key  = "DB_PWD"
              }
            }
          }
        }
      }
    }
  }

  wait_for_completion = true

  timeouts {
    create = "40m"
  }

  depends_on = [kubernetes_stateful_set.postgres]
}

resource "kubernetes_deployment" "docservice" {
  metadata {
    name      = "office-docservice"
    namespace = var.namespace
  }

  spec {
    replicas = 1

    # Editing sessions live in the process's memory, so an old and a new pod
    # must never both hold one.
    strategy {
      type = "Recreate"
    }

    selector {
      match_labels = { app = "office-docservice" }
    }

    template {
      metadata {
        labels = { app = "office-docservice" }
        annotations = merge(local.upgrade_annotation, {
          "checksum/config" = sha256(join("\n", [local.config, local.env_config, jsonencode(local.env)]))
        })
      }

      spec {
        service_account_name            = kubernetes_service_account.office.metadata[0].name
        automount_service_account_token = false
        runtime_class_name              = var.runtime_class != "" ? var.runtime_class : null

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

        # Every tenant's secret is on disk before the Document Server starts;
        # the watching sidecar below keeps it current from then on.
        init_container {
          name  = "tenants-init"
          image = local.sidecar_container.image

          dynamic "env" {
            for_each = merge(local.sidecar_container.env, { METHOD = "LIST" })
            content {
              name  = env.key
              value = env.value
            }
          }

          security_context {
            run_as_user                = local.ds_uid
            run_as_group               = local.ds_gid
            run_as_non_root            = true
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          volume_mount {
            name       = "tenants"
            mount_path = "/tenants"
          }
          volume_mount {
            name       = "kube-api"
            mount_path = "/var/run/secrets/kubernetes.io/serviceaccount"
            read_only  = true
          }
        }

        container {
          name    = "proxy"
          image   = var.docs_image
          command = ["/usr/local/bin/proxy-docker-entrypoint.sh"]

          env_from {
            config_map_ref {
              name = kubernetes_config_map.env.metadata[0].name
            }
          }

          env {
            name = "SECURE_LINK_SECRET"
            value_from {
              secret_key_ref {
                name = kubernetes_secret.office.metadata[0].name
                key  = "SECURE_LINK_SECRET"
              }
            }
          }

          port {
            name           = "http"
            container_port = 8888
          }

          resources {
            requests = {
              cpu    = "10m"
              memory = "32Mi"
            }
            limits = {
              memory = "256Mi"
            }
          }

          readiness_probe {
            http_get {
              path = "/index.html"
              port = "http"
              http_header {
                name  = "Host"
                value = "localhost"
              }
            }
            period_seconds = 10
          }
        }

        container {
          name  = "docservice"
          image = var.docs_image
          args  = ["docservice"]

          env_from {
            config_map_ref {
              name = kubernetes_config_map.env.metadata[0].name
            }
          }
          env_from {
            secret_ref {
              name = kubernetes_secret.office.metadata[0].name
            }
          }
          env_from {
            secret_ref {
              name = kubernetes_secret.cache.metadata[0].name
            }
          }

          port {
            name           = "docservice"
            container_port = 8000
          }

          resources {
            requests = {
              cpu    = "${50 + local.sandbox_cpu_m}m"
              memory = "${256 + local.sandbox_mem_mi}Mi"
            }
            limits = {
              memory = "${2048 + local.sandbox_mem_mi}Mi"
            }
          }

          startup_probe {
            http_get {
              path = "/index.html"
              port = "docservice"
              http_header {
                name  = "Host"
                value = "localhost"
              }
            }
            period_seconds    = 5
            failure_threshold = 60
          }

          readiness_probe {
            http_get {
              path = "/index.html"
              port = "docservice"
              http_header {
                name  = "Host"
                value = "localhost"
              }
            }
            period_seconds = 10
          }

          liveness_probe {
            http_get {
              path = "/index.html"
              port = "docservice"
              http_header {
                name  = "Host"
                value = "localhost"
              }
            }
            period_seconds    = 30
            failure_threshold = 4
          }

          volume_mount {
            name       = "config"
            mount_path = "${local.conf_dir}/local.json"
            sub_path   = "local.json"
          }
          volume_mount {
            name       = "config"
            mount_path = "${local.conf_dir}/custom-environment-variables.json"
            sub_path   = "custom-environment-variables.json"
          }
          volume_mount {
            name       = "tenants"
            mount_path = local.tenants
            read_only  = true
          }
          volume_mount {
            name       = "tmp"
            mount_path = "/tmp"
          }
        }

        container {
          name  = local.sidecar_container.name
          image = local.sidecar_container.image

          dynamic "env" {
            for_each = local.sidecar_container.env
            content {
              name  = env.key
              value = env.value
            }
          }

          security_context {
            run_as_user                = local.ds_uid
            run_as_group               = local.ds_gid
            run_as_non_root            = true
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          resources {
            requests = {
              cpu    = "5m"
              memory = "48Mi"
            }
            limits = {
              memory = "128Mi"
            }
          }

          readiness_probe {
            http_get {
              path = "/healthz"
              port = 8080
            }
            period_seconds = 10
          }

          volume_mount {
            name       = "tenants"
            mount_path = "/tenants"
          }
          volume_mount {
            name       = "kube-api"
            mount_path = "/var/run/secrets/kubernetes.io/serviceaccount"
            read_only  = true
          }
        }

        volume {
          name = "config"
          config_map {
            name = kubernetes_config_map.config.metadata[0].name
          }
        }
        volume {
          name = "tenants"
          empty_dir {}
        }
        volume {
          name = "tmp"
          empty_dir {}
        }
        volume {
          name = "kube-api"
          projected {
            sources {
              service_account_token {
                path               = "token"
                expiration_seconds = 3600
              }
            }
            sources {
              config_map {
                name = "kube-root-ca.crt"
                items {
                  key  = "ca.crt"
                  path = "ca.crt"
                }
              }
            }
            sources {
              downward_api {
                items {
                  path = "namespace"
                  field_ref {
                    field_path = "metadata.namespace"
                  }
                }
              }
            }
          }
        }
      }
    }
  }

  depends_on = [kubernetes_job.upgrade]
}

resource "kubernetes_deployment" "converter" {
  metadata {
    name      = "office-converter"
    namespace = var.namespace
  }

  spec {
    replicas = 1

    selector {
      match_labels = { app = "office-converter" }
    }

    template {
      metadata {
        labels = { app = "office-converter" }
        annotations = merge(local.upgrade_annotation, {
          "checksum/config" = sha256(join("\n", [local.config, local.env_config, jsonencode(local.env)]))
        })
      }

      spec {
        service_account_name            = kubernetes_service_account.office.metadata[0].name
        automount_service_account_token = false
        runtime_class_name              = var.runtime_class != "" ? var.runtime_class : null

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

        # Every tenant's secret is on disk before the Document Server starts;
        # the watching sidecar below keeps it current from then on.
        init_container {
          name  = "tenants-init"
          image = local.sidecar_container.image

          dynamic "env" {
            for_each = merge(local.sidecar_container.env, { METHOD = "LIST" })
            content {
              name  = env.key
              value = env.value
            }
          }

          security_context {
            run_as_user                = local.ds_uid
            run_as_group               = local.ds_gid
            run_as_non_root            = true
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          volume_mount {
            name       = "tenants"
            mount_path = "/tenants"
          }
          volume_mount {
            name       = "kube-api"
            mount_path = "/var/run/secrets/kubernetes.io/serviceaccount"
            read_only  = true
          }
        }

        container {
          name  = "converter"
          image = var.docs_image
          args  = ["converter"]

          env_from {
            config_map_ref {
              name = kubernetes_config_map.env.metadata[0].name
            }
          }
          env_from {
            secret_ref {
              name = kubernetes_secret.office.metadata[0].name
            }
          }
          env_from {
            secret_ref {
              name = kubernetes_secret.cache.metadata[0].name
            }
          }

          resources {
            requests = {
              cpu    = "${50 + local.sandbox_cpu_m}m"
              memory = "${384 + local.sandbox_mem_mi}Mi"
            }
            limits = {
              memory = "${3072 + local.sandbox_mem_mi}Mi"
            }
          }

          volume_mount {
            name       = "config"
            mount_path = "${local.conf_dir}/local.json"
            sub_path   = "local.json"
          }
          volume_mount {
            name       = "config"
            mount_path = "${local.conf_dir}/custom-environment-variables.json"
            sub_path   = "custom-environment-variables.json"
          }
          volume_mount {
            name       = "tenants"
            mount_path = local.tenants
            read_only  = true
          }
          volume_mount {
            name       = "tmp"
            mount_path = "/tmp"
          }
        }

        container {
          name  = local.sidecar_container.name
          image = local.sidecar_container.image

          dynamic "env" {
            for_each = local.sidecar_container.env
            content {
              name  = env.key
              value = env.value
            }
          }

          security_context {
            run_as_user                = local.ds_uid
            run_as_group               = local.ds_gid
            run_as_non_root            = true
            allow_privilege_escalation = false
            read_only_root_filesystem  = true
            capabilities {
              drop = ["ALL"]
            }
          }

          resources {
            requests = {
              cpu    = "5m"
              memory = "48Mi"
            }
            limits = {
              memory = "128Mi"
            }
          }

          readiness_probe {
            http_get {
              path = "/healthz"
              port = 8080
            }
            period_seconds = 10
          }

          volume_mount {
            name       = "tenants"
            mount_path = "/tenants"
          }
          volume_mount {
            name       = "kube-api"
            mount_path = "/var/run/secrets/kubernetes.io/serviceaccount"
            read_only  = true
          }
        }

        volume {
          name = "config"
          config_map {
            name = kubernetes_config_map.config.metadata[0].name
          }
        }
        volume {
          name = "tenants"
          empty_dir {}
        }
        volume {
          name = "tmp"
          empty_dir {}
        }
        volume {
          name = "kube-api"
          projected {
            sources {
              service_account_token {
                path               = "token"
                expiration_seconds = 3600
              }
            }
            sources {
              config_map {
                name = "kube-root-ca.crt"
                items {
                  key  = "ca.crt"
                  path = "ca.crt"
                }
              }
            }
            sources {
              downward_api {
                items {
                  path = "namespace"
                  field_ref {
                    field_path = "metadata.namespace"
                  }
                }
              }
            }
          }
        }
      }
    }
  }

  depends_on = [kubernetes_job.upgrade]
}
