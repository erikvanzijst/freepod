resource "kubernetes_ingress_v1" "keycloak" {
  metadata {
    name      = "keycloak"
    namespace = var.namespace
    annotations = {
      "kubernetes.io/ingress.class" = "traefik"
      # "traefik.ingress.kubernetes.io/router.entrypoints" = "websecure"
    }
  }

  spec {
    rule {
      host = "keycloak.${var.domain}"

      http {
        path {
          path      = "/robots.txt"
          path_type = "Exact"

          backend {
            service {
              name = kubernetes_service.robots.metadata[0].name

              port {
                number = 8081
              }
            }
          }
        }

        path {
          path      = "/"
          path_type = "Prefix"

          backend {
            service {
              name = kubernetes_service.keycloak.metadata[0].name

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

resource "kubernetes_service" "robots" {
  metadata {
    name      = "robots"
    namespace = var.namespace
  }

  spec {
    type          = "ExternalName"
    external_name = "app-auth.login.svc.cluster.local"

    port {
      port = 8081
    }
  }
}
