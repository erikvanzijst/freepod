# Design

## Context

- **The CLI side is done.** Client 0.31.0 asks configured credential helpers for a token
  request record and posts its `request` to its `token_endpoint`
  (`cli-credential-helpers`). A `client_credentials` record works without CLI changes.
  The CLI erases a record on `invalid_grant` / `invalid_client` and keeps it on anything
  else, including `503`.
- **The platform edge** (`daemons/app-auth/bearer.go`) accepts only RS256 JWTs signed
  by the realm's published keys, with the realm's `iss`, the environment's audience
  (`APP_AUTH_API_AUDIENCE`, `freepod-prod` / `freepod-dev`), `typ` `Bearer`, `sub`,
  and a verified `email`. On development it also requires the `freepod-dev` group
  (`APP_AUTH_PLATFORM_GROUP`). It admits with `X-Freepod-Credential: bearer`.
- **Scopes (`api-token-scopes`, a prerequisite).**
  - The verifier sets `X-Freepod-Scope`: `*` for sessions and realm tokens, and a
    token's own `scope` claim for any other issuer it accepts. The API authorizes on
    that alone.
  - The names are `<area>:read|write` for `account`, `git` and `deployments`, plus
    `admin`. They name actions, never resources.
  - An SSH key records the scopes of the credential that added it.
- **Deployment selection (`deployment-selection`, a prerequisite).**
  Which deployments a caller reaches: all of them for people, a chosen set for a
  delegate, with what a delegate creates joining its set. A delegate is named by the
  token's `azp`, here `deployment:<id>`; an SSH key a delegate adds opens what the
  delegate's set holds.
- **Precedents in the reconciler** (`api/app/services/reconcile.py`):
  - `_ensure_registry_pull_secret` publishes a derived credential (HMAC of the owner)
    into the namespace before Helm, rewritten on every reconcile.
  - `_ensure_oidc_secret` does the same for SSO, gated by template values, and
    `_remove_oidc_secret` drops it after Helm succeeds once the deployment no longer
    needs it.
  - `office.is_enabled` reads an opt-in from system values only.
  - Each deployment has its own namespace, which `_reconcile_delete` deletes.
- **Precedent for an endpoint outside forward-auth:** `/api/registry/token` has its own
  Exact Ingress with only `strip-identity` and `apex-headers`
  (`tf/app/caelus/ingress.tf`), listed in `api/tests/test_public_paths.py` as
  `OUTSIDE_AUTHENTICATION`.
- **Keys.** The app-auth Terraform module generates its keys inline (`random_bytes`,
  `tls_private_key`) and hands what the API needs through outputs
  (`oidc_client_keys`, `oidc_signing_keys`). `app_auth_oidc.parse_keyring` reads the
  `id:base64[,…]` keyring format, current first.
- **Settings the API already has:** `environment` (`prod` / `dev`, from
  `CAELUS_ENVIRONMENT`) and `domain`.
- **App Studio** sets `FREEPOD_ENV` from a hand-set `freepodEnv` value. Its AGENTS.md
  runs the device login whenever `freepod whoami` fails, and registers the studio's
  SSH key with `freepod key add`.
  - The CLI's store lives under `XDG_CONFIG_HOME=/workspace/.config`, on the volume,
    so a device login persists across restarts.
- **Users.** `user.keycloak_subject` is nullable: an account not seen since subjects
  were bound has none.
- **In flight:** the `opaque-user-ids` change makes `user.id` a string, keeping
  existing ids' text unchanged.

## Goals / Non-Goals

**Goals:**

- A new App Studio can run `freepod deploy` as its owner with no sign-in step.
- The studio's access is what it needs and no more: the apps in its selection (those
  it created and those the owner added) and the owner's GitHub repositories, never the account, billing or the owner's other apps.
- The credential is revoked by deleting the deployment and rotated by releasing it,
  with no stored secret and no new table.
- Nothing the edge or the API already accepts changes meaning.

**Non-Goals:**

- Scope names and their enforcement. `api-token-scopes` owns both; this change only
  chooses grants.
- Which deployments a delegate reaches. `deployment-selection` owns that; this change
  only names the delegate in the token.
