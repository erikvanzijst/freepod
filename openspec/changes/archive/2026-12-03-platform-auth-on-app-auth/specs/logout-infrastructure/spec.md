# Spec Delta

## REMOVED Requirements

### Requirement: oauth2-proxy backend logout URL configuration
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See logout-ui *Production logout navigates to the verifier's sign-out* and app-auth-verifier *Logout ends the Freepod sign-in*; the broker ends the Keycloak session through RP-initiated logout.

### Requirement: Traefik IngressRoute for /oauth2/sign_out on app domain
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See logout-ui *Production logout navigates to the verifier's sign-out* and app-auth-verifier *Logout ends the Freepod sign-in*; the broker ends the Keycloak session through RP-initiated logout.

### Requirement: Post-logout redirect triggers re-authentication
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See logout-ui *Production logout navigates to the verifier's sign-out* and app-auth-verifier *Logout ends the Freepod sign-in*; the broker ends the Keycloak session through RP-initiated logout.
