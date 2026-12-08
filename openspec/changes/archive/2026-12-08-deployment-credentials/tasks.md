# Tasks

## 1. Settings, the credential service and the grant

- [x] 1.1 Add API settings `deployment_credential_keys` (keyring, `id:base64`), `platform_token_signing_keys` (PEM, current first) and `api_audience`, with the token issuer `https://<domain>/api/oauth` and token endpoint `https://<domain>/api/oauth/token` derived from `domain` (design D2, D5). Verify with settings tests that empty values leave the feature off, and that a malformed keyring or PEM fails settings validation, so the API and worker refuse to start (like `storage_class`) rather than run with the feature silently off.
- [x] 1.2 Add a `deployment_credentials` service: derive `fpd_<hex id>_<n>_<mac>` under the first key, parse a presented credential, and verify it against every key in constant time, with the owner id as text in the MAC input (design D2). Verify with unit tests:
  - the same inputs give the same credential;
  - a different owner, release number or deployment changes it;
  - a key added in front still verifies old credentials;
  - malformed inputs (wrong prefix, bad hex, non-numeric `n`, bad base64) are refused.
- [x] 1.3 Add the ceiling (`deployments:read`, `deployments:write`, `git:read`, `git:write`) and the effective grant: a template's `api.scopes` from system values only, intersected with the ceiling, sorted (design D1, D11). Verify with tests:
  - a grant above the ceiling is cut down;
  - a grant entirely above it is empty;
  - a user value is ignored;
  - a malformed value (not a list, non-string entries) gives no grant.
- [x] 1.4 Refuse storing a template whose `api.scopes` is malformed or names a scope outside the ceiling, with a validation error naming it (spec `deployment-credentials`). One validator, called from both ways a template is stored: the product-template API and the catalog's `TemplateBlock` (which `caelus catalog lint` runs). Verify with tests on both paths for `account:write`, `admin`, a string instead of a list, and a valid grant.
- [x] 1.5 Add the validity check (design D3, D4):
  - the deployment is live: no `deleted_at`, not `deleting` / `deleted`;
  - its owner is not deleted (no `deleted_at`);
  - its desired template's effective grant is non-empty;
  - `a − 1 ≤ n ≤ d`, with `a = 1` when nothing was applied.

  Verify with tests for each row of D3's table, two releases ago, a deleted deployment, one whose deletion failed (`deleted_at` set, status `error`), a deleted owner, and a template whose grant was removed.
- [x] 1.7 Treat a delegate whose deletion was requested as gone wherever `deployment-selection` checks it: `delegation._live` (and so `X-Freepod-Delegate` resolution and the owner endpoints) and the ssh-auth resolver's delegate check also require `deleted_at IS NULL`, not only a status outside `deleting` / `deleted`. A delegate is reachable only through this change's tokens, so the gap opens with it. Verify with API and resolver tests for a delegate whose deletion failed (`deleted_at` set, status `error`).
- [x] 1.6 Build the token request record for a deployment: `environment` from settings, the derived token endpoint, and `client_credentials` with the deployment id and its credential for the desired release (spec `deployment-credentials`). Verify with a test comparing the exact JSON for a production deployment, and that it carries no scopes.

## 2. Reconciler

- [x] 2.1 Publish the record before Helm as Secret `<release>-freepod-credential` (key `credential.json`, labels as the other platform Secrets, component `deployment-credential`) for deployments with a non-empty effective grant only. Warn and publish nothing when the keyring is unset (design D1, D9). Verify with reconciler tests:
  - a granting template publishes;
  - a user value cannot opt in;
  - an unconfigured environment publishes nothing and logs a warning;
  - a new release rewrites the Secret with the new number.
- [x] 2.2 Inject `caelus.api.secretName` and `.environment` only when a Secret was published, through `_build_system_overrides` so user values cannot shadow them (spec `deployment-credential-chart-contract`). Verify with merged-values tests, including that the credential appears nowhere in the merged values.
- [x] 2.3 Remove the Secret after Helm succeeds when the deployment no longer has a grant, and leave it when Helm fails (design D9). Verify with tests for both outcomes, mirroring the OIDC Secret tests.

