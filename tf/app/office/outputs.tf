output "tenant_secret_label" {
  value = var.tenant_secret_label
}

output "tenant_key" {
  value     = random_password.tenant_key.result
  sensitive = true
}
