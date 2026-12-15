variable "namespace" {
  description = "Namespace for the sshpiperd deployment (workspace-scoped)"
  type        = string
}

variable "ssh_port" {
  description = "Cluster-side SSH port bound on the node via klipper ServiceLB (2222 prod, 2223 dev)"
  type        = number
}

variable "external_ips" {
  description = "Further addresses the Service answers on, on whichever node holds them: the floating IPv4 address."
  type        = list(string)
  default     = []
}

variable "sshpiper_image" {
  description = "sshpiperd image; keep the tag in sync with the plugin.proto vendored in daemons/ssh-auth/proto"
  type        = string
  default     = "farmer1992/sshpiperd:v1.6.4"
}

variable "rbac_name" {
  description = "Name for the cluster-scoped RBAC objects (must be unique per environment)"
  type        = string
}

variable "sshpiper_host_private_key" {
  description = "OpenSSH Ed25519 host private key the edge presents to clients that already trust it. One per environment; see tf/app/variables.tf."
  type        = string
  sensitive   = true
}

variable "sshpiper_host_ecdsa_private_key" {
  description = "OpenSSH ECDSA P-384 host private key the edge presents to clients. One per environment; see tf/app/variables.tf."
  type        = string
  sensitive   = true
}

variable "upstream_private_key" {
  description = "OpenSSH private key the edge authenticates to every SFTP sidecar with. One per environment; see tf/app/variables.tf."
  type        = string
  sensitive   = true
}

variable "resolver_image" {
  description = "Daemons image the SSH auth resolver runs from (/ssh-auth), pinned to an immutable version"
  type        = string
}

variable "resolver_database_url" {
  description = "libpq URL for the read-only caelus_ssh_resolver role. NOT SQLAlchemy's postgresql+psycopg:// form, which pgx rejects."
  type        = string
  sensitive   = true
}

variable "resolver_port" {
  description = "Loopback port the resolver serves gRPC on, inside the edge's own pod"
  type        = number
  default     = 50051
}
