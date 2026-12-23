# The environment's shared Euro-Office Document Server, split the way
# Euro-Office's own Kubernetes chart splits it: a docservice pod (nginx proxy and
# docservice), a converter pod, and Postgres and RabbitMQ of their own.
# Docservice and converter exchange files through a Garage bucket.
#
# Each opted-in deployment is one tenant: its editor host is
# <deployment id>.<base_domain>, and the reconciler publishes its secret as a
# labeled Secret here, which a sidecar in each Document Server pod writes to
# tenants/<deployment id>/secret.key.

locals {
  company   = "euro-office"
  conf_dir  = "/etc/${local.company}/documentserver"
  tenants   = "/var/www/${local.company}/Data/tenants"
  tls       = "office-tls"
  db_name   = "office"
  db_user   = "office"
  amqp_user = "office"

  # The gVisor sandbox's own CPU and memory, added to the docservice and converter
  # containers' requests and memory limits when they run sandboxed.
  sandbox_cpu_m  = var.runtime_class != "" ? 10 : 0
  sandbox_mem_mi = var.runtime_class != "" ? 80 : 0

  # The image's own user, so the Document Server can read what the sidecar writes.
  ds_uid = 101
  ds_gid = 101

  s3_storage = {
    name             = "storage-s3"
    endpoint         = "http://garage-s3.${var.garage_namespace}.svc.cluster.local:3900"
    region           = var.s3_region
    bucketName       = var.cache_bucket
    sslEnabled       = false
    s3ForcePathStyle = true
  }

  config = jsonencode({
    tenants = {
      baseDir    = local.tenants
      baseDomain = var.base_domain
      cache      = { stdTTL = 60 }
    }
    FileConverter = {
      converter = { maxprocesscount = var.converter_process_share }
    }
    storage           = local.s3_storage
    persistentStorage = local.s3_storage
  })

  # node-config reads these from the environment, so the keys never sit in a ConfigMap.
  env_config = jsonencode({
    storage           = { accessKeyId = "S3_ACCESS_KEY_ID", secretAccessKey = "S3_SECRET_ACCESS_KEY" }
    persistentStorage = { accessKeyId = "S3_ACCESS_KEY_ID", secretAccessKey = "S3_SECRET_ACCESS_KEY" }
  })

  env = {
    COMPANY_NAME              = local.company
    DB_TYPE                   = "postgres"
    DB_HOST                   = "office-postgres"
    DB_PORT                   = "5432"
    DB_NAME                   = local.db_name
    DB_USER                   = local.db_user
    AMQP_TYPE                 = "rabbitmq"
    AMQP_HOST                 = "office-rabbitmq"
    AMQP_PORT                 = "5672"
    AMQP_USER                 = local.amqp_user
    AMQP_PROTO                = "amqp"
    AMQP_VHOST                = "/"
    STORAGE_SUBDIRECTORY_NAME = "v9.3.8"
    JWT_ENABLED               = "true"
    LOG_LEVEL                 = "WARN"
  }
}

resource "random_password" "db" {
  length  = 32
  special = false
}

resource "random_password" "amqp" {
  length  = 32
  special = false
}

resource "random_password" "secure_link" {
  length  = 32
  special = false
}

# Signs for the default tenant, which no deployment is: requests for base_domain
# itself or for localhost, as the probes send. Nobody is given it.
resource "random_password" "default_secret" {
  length  = 48
  special = false
}

# The reconciler derives each tenant's secret from this, so it is never stored.
resource "random_password" "tenant_key" {
  length  = 48
  special = false
}

resource "kubernetes_secret" "office" {
  metadata {
    name      = "office"
    namespace = var.namespace
  }

  data = {
    JWT_SECRET         = random_password.default_secret.result
    SECURE_LINK_SECRET = random_password.secure_link.result
    DB_PWD             = random_password.db.result
    AMQP_PWD           = random_password.amqp.result
  }
}

resource "kubernetes_secret" "cache" {
  metadata {
    name      = "office-s3"
    namespace = var.namespace
  }

  data = {
    S3_ACCESS_KEY_ID     = var.cache_credentials.access_key_id
    S3_SECRET_ACCESS_KEY = var.cache_credentials.secret_access_key
  }
}

resource "kubernetes_config_map" "env" {
  metadata {
    name      = "office-env"
    namespace = var.namespace
  }

  data = local.env
}

resource "kubernetes_config_map" "config" {
  metadata {
    name      = "office-config"
    namespace = var.namespace
  }

  data = {
    "local.json"                        = local.config
    "custom-environment-variables.json" = local.env_config
  }
}

resource "kubernetes_service_account" "office" {
  metadata {
    name      = "office"
    namespace = var.namespace
  }

  automount_service_account_token = false
}

resource "kubernetes_role" "tenant_reader" {
  metadata {
    name      = "office-tenant-reader"
    namespace = var.namespace
  }

  rule {
    api_groups = [""]
    resources  = ["secrets"]
    verbs      = ["get", "list", "watch"]
  }
}

