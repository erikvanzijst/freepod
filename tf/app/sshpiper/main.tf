resource "kubernetes_secret" "server_key" {
  metadata {
    name      = "sshpiper-server-key"
    namespace = var.namespace
  }

  data = {
    server_key       = var.sshpiper_host_private_key
    server_key_ecdsa = var.sshpiper_host_ecdsa_private_key
  }
}

# The credential the edge presents to every SFTP sidecar in this environment.
# It is mounted into the resolver alone -- sshpiperd never reads it, it is
# handed the key inline on each connection -- and no tenant namespace holds it.
# Tenants hold only the public half their sidecar trusts, which grants nothing.
resource "kubernetes_secret" "upstream_key" {
  metadata {
    name      = "sshpiper-upstream-key"
    namespace = var.namespace
  }

  data = {
    ssh_upstream_key = var.upstream_private_key
  }
}

# The resolver's database credential: the read-only caelus_ssh_resolver role,
# which can SELECT two tables and do nothing else.
resource "kubernetes_secret" "resolver_db" {
  metadata {
    name      = "ssh-resolver-db"
    namespace = var.namespace
  }

  data = {
    CAELUS_SSH_RESOLVER_DATABASE_URL = var.resolver_database_url
  }
}

resource "kubernetes_service_account" "sshpiper" {
  metadata {
    name      = "sshpiper"
    namespace = var.namespace
  }
}

# sshpiperd daemon configuration (all non-secret; the host keys are a mounted
# Secret, not here). See https://github.com/tg123/sshpiper for the flags.
#
# The algorithm lists apply to the client->edge hop only. Key exchange offers
# the hybrid post-quantum mlkem768x25519-sha256 (OpenSSH 9.9+) first; clients
# without it fall back to ECDH on P-384/P-521 (OpenSSH 5.7+, PuTTY 0.68+) or
# 4096-bit DH, never Curve25519 or P-256 alone, which the NSA's December 2026
# post-quantum advisory lists for replacement, nor SHA-1. Ciphers are 256-bit
# only and MACs SHA-2 only. Every name must be one golang.org/x/crypto/ssh in
# the sshpiperd image implements, or the handshake fails for every client.
resource "kubernetes_config_map" "sshpiper" {
  metadata {
    name      = "sshpiper-config"
    namespace = var.namespace
  }

  data = {
    SSHPIPERD_GRPC_ENDPOINT         = "127.0.0.1:${var.resolver_port}"
    SSHPIPERD_GRPC_INSECURE         = "true"
    SSHPIPERD_SERVER_KEY            = "/serverkey/ssh_host_*_key"
    SSHPIPERD_LOG_LEVEL             = "info"
    SSHPIPERD_DROP_HOSTKEYS_MESSAGE = "true"

    SSHPIPERD_ALLOWED_DOWNSTREAM_KEYEXCHANGE_ALGOS = join(",", [
      "mlkem768x25519-sha256",
      "ecdh-sha2-nistp384",
      "ecdh-sha2-nistp521",
      "diffie-hellman-group16-sha512",
    ])
    SSHPIPERD_ALLOWED_DOWNSTREAM_CIPHERS_ALGOS = join(",", [
      "aes256-gcm@openssh.com",
      "chacha20-poly1305@openssh.com",
      "aes256-ctr",
    ])
    SSHPIPERD_ALLOWED_DOWNSTREAM_MACS_ALGOS = join(",", [
      "hmac-sha2-512-etm@openssh.com",
      "hmac-sha2-256-etm@openssh.com",
      "hmac-sha2-512",
      "hmac-sha2-256",
    ])
  }
}