## 3. Token endpoint

- [x] 3.1 Add `POST /api/oauth/token` (design D4):
  - a form body, with `client_secret_post` or HTTP Basic (not both);
  - `client_credentials` only;
  - the checks in D4's order, the `503` first;
  - `client_id` in lowercase canonical form only;
  - RFC 6749 JSON errors, with `WWW-Authenticate: Basic realm="freepod"` on `401`, never echoing the credential.

  Verify with API tests for:
  - success by body and by Basic;
  - no credential at all, and an uppercase or undashed `client_id`;
  - both at once, and another grant;
  - a credential for another deployment;
  - a deleted deployment and a nonexistent one, with identical answers;
  - an owner without a subject, with its own description;
  - a refusal body holding no part of the credential.
- [x] 3.2 Sign the access token (design D5; spec `deployment-token-endpoint`):
  - RS256 with the first signing key, `kid` its RFC 7638 thumbprint;
  - the claims in the spec, with `scope` the effective grant;
  - a 300 s lifetime;
  - a response with `token_type`, `expires_in`, the same `scope`, `Cache-Control: no-store` and no refresh token.

  Answer `503 temporarily_unavailable` when the keyring or the signing key is missing. Verify:
  - decode an issued token against the public key and assert each claim and header;
  - a grant above the ceiling yields the cut-down `scope`;
  - the `503`, also for an invalid credential.
- [x] 3.3 Add `/api/oauth/token` to `OUTSIDE_AUTHENTICATION` in `api/tests/test_public_paths.py`. Verify the public-paths tests pass.
- [x] 3.4 Run the full `api/` suite (`-n 8` at most) and verify it passes.

## 4. app-auth verifier

- [x] 4.1 Parse `APP_AUTH_PLATFORM_TOKEN_KEYS` (PEM public keys) at start, keyed by RFC 7638 thumbprint, failing start on an unparsable value. Derive the API issuer from `APP_AUTH_PLATFORM_URL` (design D7). Verify with config tests.
- [x] 4.2 In `bearerVerifier.verify`, route a token by `kid` (design D7, D8):
  - an API key requires the API issuer, its scopes come from the `scope` claim through `api-token-scopes`' parser, and its delegate (`X-Freepod-Delegate`) from the `azp` claim through `deployment-selection`'s parser;
  - anything else takes the realm path, requires the realm's issuer, and gets `*`;
  - the remaining checks are shared, and the group gate applies to the realm path only;
  - both admit as `bearer`.

  Verify with Go tests:
  - a valid API token is admitted with `X-Freepod-Credential: bearer`, `X-Freepod-Scope: deployments:write git:write` and `X-Freepod-Delegate: deployment:<id>`, and a realm token with no `X-Freepod-Delegate`;
  - an API-key token with the realm's `iss`, and a realm-key token with the API's `iss`, are both refused `invalid_token`;
  - an API token with `scope: "*"` is refused;
  - an expired or wrong-audience API token is refused;
  - on a gated environment, an API token is admitted while a realm token without the group still gets `403`.
- [x] 4.3 Update `daemons/app-auth/README.md`: the bearer section names the second issuer, its variable and its group-gate exemption. Verify by reading it against design D7 and D8.

## 5. Terraform

- [x] 5.1 In the app-auth module, add `tls_private_key.platform_token_t1` (RSA 2048) with a rotation comment like `oidc_signing_s1`. Pass its public PEM to app-auth as `APP_AUTH_PLATFORM_TOKEN_KEYS`, and output the private PEM for the caelus module (design D6). Verify with `terraform validate` and a dev `terraform plan` that shows only the expected additions.
- [x] 5.2 In the caelus module, add `random_bytes.deployment_credential_key_d1` and set `CAELUS_DEPLOYMENT_CREDENTIAL_KEYS` in a Secret of its own for the API and worker, `CAELUS_PLATFORM_TOKEN_SIGNING_KEYS` in a Secret of its own for the API only, and `CAELUS_API_AUDIENCE` in the API's config (design D6). Verify with the same plan.
- [x] 5.3 Add the Exact Ingress for `/api/oauth/token` modeled on `caelus-registry-token-ingress`, and update the route list comment in `networkpolicy-api.tf` (design D4). Verify:
  - with the plan;
  - after apply, `curl -s -X POST https://dev.freepod.eu/api/oauth/token -d grant_type=client_credentials` answers a JSON `401 invalid_client` with `WWW-Authenticate: Basic realm="freepod"` from the API, not a forward-auth refusal.