resource "kubernetes_role_binding" "tenant_reader" {
  metadata {
    name      = "office-tenant-reader"
    namespace = var.namespace
  }

  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "Role"
    name      = kubernetes_role.tenant_reader.metadata[0].name
  }

  subject {
    kind      = "ServiceAccount"
    name      = kubernetes_service_account.office.metadata[0].name
    namespace = var.namespace
  }
}

resource "kubernetes_manifest" "certificate" {
  manifest = {
    apiVersion = "cert-manager.io/v1"
    kind       = "Certificate"
    metadata = {
      name      = "office"
      namespace = var.namespace
    }
    spec = {
      secretName = local.tls
      issuerRef = {
        name = var.cluster_issuer
        kind = "ClusterIssuer"
      }
      dnsNames = ["*.${var.base_domain}"]

      # ECDSA P-384, the curve the NSA's December 2026 post-quantum advisory
      # still accepts for ECDSA. A new key on every renewal.
      privateKey = {
        algorithm      = "ECDSA"
        size           = 384
        rotationPolicy = "Always"
      }
    }
  }
}

resource "kubernetes_service" "office" {
  metadata {
    name      = "office"
    namespace = var.namespace
  }

  spec {
    selector = { app = "office-docservice" }

    port {
      name        = "http"
      port        = 80
      target_port = "http"
    }
  }
}

# Traefik forwards a websocket upgrade as `wss`, which the proxy's nginx does
# not recognize and turns into `http`: docservice then hands the browser
# http:// links to the documents it serves.
resource "kubernetes_manifest" "forwarded_https" {
  manifest = {
    apiVersion = "traefik.io/v1alpha1"
    kind       = "Middleware"
    metadata = {
      name      = "office-forwarded-https"
      namespace = var.namespace
    }
    spec = {
      headers = {
        customRequestHeaders = { "X-Forwarded-Proto" = "https" }
      }
    }
  }
}

resource "kubernetes_ingress_v1" "office" {
  metadata {
    name      = "office"
    namespace = var.namespace

    annotations = {
      "kubernetes.io/ingress.class"                      = "traefik"
      "traefik.ingress.kubernetes.io/router.middlewares" = "${var.namespace}-office-forwarded-https@kubernetescrd"
    }
  }

  spec {
    tls {
      hosts       = ["*.${var.base_domain}"]
      secret_name = local.tls
    }

    rule {
      host = "*.${var.base_domain}"

      http {
        path {
          path      = "/"
          path_type = "Prefix"

          backend {
            service {
              name = kubernetes_service.office.metadata[0].name
              port {
                number = 80
              }
            }
          }
        }
      }
    }
  }
}

# Traefik in to the proxy, and the namespace to itself. Out only to DNS, the
# Kubernetes API (the sidecars' watch), Garage's S3 port, and the internet minus
# every internal range: the Document Server reaches each tenant's Nextcloud at
# its public address, like any other client.
resource "kubernetes_network_policy" "office" {
  metadata {
    name      = "office"
    namespace = var.namespace
  }

  spec {
    pod_selector {}
    policy_types = ["Ingress", "Egress"]

    ingress {
      from {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = var.ingress_namespace
          }
        }
        pod_selector {
          match_labels = {
            "app.kubernetes.io/name" = var.ingress_pod_label
          }
        }
      }
      ports {
        port     = "8888"
        protocol = "TCP"
      }
    }

    ingress {
      from {
        pod_selector {}
      }
    }

    egress {
      to {
        pod_selector {}
      }
    }

    egress {
      to {
        ip_block {
          cidr = "${var.dns_cluster_ip}/32"
        }
      }
      to {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = "kube-system"
          }
        }
        pod_selector {
          match_labels = {
            "k8s-app" = "kube-dns"
          }
        }
      }
      ports {
        port     = "53"
        protocol = "UDP"
      }
      ports {
        port     = "53"
        protocol = "TCP"
      }
    }

    egress {
      to {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = var.garage_namespace
          }
        }
        pod_selector {
          match_labels = {
            app = "garage"
          }
        }
      }
      ports {
        port     = "3900"
        protocol = "TCP"
      }
    }

    egress {
      to {
        ip_block {
          cidr   = "0.0.0.0/0"
          except = var.egress_except_cidrs
        }
      }
    }
  }
}

# Only the pods with a tenants sidecar reach the Kubernetes API.
resource "kubernetes_network_policy" "kube_api" {
  metadata {
    name      = "office-kube-api"
    namespace = var.namespace
  }

  spec {
    pod_selector {
      match_expressions {
        key      = "app"
        operator = "In"
        values   = ["office-docservice", "office-converter"]
      }
    }
    policy_types = ["Egress"]

    egress {
      to {
        ip_block {
          cidr = "${var.kube_api_service_ip}/32"
        }
      }
      ports {
        port     = "443"
        protocol = "TCP"
      }
    }

    egress {
      dynamic "to" {
        for_each = var.kube_api_cidrs
        content {
          ip_block {
            cidr = to.value
          }
        }
      }
      ports {
        port     = "6443"
        protocol = "TCP"
      }
    }
  }
}
