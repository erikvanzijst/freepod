# State lives in a versioned bucket outside the cluster it describes, encrypted
# client-side. Losing the passphrase means losing the state.
terraform {
  backend "s3" {
    bucket       = var.state_bucket.name
    key          = "deps/terraform.tfstate"
    region       = var.state_bucket.region
    endpoints    = { s3 = var.state_bucket.endpoint }
    use_lockfile = true

    shared_credentials_files = ["../state-credentials"]

    # As a hostname, a bucket name with dots falls outside the provider's
    # wildcard certificate.
    use_path_style = true

    skip_credentials_validation = true
    skip_region_validation      = true
    skip_requesting_account_id  = true
    skip_metadata_api_check     = true
    skip_s3_checksum            = true
  }

  encryption {
    key_provider "pbkdf2" "main" {
      passphrase = var.state_passphrase
    }

    method "aes_gcm" "main" {
      keys = key_provider.pbkdf2.main
    }

    state {
      method   = method.aes_gcm.main
      enforced = true
    }

    plan {
      method   = method.aes_gcm.main
      enforced = true
    }
  }
}

variable "state_bucket" {
  description = "S3-compatible bucket the state is stored in. Set in secrets.auto.tfvars."
  type = object({
    name     = string
    region   = string
    endpoint = string
  })
}

variable "state_passphrase" {
  description = "Passphrase the state and plan files are encrypted with. Set in secrets.auto.tfvars."
  type        = string
  sensitive   = true
}
