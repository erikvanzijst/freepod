# Any of the three system nodes; if one fails, Kubernetes moves the pods to another.
locals {
  node_selector = { "caelus.dev/node-pool" = "system" }
  tolerations = [{
    key      = "node-role.kubernetes.io/control-plane"
    operator = "Exists"
    effect   = "NoSchedule"
  }]
}

# cert-manager on the freepod cluster. Installs CRDs and runs in its own
# `cert-manager` namespace.
resource "helm_release" "cert_manager" {
  name             = "cert-manager"
  namespace        = "cert-manager"
  create_namespace = true

  repository = "https://charts.jetstack.io"
  chart      = "cert-manager"
  version    = var.chart_version

  values = [yamlencode({
    global          = { nodeSelector = local.node_selector }
    tolerations     = local.tolerations
    cainjector      = { tolerations = local.tolerations }
    webhook         = { tolerations = local.tolerations }
    startupapicheck = { tolerations = local.tolerations }
  })]

  # Helm leaves CRDs marked keep in place on uninstall, so removing the release
  # never deletes every Certificate in the cluster with them.
  set {
    name  = "crds.enabled"
    value = "true"
  }
  set {
    name  = "crds.keep"
    value = "true"
  }

  set {
    name  = "resources.requests.cpu"
    value = "5m"
  }
  set {
    name  = "resources.requests.memory"
    value = "96Mi"
  }
  set {
    name  = "cainjector.resources.requests.cpu"
    value = "5m"
  }
  set {
    name  = "cainjector.resources.requests.memory"
    value = "64Mi"
  }
  set {
    name  = "webhook.resources.requests.cpu"
    value = "5m"
  }
  set {
    name  = "webhook.resources.requests.memory"
    value = "48Mi"
  }
}
