# Spec Delta

## MODIFIED Requirements

### Requirement: The apex refuses to be framed by other origins
Every route on the apex SHALL answer with `X-Frame-Options: SAMEORIGIN` and
`Content-Security-Policy: frame-ancestors 'self'`, set by a Traefik Middleware
rather than by the upstream, so the UI, the API and the `/.freepod/auth`
endpoints are covered alike.

#### Scenario: Another origin frames the apex
- **WHEN** a page on any origin other than `https://${var.domain}` embeds `https://${var.domain}/` in an iframe
- **THEN** the browser refuses to render the frame

#### Scenario: Every apex route carries the headers
- **WHEN** a response from the UI, `/api` or `/.freepod/auth` on `${var.domain}` is inspected, including a redirect or refusal the verifier produced
- **THEN** it carries `X-Frame-Options: SAMEORIGIN` and `frame-ancestors 'self'`
