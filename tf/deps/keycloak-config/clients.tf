# One API audience per environment.
#
# Both are declared as plain resources rather than one resource parameterized by
# terraform.workspace: tf/deps is the singleton root module and has no
# workspaces.
#
# Every client keeps full_scope_allowed = false, and freepod-prod / freepod-dev
# define no client roles. The platform edge accepts a bearer token on its `aud`
# alone, and Keycloak also adds a client to `aud` when a token carries that
# client's roles; these two settings leave the CLI clients' audience scopes as
# the only way an API audience gets into a token (keycloak-user-realm).

resource "keycloak_openid_client" "freepod_prod" {
  realm_id    = keycloak_realm.freepod.id
  client_id   = "freepod-prod"
  name        = "Freepod API (production)"
  description = "Audience only: freepod-cli-prod access tokens name it in `aud`, and the platform edge at ${var.prod_domain} accepts a bearer token on that audience. It signs nobody in."
  enabled     = true

  full_scope_allowed = false

  access_type                  = "CONFIDENTIAL"
  standard_flow_enabled        = false
  implicit_flow_enabled        = false
  direct_access_grants_enabled = false
  service_accounts_enabled     = false

  valid_redirect_uris             = []
  valid_post_logout_redirect_uris = []
  web_origins                     = []

  # Nothing uses the secret.
  client_secret_regenerate_when_changed = { reason = "audience-only" }
}

resource "keycloak_openid_client" "freepod_dev" {
  realm_id    = keycloak_realm.freepod.id
  client_id   = "freepod-dev"
  name        = "Freepod API (development)"
  description = "Audience only: freepod-cli-dev access tokens name it in `aud`, and the platform edge at ${var.dev_domain} accepts a bearer token on that audience from freepod-dev members. It signs nobody in."
  enabled     = true

  full_scope_allowed = false

  access_type                  = "CONFIDENTIAL"
  standard_flow_enabled        = false
  implicit_flow_enabled        = false
  direct_access_grants_enabled = false
  service_accounts_enabled     = false

  valid_redirect_uris             = []
  valid_post_logout_redirect_uris = []
  web_origins                     = []

  client_secret_regenerate_when_changed = { reason = "audience-only" }
}

# Public clients for non-browser API clients (CLIs, scripts, integrations).
#
# PUBLIC, not confidential: software distributed to end users cannot keep a
# client secret, so pretending otherwise would only move the secret somewhere
# it leaks from. PKCE is what proves the client identity instead, which is why
# it is mandatory below rather than optional.
#
# One per environment, like the freepod-prod/freepod-dev audiences. A single realm-wide
# CLI client cannot work: its audience scope would have to name both
# environments, and a dev token would then be accepted by prod. See openspec
# design.md D2.
resource "keycloak_openid_client" "freepod_cli_prod" {
  realm_id    = keycloak_realm.freepod.id
  client_id   = "freepod-cli-prod"
  name        = "Freepod CLI (production)"
  description = "Public client for external API clients targeting ${var.prod_domain}. Authorization code + PKCE over a loopback redirect, or the device authorization grant when headless."
  enabled     = true

  full_scope_allowed = false

  access_type           = "PUBLIC"
  standard_flow_enabled = true
  implicit_flow_enabled = false

  # No password grant, no service accounts. A CLI authenticates a human through
  # the browser or the device flow; it never handles their credentials, and it
  # is not a machine identity.
  direct_access_grants_enabled = false
  service_accounts_enabled     = false

  # Mandatory for a public client — without PKCE an intercepted authorization
  # code on the loopback interface is redeemable by anything on the machine.
  pkce_code_challenge_method = "S256"

  # The headless flow. Already supported by the realm; this switches it on for
  # this client. Chosen over the urn:ietf:wg:oauth:2.0:oob paste-the-code
  # pattern, which Keycloak removed before 24.0 and which puts a live
  # authorization code through the terminal and clipboard.
  oauth2_device_authorization_grant_enabled = true

  # PORT-LESS ON PURPOSE. A native client must bind an ephemeral port
  # (RFC 8252 section 7.3), which cannot be known at registration time.
  # Keycloak's RedirectUtils retries a failed match after rewriting the
  # request to port 80 when the host is localhost / 127.0.0.1 / [::1], so the
  # port-less form here matches http://127.0.0.1:54321/callback. Adding a port
  # would break every client that does not happen to use it.
  #
  # Both spellings are registered because the relaxation is per-host-string, not
  # a normalization: a client using `localhost` does not match a `127.0.0.1`
  # registration. The PATH still matches exactly, so /callback is fixed and
  # changing it later breaks every installed client.
  valid_redirect_uris = [
    "http://127.0.0.1/callback",
    "http://localhost/callback",
  ]

  # No web_origins: a CLI issues no browser XHR against the API, so it needs no
  # CORS grant. No post-logout redirect: logout is local token disposal plus
  # revocation through the Keycloak account console.
}

