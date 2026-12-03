# Spec Delta

## REMOVED Requirements

### Requirement: oauth2-proxy injects X-Auth-Request-Email header
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: oauth2-proxy preserves existing headers
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: Caelus receives X-Auth-Request-Email header
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: Email claim maps correctly from Keycloak
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: Unauthenticated requests are redirected
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: Authenticated requests pass through
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: Session cookie is handled correctly
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: Caelus Ingress routes through oauth2-proxy
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: forward-auth forwards the Authorization request header
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: The raw bearer token does not leak past the edge
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: The edge forwards the Keycloak subject
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.

### Requirement: The subject header is edge-determined
**Reason**: oauth2-proxy is removed; the platform host authenticates through app authentication.
**Migration**: See platform-authentication *The API receives the app-authentication identity headers*, *Client-supplied identity headers never reach the API*, *Bearer tokens and platform cookies never reach the API* and *Unauthenticated requests to protected API paths*.