## 6. App Studio

- [x] 6.1 Chart: mount the Secret from `caelus.api.secretName` read-only at `/run/secrets/freepod` in the `opencode` container only. Set `FREEPOD_ENV` from `.environment`, and remove the `freepodEnv` value. Render unchanged when the block is absent (spec `app-studio-cli-credential`, design D10). Verify with `helm template` both with and without the block, checking that the SSH sidecar has no such mount.
- [x] 6.2 Image: add `/etc/freepod/config.json` with `["store", "!cat /run/secrets/freepod/credential.json 2>/dev/null || true"]`, and ensure the installed CLI is at least 0.31.0 (design D10). Verify in a locally built image that `freepod whoami` without a mount prints the not-signed-in error and no helper warning, and that with a mounted record and a stored login, the stored login is used.
- [x] 6.3 Rewrite AGENTS.md's "Signing in to Freepod" (spec `app-studio-cli-credential`):
  - check `freepod whoami` first, which normally succeeds;
  - keep the device-login steps only as the fallback;
  - add the paragraph on what the studio can reach and how to answer a refusal, without signing in to get around it.

  Verify by reading the section end to end against the spec's scenarios.
- [x] 6.4 Bump `image/VERSION` and the chart version, and point the chart at the new image. Set `api.scopes: [deployments:write, git:write]` in `products/catalog/appstudio/appstudio.yaml` with the new chart version. Add a Credential row to `products/appstudio/README.md`. Verify with the catalog validation the repository runs on catalog files, which now includes the grant check from 1.4 through `TemplateBlock`.
- [x] 6.5 Update `ui/docs/apps/products/appstudio.mdx` (design D10):
  - the studio is already connected to the owner's account, with no link and code;
  - it can build and manage only the apps it created and those the owner added to it;
  - people on the access list act through it with that reach;
  - a full `freepod login` in the studio gives it, and them, everything.

  Verify `npm run build` passes in `ui/docs`.

## 7. End to end on dev

- [x] 7.1 After `api-token-scopes` and `deployment-selection` are live on dev, apply Terraform, app-auth, the API and the curated template there. Create a new studio and verify in it that:
  - its namespace holds the Secret, and `helm get values` shows no credential;
  - `freepod whoami` prints the owner's email without a sign-in;
  - `freepod deploy` of the starter app succeeds, and `freepod shell` into it works after `freepod key add`, with the key listed with scopes `deployments:write git:write`;
  - `freepod status` lists only the apps the studio created, and an API `DELETE` of another of the owner's apps with the studio's token answers `404`;
  - the app-auth log shows the request admitted with `azp` `deployment:<id>`.
- [x] 7.2 On dev, verify the credential's lifecycle:
  - a release rotates it, and the old one still works until the next release;
  - a release that does not restart the studio's pod still updates `/run/secrets/freepod/credential.json` inside the running gVisor sandbox within about a minute, which D3's self-healing relies on;
  - deleting the studio makes the last credential's exchange answer `401 invalid_client`;
  - a studio whose owner has no bound subject falls back to the device login.

## Workflow follow-up

- Review, then archive the change and sync its delta specs.
- Production: once `api-token-scopes` and `deployment-selection` are live there, apply Terraform, then the services, then curate the template on prod and upgrade existing studios.
- Optional, later: delete the stored device login in existing studios with a one-off `kubectl exec`, so they act through their credential.
- Suggest a Freepod News post about App Studio publishing without a sign-in step.
