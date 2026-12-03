variable "namespace" {
  description = "Namespace app-auth runs in: this environment's login namespace, beside oauth2-proxy."
  type        = string
}

variable "domain" {
  description = "Environment domain; the broker is served on login.<domain>."
  type        = string
}

variable "tenant_domain" {
  description = "Tenant domain; only `preview-` names directly under it sign in as the app they preview."
  type        = string
}

variable "image" {
  description = "Daemons image app-auth runs from (/app-auth), pinned to an immutable version."
  type        = string
}

variable "database_url" {
  description = "libpq URL connecting as the caelus_app_auth role."
  type        = string
  sensitive   = true
}

variable "oidc_issuer" {
  description = "Keycloak realm issuer URL."
  type        = string
}

variable "oidc_client_id" {
  description = "This environment's freepod-apps-* client ID."
  type        = string
}

variable "oidc_client_secret" {
  description = "This environment's freepod-apps-* client secret."
  type        = string
  sensitive   = true
}

variable "api_audience" {
  description = "Audience a bearer token must name on the platform host: the environment's API audience client (freepod-prod / freepod-dev)."
  type        = string
}

variable "platform_group" {
  description = "Keycloak group a user must be in to sign in to the platform host; empty admits every account."
  type        = string
  default     = ""
}
