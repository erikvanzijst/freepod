# DNS-01 for freepod.eu and freepod.app, whose zones are at deSEC. cert-manager
# has no deSEC solver of its own, so pr0ton11/cert-manager-desec-webhook answers
# the challenges as an aggregated API that the controller calls.
#
# A certificate for a new name takes about six minutes: deSEC's name servers can
# disagree for the first one, and cert-manager waits until its own check passes.

locals {
  desec_webhook_group = "acme.freepod.eu"
}

# The token's deSEC policies allow writing TXT RRsets in freepod.eu and
# freepod.app and nothing else: no other record type, and no other zone.
resource "kubernetes_secret" "desec_api_token" {
  metadata {
    name      = "desec-token"
    namespace = "cert-manager"
  }

  data = {
    token = var.desec_api_token
  }

  type = "Opaque"

  depends_on = [helm_release.cert_manager]
}

resource "helm_release" "desec_webhook" {
  name      = "desec-webhook"
  namespace = "cert-manager"

  repository = "oci://ghcr.io/pr0ton11/helm"
  chart      = "cert-manager-desec-webhook"
  version    = var.desec_webhook_chart_version

  values = [yamlencode({
    groupName = local.desec_webhook_group
    # The only Secret the webhook may read.
    secretName = [kubernetes_secret.desec_api_token.metadata[0].name]
    image = {
      tag = var.desec_webhook_image
    }
    nodeSelector = local.node_selector
    tolerations  = local.tolerations
    resources = {
      requests = { cpu = "10m", memory = "64Mi" }
      limits   = { memory = "128Mi" }
    }
  })]

  depends_on = [helm_release.cert_manager]
}
