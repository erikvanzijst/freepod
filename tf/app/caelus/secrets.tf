resource "kubernetes_secret" "db" {
  metadata {
    name      = "caelus-db"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    username = var.db_user
    password = var.db_password
    database = var.db_name
  }
}

# Garage S3 credentials for this environment, consumed by the API through
# `env_from` exactly like caelus-db above.
#
# Only this environment's bucket and key are here. The key carries read+write on
# that one bucket and nothing else, so a leaked or misconfigured dev credential
# cannot reach prod objects — verified at the Garage end, not merely by
# convention.
#
# The endpoint and region are not secret, but they ride along in the same Secret
# so the API gets its whole S3 configuration from one `env_from` and there is no
# way to update the credentials while leaving a stale endpoint behind.
resource "kubernetes_secret" "s3" {
  metadata {
    name      = "caelus-s3"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_S3_ENDPOINT_URL      = var.s3_endpoint_url
    CAELUS_S3_REGION            = var.s3_region
    CAELUS_S3_BUCKET            = var.s3_bucket
    CAELUS_S3_ACCESS_KEY_ID     = var.s3_access_key_id
    CAELUS_S3_SECRET_ACCESS_KEY = var.s3_secret_access_key
    CAELUS_GARAGE_ADMIN_URL     = var.garage_admin_url
    CAELUS_GARAGE_ADMIN_TOKEN   = var.garage_admin_token
  }
}

# The keyring that encrypts every deployment var, mounted into the API (which
# writes vars) and the worker (which decrypts a release's snapshot into the
# tenant's namespace before Helm runs). Deliberately NOT the build worker: no
# var reaches a build, so a key there would be exposure with no use.
#
# A Secret rather than the ConfigMap next door, because this is the one value
# that can decrypt everything a tenant marked sensitive.
#
# Comma-separated, which is what the API parses: a Fernet key is urlsafe
# base64 and never contains a comma. An empty list yields an empty variable,
# which is legal exactly while no product template declares vars -- the API
# refuses to start otherwise.
resource "kubernetes_secret" "var_keys" {
  metadata {
    name      = "caelus-var-keys"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_VAR_ENCRYPTION_KEYS = join(",", var.var_encryption_keys)
  }
}

# Two Secrets rather than one so neither worker holds a key it has no use for
# (authenticated-tenant-registry D14): the build worker never derives a pull
# credential, and the reconcile worker never signs a token.
resource "kubernetes_secret" "registry_signing" {
  metadata {
    name      = "caelus-registry-signing"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_REGISTRY_SIGNING_PRIVATE_KEY = var.registry_signing_private_key
  }
}

resource "kubernetes_secret" "app_auth_oidc_client_keys" {
  metadata {
    name      = "caelus-app-auth-oidc"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_APP_AUTH_OIDC_CLIENT_KEYS = var.app_auth_oidc_client_keys
  }
}

resource "kubernetes_secret" "app_auth_oidc_signing_keys" {
  metadata {
    name      = "caelus-app-auth-oidc-signing"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_APP_AUTH_OIDC_SIGNING_KEYS = var.app_auth_oidc_signing_keys
  }
}

# Every deployment credential is derived from this keyring
# (deployment-credentials D2, D6): the reconcile worker derives what it
# publishes and the API recomputes what it is shown. Rotating: add d2 in FRONT,
# apply, let every opted-in deployment reconcile so it republishes its
# credential, then drop d1.
resource "random_bytes" "deployment_credential_key_d1" {
  length = 32
}

resource "kubernetes_secret" "deployment_credential_keys" {
  metadata {
    name      = "caelus-deployment-credential-keys"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_DEPLOYMENT_CREDENTIAL_KEYS = "d1:${random_bytes.deployment_credential_key_d1.base64}"
  }
}

# The API alone signs access tokens; the worker never does.
resource "kubernetes_secret" "platform_token_signing_keys" {
  metadata {
    name      = "caelus-platform-token-signing"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_PLATFORM_TOKEN_SIGNING_KEYS = var.platform_token_signing_keys
  }
}

resource "kubernetes_secret" "registry_pull_hmac" {
  metadata {
    name      = "caelus-registry-pull-hmac"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_REGISTRY_PULL_HMAC_KEY = var.registry_pull_hmac_key
  }
}

resource "kubernetes_secret" "github_app" {
  metadata {
    name      = "caelus-github-app"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_GITHUB_CLIENT_SECRET = var.github_app_secrets.client_secret
    CAELUS_GITHUB_PRIVATE_KEY   = var.github_app_secrets.private_key
  }
}

resource "kubernetes_secret" "office_tenant_key" {
  metadata {
    name      = "caelus-office"
    namespace = var.namespace
  }

  type = "Opaque"

  data = {
    CAELUS_OFFICE_TENANT_KEY = var.office_tenant_key
  }
}
