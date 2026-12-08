output "oidc_issuer" {
  description = "The OpenID Provider's issuer, which SSO-enabled charts are configured with."
  value       = "https://login.${var.domain}"
}

output "oidc_client_keys" {
  description = "The keyring OIDC client secrets are derived from; the reconciler derives with it too."
  value       = local.oidc_client_keys
  sensitive   = true
}

output "oidc_signing_keys" {
  description = "The provider's signing keys, current first; the API signs back-channel logout tokens with the first."
  value       = local.oidc_signing_keys
  sensitive   = true
}

output "platform_token_signing_keys" {
  description = "The keys the API signs its access tokens with, current first; app-auth trusts their public halves."
  value       = local.platform_token_signing_keys
  sensitive   = true
}