resource "kubernetes_deployment" "sshpiper" {
  metadata {
    name      = "sshpiper"
    namespace = var.namespace
    labels = {
      app = "sshpiper"
    }
  }

  spec {
    replicas = 1

    selector {
      match_labels = {
        app = "sshpiper"
      }
    }

    template {
      metadata {
        labels = {
          app = "sshpiper"
        }
        # Roll the pod when the config changes; env_from does not restart pods
        # on its own, so without this a config edit would silently run stale.
        annotations = {
          "checksum/config" = sha256(jsonencode(kubernetes_config_map.sshpiper.data))
          "checksum/secrets" = sha256(jsonencode([
            kubernetes_secret.upstream_key.data,
            kubernetes_secret.resolver_db.data,
          ]))
        }
      }

      spec {
        automount_service_account_token = false

        # Any of the three system nodes; if one fails, Kubernetes moves the pod to another.
        node_selector = {
          "caelus.dev/node-pool" = "system"
        }

        toleration {
          key      = "caelus.dev/staging"
          operator = "Exists"
          effect   = "NoSchedule"
        }

        service_account_name = kubernetes_service_account.sshpiper.metadata[0].name

        container {
          name    = "ssh-resolver"
          image   = var.resolver_image
          command = ["/ssh-auth"]

          env {
            name  = "CAELUS_SSH_RESOLVER_LISTEN"
            value = "127.0.0.1:${var.resolver_port}"
          }

          env {
            name  = "CAELUS_SSH_RESOLVER_UPSTREAM_KEY_PATH"
            value = "/upstreamkey/ssh_upstream_key"
          }

          env_from {
            secret_ref {
              name = kubernetes_secret.resolver_db.metadata[0].name
            }
          }

          volume_mount {
            name       = "upstream-key"
            mount_path = "/upstreamkey/"
            read_only  = true
          }

          # Answered from a real query, not from the process being alive: a
          # resolver that is running and cannot reach the platform database
          # admits nobody, and that is the outage the SshResolverNotReady alert
          # exists to catch (tf/deps/prometheus). Refusals are the resolver
          # working, and leave it SERVING.
          #
          # `exec`, not `grpc`. A grpc probe is dialed by the kubelet at the
          # *pod IP*, and this server binds loopback only -- so that probe can
          # never connect, which is exactly how it failed the first time. The
          # bind is not tidiness: PublicKeyAuth hands back the environment's
          # upstream private key to any caller naming a deployment and a public
          # key registered on its owner, both public information, so reachable
          # on the pod IP and unauthenticated it would give the fleet-wide
          # upstream credential to anything in the cluster. An exec probe runs
          # inside the container, where 127.0.0.1 is the right address.
          readiness_probe {
            exec {
              command = ["/ssh-auth", "-healthcheck"]
            }
            period_seconds    = 10
            timeout_seconds   = 3
            failure_threshold = 3
          }

          # Deliberately no liveness probe. A database outage must not restart
          # the process: restarting fixes nothing, and it would turn a
          # recoverable dependency failure into a CrashLoopBackOff that also
          # takes sshpiperd down with the pod.
          resources {
            requests = {
              cpu    = "10m"
              memory = "32Mi"
            }
            limits = {
              memory = "128Mi"
            }
          }
        }

        container {
          name  = "sshpiper"
          image = var.sshpiper_image

          # The wait is not belt-and-braces: sshpiperd calls ListCallbacks at
          # startup and exits fatally if the resolver is not answering yet, and
          # the kubelet starts containers in order without waiting for any of
          # them. Without this the edge loses that race on a cold start and
          # CrashLoopBackOffs its way to health, which is a poor way to learn
          # about it. A native sidecar (an init container with restartPolicy:
          # Always) would express this better, but the Kubernetes provider
          # pinned here has no `restart_policy` on `init_container`.
          command = ["/bin/sh", "-c"]
          args = [
            "until nc -z 127.0.0.1 ${var.resolver_port}; do sleep 0.2; done; exec /sshpiperd/sshpiperd grpc",
          ]

          port {
            container_port = 2222
          }

          env_from {
            config_map_ref {
              name = kubernetes_config_map.sshpiper.metadata[0].name
            }
          }

          volume_mount {
            name       = "server-key"
            mount_path = "/serverkey/"
            read_only  = true
          }

          resources {
            requests = {
              cpu    = "10m"
              memory = "32Mi"
            }
            limits = {
              memory = "128Mi"
            }
          }
        }

        volume {
          name = "server-key"

          secret {
            secret_name = kubernetes_secret.server_key.metadata[0].name

            items {
              key  = "server_key"
              path = "ssh_host_ed25519_key"
            }

            items {
              key  = "server_key_ecdsa"
              path = "ssh_host_ecdsa_key"
            }
          }
        }

        volume {
          name = "upstream-key"

          secret {
            secret_name = kubernetes_secret.upstream_key.metadata[0].name

            items {
              key  = "ssh_upstream_key"
              path = "ssh_upstream_key"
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

# klipper ServiceLB binds var.ssh_port directly on the node (validated in the
# spike; no NodePort-range change needed).
resource "kubernetes_service" "sshpiper" {
  metadata {
    name      = "sshpiper"
    namespace = var.namespace
  }

  spec {
    type         = "LoadBalancer"
    external_ips = var.external_ips

    selector = {
      app = "sshpiper"
    }

    port {
      name        = "ssh"
      protocol    = "TCP"
      port        = var.ssh_port
      target_port = 2222
    }
  }
}
