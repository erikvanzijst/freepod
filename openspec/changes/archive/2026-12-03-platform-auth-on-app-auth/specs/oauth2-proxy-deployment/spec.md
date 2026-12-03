# Spec Delta

## REMOVED Requirements

### Requirement: oauth2-proxy runs on Kubernetes
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: app-auth (already deployed in the login namespace) serves the platform host; see platform-authentication *Browsers sign in to the platform through app authentication*.

### Requirement: oauth2-proxy authenticates against Keycloak
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: The broker authenticates against the realm through `freepod-apps-<env>`; see app-auth-broker and keycloak-terraform-config *App-authentication clients per environment*.

### Requirement: oauth2-proxy forwards X-Auth-Request-Email header
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*.

### Requirement: oauth2-proxy routes to Caelus backend
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: None; the verifier is forward-auth only and never proxies.

### Requirement: oauth2-proxy is accessible via Ingress
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: The browser-facing endpoints are `/.freepod/auth/{login,callback,logout}` on the apex; see platform-authentication *The platform host serves the reserved sign-in paths*.

### Requirement: oauth2-proxy has health checks
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: app-auth's existing probes apply.

### Requirement: oauth2-proxy session is configured
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: The platform session is app-auth's host-only `__Host-freepod_session`; see platform-authentication *Browsers sign in to the platform through app authentication*.

### Requirement: oauth2-proxy resources are managed by Terraform
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: app-auth stays in `tf/app/app-auth`; the platform-auth middleware and routes live in `tf/app/caelus`. `tf/app/login` is deleted.

### Requirement: The development environment is gated by group membership
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *Development sign-in requires the development group* and *Platform access is re-checked at every sign-in, at least every 12 hours*; a bearer token outside the group receives `403` under *Bearer failures follow RFC 6750*.

### Requirement: Public routes remain reachable on the gated environment
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *Public API paths are declared at the edge*. Identity on public paths is now delivered when present and stripped otherwise.

### Requirement: oauth2-proxy verifies bearer tokens
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *Bearer tokens authenticate on the platform host*.

### Requirement: oauth2-proxy accepts only its environment's token audience
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *Bearer tokens must name this environment's audience*.

### Requirement: A failed bearer token is distinguishable from no credential
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *Bearer failures follow RFC 6750*. An invalid token now receives `401` with `error="invalid_token"`, which the CLI reads under cli-authentication.

### Requirement: Cookie sessions are unaffected by bearer configuration
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *A bearer token takes precedence over the session cookie*.

### Requirement: The dashboard session follows the SSO session
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *Ending a user's Keycloak sessions revokes platform access*; platform sessions last 12 hours from sign-in unless the Keycloak session ends sooner.