- Personal access tokens. The endpoint's name and response shape leave room for them.
- A per-deployment rotation lever other than a release.
- Credentials for any product but App Studio. The opt-in is generic, so another product
  only needs its template value and chart support.
- Migrating existing studios. An upgraded studio gets the credential, but keeps any
  device login it already holds (the store comes first) and its SSH key, whose scopes are `*`.
  There are few of them; if wanted, an operator can later delete their stored login
  with a one-off `kubectl exec`.

## Decisions

### D1. The template's grant is the opt-in

- **The setting.** `api.scopes: [...]` in `system_values`, read like
  `office.enabled`. A non-empty grant, after the ceiling (D11), is the opt-in. There is
  no separate `api.enabled`: a credential with no scopes could only call the identity
  reads, so an empty or absent list means no credential, and two settings that could
  disagree (`enabled: true` with no scopes) are avoided.
- **The name.** `api` says what the deployment gets: access to the Freepod API. Like
  `auth` and `office`, system values are merged into the chart's values, so a chart
  sees its own grant. No catalog chart uses a top-level `api` value today; a product
  that did would need its own key renamed before opting in.
- **Never user values.** Even a capped credential acts on the owner's account, so a
  user value must never ask for one; otherwise a `custom` deployment running arbitrary
  code could.
- **The grant is read, not baked in.** The endpoint reads it from the deployment's
  desired template on every exchange. Neither the credential nor the published record
  carries it, because the pod can read and rewrite the record. Changing a grant means
  a new template version and a release, which also rotates the credential.
- **Validation.** Storing a template refuses a grant that is not a list of names or
  names a scope above the ceiling, so a mistake surfaces at curation, not as a
  silently narrower token.

### D2. The credential is an HMAC over the deployment, the owner and a release number

```
fpd_<deployment id, 32 hex>_<n>_<base64url(HMAC-SHA256(K, "freepod-deployment-credential|v1|<deployment id>|<owner id>|<n>"))>
```

- **Derived, not stored**, like the registry pull credential. Verifying recomputes it;
  there is no table, no migration and nothing to leak from a database dump.
- **`<deployment id>` in the MAC input** is the UUID as Postgres prints it (with
  dashes). The prefix carries it as 32 hex digits only so the credential is one token
  for secret scanners and shells.
- **The owner id** is in the MAC so that a change of owner invalidates the credential.
  It is the id as text, which is the same before and after `opaque-user-ids`.
- **`v1`** is the derivation version. Changing it, or the keyring, revokes every
  credential at once.
- **`fpd_`** lets secret scanners recognize a leaked credential.
- **The keyring** is `CAELUS_DEPLOYMENT_CREDENTIAL_KEYS` in the `id:base64` format,
  parsed with `parse_keyring`. Verification tries every key; derivation uses the first.

*Alternative: a random secret stored hashed per deployment.* That gives per-deployment
rotation without a release, at the cost of a table and of the reconciler losing
idempotency (it cannot republish a secret it only holds a hash of). Deletion and
releases are enough revocation for a studio. A hashed table is the right shape for
personal access tokens, if they come.

### D3. The release number is the generation, accepted in a window

The reconciler writes the Secret before `helm upgrade` with the **desired** release
number. `applied_release_id` moves only after Helm succeeds. The endpoint therefore
accepts `n` with `a − 1 ≤ n ≤ d` (`a` = applied number, or `1` when nothing has been
applied; `d` = desired number). The window covers three cases:

| Moment | Pod holds | `a` | `d` | Accepted because |
|---|---|---|---|---|
| A pod restarted during the upgrade | `d` | old | new | `n = d` |
| The release failed and rolled back | `d` (Secret already rewritten) | old | new | `n = d` |
| The release succeeded, the pod was not restarted, and the kubelet has not refreshed the mount yet (about a minute) | `a − 1` | new | new | `n = a − 1` |

A gap of failed releases between two successful ones can briefly strand a pod's older
number. The kubelet refreshes the mounted file within about a minute, and the CLI reads
the file again on every renewal (`cli-credential-helpers` D6), so this is self-healing.

Stopping and starting a deployment makes no release, so the number is unchanged.