resource "keycloak_openid_client" "freepod_cli_dev" {
  realm_id    = keycloak_realm.freepod.id
  client_id   = "freepod-cli-dev"
  name        = "Freepod CLI (development)"
  description = "Public client for external API clients targeting ${var.dev_domain}. Access additionally requires membership of the freepod-dev group, enforced at the platform edge."
  enabled     = true

  full_scope_allowed = false

  access_type           = "PUBLIC"
  standard_flow_enabled = true
  implicit_flow_enabled = false

  direct_access_grants_enabled = false
  service_accounts_enabled     = false

  pkce_code_challenge_method = "S256"

  oauth2_device_authorization_grant_enabled = true

  # Identical to the prod client's — see the note there. This is exactly why the
  # audience scope, not the redirect URI, is what separates the environments.
  valid_redirect_uris = [
    "http://127.0.0.1/callback",
    "http://localhost/callback",
  ]
}

resource "keycloak_openid_client" "grafana" {
  realm_id    = keycloak_realm.freepod.id
  client_id   = "grafana"
  name        = "Grafana"
  description = "Grafana OIDC client. Access requires membership of the freepod-observability group."
  enabled     = true

  full_scope_allowed = false

  access_type           = "CONFIDENTIAL"
  standard_flow_enabled = true
  implicit_flow_enabled = false

  direct_access_grants_enabled = false
  service_accounts_enabled     = false

  # Deliberately no pkce_code_challenge_method. Grafana's generic_oauth only
  # sends a code challenge when `use_pkce = true`, which prometheus/grafana.tf
  # does not set. Requiring S256 here would fail every Grafana login. Turn both
  # on together or neither.

  root_url  = "https://${var.grafana_domain}"
  base_url  = "https://${var.grafana_domain}"
  admin_url = "https://${var.grafana_domain}"

  valid_redirect_uris = ["https://${var.grafana_domain}/login/generic_oauth"]
  web_origins         = ["https://${var.grafana_domain}"]

  frontchannel_logout_enabled = true

  login_theme = "freepod"
}

# The app-authentication broker (daemons/app-auth/), one per environment. It
# signs users in to tenant `custom` apps that opt in to "Sign in with Freepod",
# and it is the only party that talks to Keycloak on their behalf: however many
# apps opt in, these stay the only two clients, with one fixed redirect URI each.
# Every app host gets its session through the broker's own code handoff instead
# (openspec app-authentication D2), which is why no wildcard appears here.
#
# consent_required stays off: the broker asks for consent per app itself, and
# Keycloak can only ask per client -- which would be once, for all apps.
resource "keycloak_openid_client" "freepod_apps_prod" {
  realm_id    = keycloak_realm.freepod.id
  client_id   = "freepod-apps-prod"
  name        = "Sign in with Freepod"
  description = "app-auth broker at login.${var.prod_domain}; signs users in to tenant apps that opt in."
  enabled     = true

  full_scope_allowed = false

  access_type           = "CONFIDENTIAL"
  standard_flow_enabled = true
  implicit_flow_enabled = false

  direct_access_grants_enabled = false
  service_accounts_enabled     = false
  consent_required             = false

  pkce_code_challenge_method = "S256"

  valid_redirect_uris = ["https://login.${var.prod_domain}/callback"]
  # Keycloak returns here after ending its session; the broker forwards to the app.
  valid_post_logout_redirect_uris = ["https://login.${var.prod_domain}/signed-out"]

  # Keycloak reports each ended SSO session to the broker, inside the cluster,
  # which signs that browser out of its apps (openspec app-sign-out). Keycloak
  # skips the back channel for a client with front-channel logout enabled.
  frontchannel_logout_enabled                = false
  backchannel_logout_url                     = "http://app-auth.login.svc.cluster.local:8081/backchannel-logout"
  backchannel_logout_session_required        = true
  backchannel_logout_revoke_offline_sessions = false

  login_theme = "freepod"
}

resource "keycloak_openid_client" "freepod_apps_dev" {
  realm_id    = keycloak_realm.freepod.id
  client_id   = "freepod-apps-dev"
  name        = "Sign in with Freepod (development)"
  description = "app-auth broker at login.${var.dev_domain}; signs users in to tenant apps that opt in."
  enabled     = true

  full_scope_allowed = false

  access_type           = "CONFIDENTIAL"
  standard_flow_enabled = true
  implicit_flow_enabled = false

  direct_access_grants_enabled = false
  service_accounts_enabled     = false
  consent_required             = false

  pkce_code_challenge_method = "S256"

  valid_redirect_uris = ["https://login.${var.dev_domain}/callback"]
  # Keycloak returns here after ending its session; the broker forwards to the app.
  valid_post_logout_redirect_uris = ["https://login.${var.dev_domain}/signed-out"]

  # Keycloak reports each ended SSO session to the broker, inside the cluster,
  # which signs that browser out of its apps (openspec app-sign-out). Keycloak
  # skips the back channel for a client with front-channel logout enabled.
  frontchannel_logout_enabled                = false
  backchannel_logout_url                     = "http://app-auth.login-dev.svc.cluster.local:8081/backchannel-logout"
  backchannel_logout_session_required        = true
  backchannel_logout_revoke_offline_sessions = false

  login_theme = "freepod"
}
