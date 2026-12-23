variable "namespace" {
  description = "Namespace to deploy into"
  type        = string
}

variable "base_domain" {
  description = "Parent of every tenant's editor host: <deployment id>.<base_domain>"
  type        = string
}

variable "cluster_issuer" {
  description = "cert-manager ClusterIssuer for the editor hosts' wildcard certificate, which needs DNS-01"
  type        = string
  default     = "letsencrypt-dns"
}

variable "storage_class" {
  description = "StorageClass of the Document Server's database volume"
  type        = string
}

variable "docs_image" {
  description = "Euro-Office's split Document Server image: proxy, docservice and converter, pinned by digest"
  type        = string
  default     = "ghcr.io/euro-office/cluster-docs:v9.3.8@sha256:e96e67326b9b2f8b3f0c2ecf0bbcf8b864cb0c73b96a4a85c25a590e54eb30e1"
}

variable "utils_image" {
  description = "Euro-Office's utilities image, which carries the database schema of the same version"
  type        = string
  default     = "ghcr.io/euro-office/cluster-utils:v9.3.8@sha256:57038aab00acab73d276aff5882390ab350f515b2c59915ef8dd767ac9f8b3dc"
}

variable "postgres_image" {
  type    = string
  default = "postgres:17.12-alpine@sha256:69bacad2d537e24ac7f3e54cf875c3f0c2e8a985a40db3f63d27ab777748cd67"
}

variable "rabbitmq_image" {
  type    = string
  default = "rabbitmq:4.4.1-alpine@sha256:b88d9adc356e6b754d0e22610752aec36b9f79f472ed3bdc6b99fc7e898dca1b"
}

variable "sidecar_image" {
  description = "Image that writes the tenant Secrets into the Document Server's tenants directory"
  type        = string
  default     = "kiwigrid/k8s-sidecar:2.14.3@sha256:52d311dcedd587421a236c4d6c621f05614c40a51386e955e0699dca97ec0880"
}

variable "tenant_secret_label" {
  description = "Label marking a Secret in this namespace as one tenant's secret"
  type        = string
  default     = "caelus.dev/office-tenant"
}

variable "garage_namespace" {
  description = "Namespace of this environment's Garage, which holds the cache bucket"
  type        = string
}

variable "cache_bucket" {
  description = "Garage bucket the docservice and converter exchange files through"
  type        = string
}

variable "cache_credentials" {
  description = "The cache bucket's own S3 access key"
  type = object({
    access_key_id     = string
    secret_access_key = string
  })
  sensitive = true
}

variable "s3_region" {
  type = string
}

variable "runtime_class" {
  description = "RuntimeClass the docservice and converter pods run under. Empty uses the default runtime."
  type        = string
  default     = "gvisor"
}

variable "node_pool" {
  description = "Node pool every office pod prefers, by the caelus.dev/node-pool label and taint"
  type        = string
  default     = "tenant"
}

variable "converter_process_share" {
  description = "Converter worker processes per CPU the pod sees, which is the node's count"
  type        = number
  default     = 0.25
}

variable "ingress_namespace" {
  description = "Namespace of the Traefik pods, the only ingress source"
  type        = string
  default     = "kube-system"
}

variable "ingress_pod_label" {
  description = "app.kubernetes.io/name of the Traefik pods"
  type        = string
  default     = "traefik"
}

variable "dns_cluster_ip" {
  type    = string
  default = "10.43.0.10"
}

variable "kube_api_service_ip" {
  type    = string
  default = "10.43.0.1"
}

variable "kube_api_cidrs" {
  description = "Where the Kubernetes API answers after the Service's DNAT: the control-plane nodes"
  type        = list(string)
}

variable "egress_except_cidrs" {
  description = "Internal ranges the Document Server may never reach"
  type        = list(string)
  default     = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10"]
}