### D4. `POST /api/oauth/token`, outside forward-auth

- **Routing:** an Exact Ingress of its own, copying `caelus-registry-token-ingress`:
  `strip-identity` and `apex-headers`, no forward-auth. The API reads only the request
  itself. It joins `OUTSIDE_AUTHENTICATION` in `test_public_paths`.
- **Client authentication:** `client_secret_post` (what the CLI sends) or HTTP Basic,
  as RFC 6749 §2.3.1 requires servers to support; both at once is `invalid_request`.
- **Checks, in order:**
  0. The keyring and a signing key are configured; otherwise `503
     temporarily_unavailable` before anything else, since no credential can be checked.
  1. `grant_type` is `client_credentials`, and the client authenticated one way only.
  2. The credential parses, and `client_id` is the deployment id from its prefix in
     lowercase canonical form (with dashes), as `azp` is (`deployment-selection`). A
     missing credential fails here.
  3. The deployment exists, has no `deleted_at`, and is not `deleting` or `deleted`,
     and its owner has no `deleted_at`. `deleted_at` is set when deletion is requested
     and stays set if the uninstall fails and the status becomes `error`, so the status
     alone would revive a deployment whose deletion failed.
  4. Its desired template grants at least one scope within the ceiling (D1, D11).
  5. `n` is in the window (D3).
  6. The MAC matches under some key, compared in constant time.
  7. The owner has a `keycloak_subject`.

  Failures in steps 2–6 are one indistinguishable `401 invalid_client`, so the endpoint
  does not reveal which deployments exist. Step 7 has its own description, because the
  remedy (sign in to Freepod once) is the user's.
- **Errors** are RFC 6749 §5.2 JSON (`error`, `error_description`), raised outside
  FastAPI's `{"detail": …}` shape. The CLI's `post_form` reads `error`; `401
  invalid_client` makes it erase the record and try the next helper, which in the
  studio means falling back to the device login.
- **No rate limit.** The MAC is 256 bits, and each attempt is one indexed lookup and an
  HMAC.

### D5. The access token: RS256, a key of its own, five minutes

- **Its own key, not app-auth's OIDC signing key.** The OIDC key signs ID tokens for
  every SSO-enabled tenant app. Sharing it would make any bug that let a tenant
  influence `aud` or `iss` there a way to mint platform tokens. A separate key keeps
  the two issuers apart at the signature, not only the claims.
- **RS256**, the one algorithm the verifier's allowlist and key parsing already handle,
  for both of the issuers it knows.
- **`iss` `https://<domain>/api/oauth`** is distinct from the realm's. **`aud`** is the
  same API audience as CLI tokens, so nothing past the edge has to tell them apart.
- **`sub`** is the owner's Keycloak subject. The API resolves the caller by subject
  exactly as for a CLI token.
- **`azp` `deployment:<id>`** puts the deployment in the verifier's logs.
- **Five minutes** bounds how long a deleted studio's last token lives. It matches the
  realm's access token lifetime order of magnitude, and the CLI renews on `401`.
- **`scope`** is the grant under the ceiling, space-separated and sorted. The same
  string is the response's `scope`.
- **The API's settings:**
  - `CAELUS_PLATFORM_TOKEN_SIGNING_KEYS`: PEM private keys, current first.
  - `CAELUS_API_AUDIENCE`: the same Terraform value app-auth gets.
  - The issuer and the token endpoint, derived from `domain`.

### D6. Terraform generates the keys

- **Signing key, in the app-auth module:** `tls_private_key.platform_token_t1` (RSA
  2048), beside `oidc_signing_s1`.
  - Its private PEM is output to the caelus module (`CAELUS_PLATFORM_TOKEN_SIGNING_KEYS`),
    in a Secret of its own mounted by the API only: the worker derives and publishes
    credentials but never signs. `CAELUS_API_AUDIENCE` is not secret and goes in the
    API's config.
  - Its public PEM goes to app-auth as `APP_AUTH_PLATFORM_TOKEN_KEYS`.
  - Rotating: add a key in front, apply, and drop the old one after five minutes.
