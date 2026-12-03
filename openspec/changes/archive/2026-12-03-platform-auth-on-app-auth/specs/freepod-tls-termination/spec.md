# Spec Delta

## MODIFIED Requirements

### Requirement: Websecure is the default entrypoint for unannotated routers
Freepod Traefik SHALL mark `websecure` as the default entrypoint and `web` as non-default
(`ports.websecure.asDefault: true`, `ports.web.asDefault: false`), so any Ingress or router without
an explicit `traefik.ingress.kubernetes.io/router.entrypoints` annotation binds `websecure` (`:443`)
only. Application Ingresses SHALL therefore be HTTPS-only without any per-app entrypoint annotation,
and their plain-HTTP `:80` traffic falls through to the cluster-wide redirect. Routers that must
serve `:80` (the catch-all redirect IngressRoute, the webhook receiver) SHALL continue to declare
their entrypoints explicitly and are unaffected by the default.

#### Scenario: An app Ingress without an entrypoint annotation is HTTPS-only
- **WHEN** an Ingress with no `router.entrypoints` annotation is reconciled on freepod Traefik
- **THEN** it binds the `websecure` entrypoint only
- **AND** its `:80` traffic is handled by the cluster-wide HTTP→HTTPS redirect

#### Scenario: Explicitly-annotated routers still bind web
- **WHEN** a router declares `web` explicitly (e.g. the redirect IngressRoute)
- **THEN** it continues to bind `:80` regardless of the `websecure` default