- **Credential keyring, in the caelus module:**
  `random_bytes.deployment_credential_key_d1`, as `d1:<base64>`.
  - In a Secret of its own, mounted by the API and the worker, which are the only ones
    that need it.
  - Rotating: add `d2` in front, apply, and let each opted-in deployment reconcile so
    it republishes its credential. Then drop `d1`.

Both modules already exist and are applied per workspace, so no tfvars change is
needed and dev and prod get different keys by construction.

### D7. The verifier binds issuer to key

`bearerVerifier` gains a static set of API keys, keyed by RFC 7638 thumbprint, parsed
from `APP_AUTH_PLATFORM_TOKEN_KEYS` at start. An unparsable value is a startup error.
For a token:

1. If its `kid` names an API key: verify with that key, then require `iss` to be the
   API's issuer. Its scopes are its `scope` claim (`api-token-scopes`).
2. Otherwise: the realm path as today (JWKS cache, `503` while the keys are
   unobtainable), then require the realm's `iss`. Its scopes are `*`.

The remaining checks (audience, expiry, `nbf`, `typ`, `sub`, verified `email`) are
shared. The group gate applies to the realm path only (D8). API keys are static, so
the API path never answers `503`. The issuer is
`APP_AUTH_PLATFORM_URL + "/api/oauth"`, which app-auth already knows.

Both paths admit with `X-Freepod-Credential: bearer`. An earlier draft added a
`deployment` credential kind. It was dropped: how a token was obtained is not an
authorization input, and every later delegate (user API tokens, for one) would have
needed a kind of its own.

### D8. Tokens of the API's issuer skip the development group gate

The API knows nothing of Keycloak groups, so it cannot put a `groups` claim in the
token. A deployment token can only come from the credential of a live deployment on
that environment, and its owner created that deployment while signed in through the
gate. Removing someone from `freepod-dev` therefore does not stop their existing
studios until those are deleted. That is acceptable for the development environment,
whose gate keeps strangers out rather than revoking members.

### D9. The chart contract

- **Injected values:** `caelus.api.secretName` and `.environment`
  (`settings.environment`). The block is absent when no Secret was published, so a
  chart renders without it.
- **Secret lifecycle:** written before Helm. Removed after Helm succeeds when the
  deployment no longer opts in, like the OIDC Secret, so a rollback keeps what the
  previous release reads. Deleted with the deployment's namespace.
- **Why the environment is injected:** the record's `environment` and the studio's
  `FREEPOD_ENV` must agree, or the CLI skips the record with a warning
  (`cli-credential-helpers`). Taking both from the platform removes the hand-set
  `freepodEnv` value, which could disagree.

### D10. App Studio

- **Grant:** `deployments:write git:write`, over the studio's selection: the apps it
  created and those the owner added (`deployment-selection`).
  - `deployments:write` lets `freepod init`, `deploy`, `status`, `log`, `var`,
    `shell`, `cp`, `db` and `key add` work on those apps.
  - `git:write` lets the image's Git helper (`!freepod git credential`) push, and lets
    the agent create repositories.
  - Nothing else: the owner chooses a handle and accepts new terms in the browser
    already, and the CLI tells the agent so.
- **Chart:**
  - A `secret` volume from `caelus.api.secretName`, mounted read-only
    at `/run/secrets/freepod` in the `opencode` container only. It is outside
    `/workspace`, so not on the volume and not committed by the agent.
  - `FREEPOD_ENV` comes from `.environment`, and the `freepodEnv` value goes.
- **Image:** `/etc/freepod/config.json`:

  ```json
  {"credential": {"helpers": ["store", "!cat /run/secrets/freepod/credential.json 2>/dev/null || true"]}}
  ```

  - The snippet prints nothing and exits zero when no record is mounted, so studios
    without a credential see no helper warning.
  - `store` stays first, so an owner who deliberately runs `freepod login` in the
    studio gets a full login. That is the owner's call, made in their own browser.
- **SSH key.** The agent registers the studio's key with `freepod key add` as today.
  The key is stored with the credential's scopes and the studio as its delegate, so
  it opens only the apps in the studio's selection (`deployment-selection`).
- **AGENTS.md:**
  - "Signing in to Freepod" becomes "you are normally signed in already". The
    device-login steps stay as the fallback when `freepod whoami` fails, for an
    environment without keys or an owner without a bound subject.
  - A short paragraph on what the studio can reach. A refusal naming a scope, or an
    app the owner names that the CLI cannot find, means it is out of the studio's
    reach. The agent says so, and never starts a sign-in to get around it.
- **User docs:** `ui/docs/apps/products/appstudio.mdx` says the studio is already
  connected to the owner's account, that it can build and manage only the apps it
  created and those the owner added to it, and that people on the studio's access list act through it with
  the same reach, or with everything if the owner signs the studio in with
  `freepod login`. Helpers stay undocumented (`cli-credential-helpers`).

### D11. A fixed ceiling over every grant

- **The ceiling:** `deployments:read`, `deployments:write`, `git:read`, `git:write`.
  It is a constant in the API. A deployment credential's selection is never "all
  deployments" (`deployment-selection`), so `deployments:write` here reaches only what
  the delegate created or the owner granted it.
- **Applied in two places.** The endpoint issues the grant's intersection with it, and
  template validation refuses anything outside it.
- **Why a ceiling at all, when templates are admin-curated.** A grant is a line in a
  catalog file, reviewed with a chart bump. A slip such as `account:write` would hand
  every studio's agent, and everyone on its access list, the owner's account.
  `admin` would be worse. The ceiling makes that impossible rather than unlikely.
- **Raising it** is a code change with its own review, which is the right weight for
  giving software in tenant pods more power.

## Risks / Trade-offs

- [The agent can act for the owner from the first second, before the owner has
  approved anything] → Only within `deployments:write git:write` over the studio's
  selection: the apps it created and those the owner added to it. Today's device login, which nearly every studio performs, grants everything. Creating the
  studio is the owner's consent to what the studio can do.
- [People on the studio's access list act through the agent and the terminal with the
  studio's reach] → They can create apps, change and delete the ones in the studio's
  selection, and read their variables and databases, and push to the owner's GitHub repositories
  through the studio. That is what sharing a studio means. The user docs say so.
- [An owner who runs `freepod login` in the studio gives it, and its access list, full
  power] → A deliberate act in the owner's own browser (D10). AGENTS.md tells the agent
  never to suggest it.
- [A leaked credential works until the next release or deletion] →
  - `fpd_` lets secret scanners recognize it.
  - The mount sits outside the workspace.
  - Its reach is the studio's grant.
  - An operator can rotate it by forcing a release.
- [Compromise of `CAELUS_DEPLOYMENT_CREDENTIAL_KEYS` lets an attacker act within the
  grant for every studio owner] → The key lives only in the API and worker Secret, the
  same exposure as the registry pull key and the OIDC client keyring. Rotation is D6.
- [An owner without a bound subject gets `invalid_client`] → The CLI erases nothing
  that matters (the helper is read-only), and the agent falls back to the device login.
  That login binds the subject, so the next studio start works. It is also a full
  login, which the owner approves in the browser.
- [The development group gate does not revoke existing studios] → D8. Deleting the
  studio does.
- [Clock skew between the API and app-auth] → Both run in the same cluster. The
  verifier already allows 60 s for `nbf`. The API sets no `nbf`.

## Migration Plan

1. **Prerequisites:** `api-token-scopes` and `deployment-selection` are live on the
   environment: the verifier passes a non-realm token's `scope` claim, the API
   enforces scopes, and the API and ssh-auth limit a delegate to its selection.
2. **Terraform:** keys, settings, the `/api/oauth/token` Ingress, and app-auth's new
   environment variable. Apply dev, then prod.
3. **app-auth** with the second issuer. Harmless before any token exists.
4. **The API and worker:** the endpoint, the ceiling, template validation, and the
   reconciler's Secret and values. No template grants scopes yet, so nothing changes
   for tenants.
5. **App Studio:** image and chart, then the catalog template with the grant, curated
   onto dev first. Upgrading a studio to the new template reconciles it, which
   publishes its Secret. New studios get it from their first release.
6. **Rollback:** remove the grant and release. The reconciler drops the Secrets after
   Helm, and the studios fall back to the device login. The verifier and endpoint can
   stay.
