# freepod client — development notes

Everything about maintaining `cli/`: the invariants, the contracts with the
platform, and the reasoning behind the parts that look odd.

`README.md` is a different document with a different audience. It ships to PyPI
as the package's landing page and is written for a developer deploying their own
project, so it stays short and carries no platform internals. **New detail
belongs here, not there.** `README.md` changes only when the end-user surface
does.

The *behavioral contract* is specified in the sixteen `cli-*` capabilities
under `openspec/specs/`; each section below links to the one(s) it restates.
They say what must be true. This file says how it is arranged and why, and
carries the operational detail the specs do not — the RFC citations, the
Keycloak quirks, the concrete values, and the D-numbered rationale.

The capabilities: [cli-authentication](../openspec/specs/cli-authentication/spec.md),
[cli-build-history](../openspec/specs/cli-build-history/spec.md),
[cli-build-submission](../openspec/specs/cli-build-submission/spec.md),
[cli-database-status](../openspec/specs/cli-database-status/spec.md),
[cli-delete](../openspec/specs/cli-delete/spec.md),
[cli-deploy](../openspec/specs/cli-deploy/spec.md),
[cli-distribution](../openspec/specs/cli-distribution/spec.md),
[cli-environments](../openspec/specs/cli-environments/spec.md),
[cli-init](../openspec/specs/cli-init/spec.md),
[cli-log](../openspec/specs/cli-log/spec.md),
[cli-project-archive](../openspec/specs/cli-project-archive/spec.md),
[cli-project-file](../openspec/specs/cli-project-file/spec.md),
[cli-releases](../openspec/specs/cli-releases/spec.md),
[cli-ssh-keys](../openspec/specs/cli-ssh-keys/spec.md),
[cli-terms-acceptance](../openspec/specs/cli-terms-acceptance/spec.md),
[cli-vars](../openspec/specs/cli-vars/spec.md).

The numbered decisions the source comments cite (D2, D4, D6, D10, D14, …) are
in [add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)
(D1–D16). Capabilities added later carry their reasoning in their own archived
designs: [add-deployment-logs](../openspec/changes/archive/2026-08-18-add-deployment-logs/design.md)
for `cli-log`, [releases-api-and-nested-builds](../openspec/changes/archive/2026-08-22-releases-api-and-nested-builds/design.md)
for `cli-releases` and `cli-build-history`, [deployment-vars](../openspec/changes/archive/2026-08-24-deployment-vars/design.md)
for `cli-vars`, [account-ssh-keys](../openspec/changes/archive/2026-08-28-account-ssh-keys/design.md)
for `cli-ssh-keys`, and [database-connection-details](../openspec/changes/archive/2026-08-29-database-connection-details/design.md)
for `cli-database-status`.

## Working in this package

```bash
cd cli
uv sync
uv run pytest          # the full suite
uv run freepod --help
```

That last line only suits commands needing no project — `--help`, `whoami`,
`login`. Anything project-scoped discovers `.freepod.json` by walking up from
**cwd**, which `cd cli` has moved. Stay in the project and point uv at this
package instead:

```bash
cd ~/myapp
uv run --project /path/to/cli freepod releases
```

Four rules hold the package's shape. Each is pinned by a test in
`tests/test_package.py`, so breaking one fails CI rather than shipping.

1. **Nothing imports the API server.** The client talks to a deployed platform
   over HTTP like any third-party consumer would. It shares no code with `api/`,
   not even constants.
2. **Runtime dependencies are exactly `click`, `httpx`, `pathspec`** — all pure
   Python, so installation needs no compiler and every wheel works everywhere.
3. **Python 3.10 is the floor**, so the client installs on Ubuntu 22.04's
   system Python. The rest of the monorepo targets ≥3.11; this package must
   not. CI runs the suite on 3.10 and 3.14.
4. **Every error class carries its exit code** (`__init__.py`), so the exit-code
   table is a property of the exception hierarchy rather than a `main()` that
   has to remember.

A fifth rule is not testable but matters more than any of them: **the client
learns platform values at runtime rather than embedding them.** The archive size
limit comes from the upload slot, the current ToS version from the platform, the
required project values from the product template's schema, the wildcard domains
from the API. The client ships on its own cadence, so a constant baked in here
is wrong the first time the platform retunes it — and wrong in the direction
that locks users out until they upgrade.

## Module map

| Module        | Holds                                                                                                                                  |
|---------------|----------------------------------------------------------------------------------------------------------------------------------------|
| `__init__.py` | The error hierarchy and the exit codes. A leaf module, so the imports stay acyclic.                                                    |
| `cli.py`      | The `click` entry point: flags, per-command wiring, and `main()`'s error→exit-code mapping.                                            |
| `config.py`   | The two environments, the OAuth client ids, wait defaults, and on-disk paths.                                                          |
| `auth.py`     | Both OAuth2 flows, issuer discovery, redeeming a token request, and `Session` — acquisition and renewal only.                           |
| `credentials.py` | Credential helpers: token request records, `config.json`, running helpers, and the built-in `store` (`tokens.json`).               |
| `api.py`      | The HTTP client, the 401/403 contract, and retries for safe methods.                                                                   |
| `project.py`  | `.freepod.json`: load, save, format 1 migration, project-root discovery.                                                               |
| `fields.py`   | What a project file sends: identity, icon, `managed_fields`; the caller's deployment names.                                            |
| `initialize.py` | `init`: name, hostname, the create.                                                                                                  |
| `link.py`     | `link` and its picker.                                                                                                                 |
| `apply.py`    | `apply`, and the unapplied-changes warning.                                                                                            |
| `values.py`   | Schema-driven prompting and hostname normalization.                                                                                    |
| `archive.py`  | Packing the working tree: ignore layering, pruning, and the tar stream.                                                                |
| `build.py`    | Upload slot, presigned POST, build creation, and log streaming.                                                                        |
| `deploy.py`   | The pipeline: preflight → pack → upload → build → release, plus rollout following.                                                     |
| `delete.py`   | The teardown: confirming it, requesting it, and following it to gone.                                                                  |
| `history.py`  | The build history: reading the project's builds and rendering the table.                                                               |
| `status.py`   | `freepod status`: the summary object behind `--json`, the state derivation, and the table rendered from it.                            |
| `releases.py` | The release history: this project's deployment's rollouts, and the live mark.                                                          |
| `vars.py`     | `freepod var`: the vars sub-resource, input parsing, and the hidden-value table.                                                       |
| `table.py`    | Shared listing rendering: timestamps, durations, digest abbreviation, columns. A leaf.                                                 |
| `logs.py`     | `freepod log`: SSE parsing, the resume cursor, and reconnection.                                                                       |
| `tos.py`      | Terms acceptance: the gate, the prompt, and recording an acceptance.                                                                   |
| `keys.py`     | `freepod key`: the account's keys, the local key record, and fingerprint recovery.                                                     |
| `database.py` | `freepod db`: the deployment's database, the masking rule, and the absence shape.                                                      |
| `bucket.py`   | `freepod bucket status`: the bucket endpoint, the credentials it yields, and the masked rendering.                                     |
| `objects.py`  | The bucket's object commands: remote paths, resolution, safe local paths, the transfer pool, `ls`/`cp`/`mv`/`rm`/`cat`/`link`.          |
| `s3.py`       | The small S3 client those use: SigV4 signing and presigning, and the operations, over `httpx`.                                         |
| `ssh.py`      | The SSH assembly shared by `shell`, `cp`, `db shell` and `db proxy`: the one key to offer, the pinned host key, and the argument list. |
| `copy.py`     | `freepod cp`: which side is the deployment's, the refusals made before connecting, and the transfer script.                            |
| `skill.py`    | The packaged agent instructions: reading `assets/SKILL.md`, and where to install it.                                                   |

## Environments

Two named environments and no caller-supplied base URL: an access token is bound
by its audience to one environment, so an arbitrary address would need the
issuer and client id to travel with it — a discovery endpoint the platform does
not publish (design D2).

| Name   | API base                 | OAuth client       | Notes                                      |
|--------|--------------------------|--------------------|--------------------------------------------|
| `prod` | `https://freepod.eu`     | `freepod-cli-prod` | The default.                               |
| `dev`  | `https://dev.freepod.eu` | `freepod-cli-dev`  | Gated on the `freepod-dev` Keycloak group. |

Selection is `--env`, then the environment recorded in `.freepod.json`, then
`FREEPOD_ENV`, then `prod`; the file outranks the variable, and reading it is
best-effort. Inference is what makes `dev` invisible to the end user — a
project on dev is deployed, logged, and deleted by the same commands as one on
prod, without `--env` anywhere.

Both clients are public: PKCE proves client identity and no secret exists. The
issuer is `https://keycloak.freepod.eu/realms/freepod` for both. The dev gate
is `allowed_groups` in `tf/app/main.tf`, empty on prod; a non-member holding a
perfectly valid token gets a bare 401 on every request, which is why the 401
message names the group.

Spec: [cli-environments](../openspec/specs/cli-environments/spec.md) · Rationale:
[add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

## The command surface

| Command  | What it does                                                                                                 | Adds                                |
|----------|--------------------------------------------------------------------------------------------------------------|-------------------------------------|
| `login`  | Authenticate and hand the credential to the helpers, unless one already yields a token. Offers the terms.    | `--loopback`, `--device`, `--force` |
| `logout` | Send `erase` for the selected environment's credential to every helper. Revokes nothing on the platform.    |                                     |
| `whoami` | Report who the stored credential authenticates as. Never opens a browser. `--verbose` names its helper.      |                                     |
| `init`   | Name the app, claim its hostname, create its deployment, and write `.freepod.json`.                          | `--name`, `--hostname`, `--force`   |
| `link`   | Point `.freepod.json` at an existing deployment, by name or id, or picked from a list.                      | `--force`                           |
| `apply`  | Send `.freepod.json` to the deployment without building; rolls out staged vars.                              |                                     |
| `deploy` | Preflight → pack → upload → build → release, with `.freepod.json` in the same release.                       | `--no-build` (= `apply`), `--no-gitignore` |
| `delete` | Tear down the project's deployment, and follow the teardown to gone.                                         | `--yes/-y`, `--no-wait`             |
| `status` | Report the project's deployment: identity, state (status × power × stop reason), release, plan, sign-in, drift, storage. | `--json`                            |
| `builds` | List the project's builds, marking the one this project runs. `builds log` prints one build's log.           | `--limit`, `--all`; `-f` (log)      |
| `log`    | Stream the project deployment's application output.                                                          | `-f`, `-n`, `-r`, `-t`              |
| `db`     | Group holding the deployment's database. `db status` reports identity, credential (masked), and quota state. | `--show-password` (status)          |
| `bucket` | Group holding the deployment's bucket: `status`, and `ls`, `cp`, `mv`, `rm`, `cat`, `link` on its objects.  | `--show-secret` (status), `-l`, `-r` |

`status --json` prints the summary object the table is rendered from, so the two
forms cannot disagree. Its top-level keys are pinned by `tests/test_status.py`;
keys are added, never renamed or removed, within a major version. `state` is the
derived word (`running`, `stopping`, `starting`, `stopped`, `pending`,
`provisioning`, `failed`, `deleting`) and `status`/`power` carry the platform's
raw values beside it. A storage read that fails becomes `{"error": …}` rather than
failing the command; an absent database or bucket is `null`. The report never
carries a credential or an in-cluster address.

Global: `--env` (hidden from `--help`, as is `FREEPOD_ENV`), `--verbose`, `--quiet`, `--timeout`, `--version`, `-h/--help`.
`--verbose` and `--quiet` together are a usage error.

> **A negative flag needs `is_flag=True` and an inverted variable, not
> `flag_value=False, default=True`.** That declaration resolves to `True` on
> click 8.1 and to `False` on 8.3+, so `--no-gitignore`
> was silently *on* for everyone on a current click — deploy packed everything
> `.gitignore` excludes. `pyproject.toml` asks only for `click>=8.0`, so both
> versions are live. `tests/test_cli.py` pins the resolved default of every
> negative flag rather than its spelling.

`--version` reports the *installed* distribution metadata rather than a literal,
so it only answers correctly for an installed package — which `uv run` arranges.

### Streams

Results go to **stdout**, everything else to **stderr**, so a piped stdout
carries only the result:

```bash
URL=$(freepod deploy)      # https://myapp-ada.freepod.app
```

`--quiet` silences the diagnostics and leaves the result and any error; a quiet
deploy discards the build log through a sink rather than buffering it, so a
large build does not accumulate in memory purely to be thrown away. Color is
suppressed when stdout is not a terminal and whenever `NO_COLOR` is set —
`ctx.color = False` rather than leaving it to click, which would still color a
terminal that asked not to be. `tests/test_surface.py` pins all of this.

### Exit codes

`130` on interrupt. A **timeout is not a failure** and has no code of its own:
`--timeout` bounds how long the client waits, never what the platform does, and
applies to whichever wait is in progress — login 300s, build 1800s, rollout 600s
by default. `DEFAULT_HTTP_TIMEOUT` (30s) is a separate, per-request bound.

Spec: [cli-distribution](../openspec/specs/cli-distribution/spec.md) · Rationale:
[add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

## Authentication

The flow is auto-detected, and the client always logs which one it picked and
why (`Using the device flow — running in a container (/.dockerenv present).`).
Override with `--loopback` or `--device`.

`Session` (`auth.py`) owns acquisition and renewal only. Interpreting the API's
responses is `api.py`'s job, which drives `refresh()` and `login()` from there.

A login reads its authorization, device and token endpoints from
`<issuer>/.well-known/openid-configuration`, fetched once per login. The issuer
and each environment's client id stay fixed in `config.py`.

Spec: [cli-authentication](../openspec/specs/cli-authentication/spec.md) ·
Rationale: [add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

### Loopback + PKCE — when a browser is reachable

Binds an ephemeral port on `127.0.0.1`, opens the browser to the authorization
endpoint with `redirect_uri=http://127.0.0.1:<port>/callback`, waits for the
redirect, verifies `state`, and exchanges the code with the `code_verifier`.

> **The callback path must be exactly `/callback`.** The registered redirect
> URIs are the port-less forms `http://127.0.0.1/callback` and
> `http://localhost/callback`. Keycloak relaxes *port* matching for loopback
> hosts (RFC 8252 §7.3) so any ephemeral port works, but the **path is matched
> exactly**, and `127.0.0.1` and `localhost` are distinct host strings. Any
> other path fails with `invalid redirect_uri`.

The listener binds `127.0.0.1` only, never `0.0.0.0`, stops as soon as the
callback arrives (or the wait elapses, so it cannot hang forever), and answers
`404` to anything that is not `/callback` — which keeps a browser's speculative
`/favicon.ico` fetch from consuming the one request it waits for.

### Device authorization grant — when there is no shared browser

For containers, SSH sessions, and CI. The client prints a URL and a short user
code; approval happens on whatever device has a browser, and nothing secret
transits the terminal.

> **Keycloak requires PKCE on the device endpoint too.** RFC 8628 has no
> redirect and therefore no PKCE, but these clients mandate PKCE and Keycloak
> enforces it here as well. The `code_challenge` and `code_challenge_method` go
> to the *device* endpoint, and the `code_verifier` goes with every poll.
> Omitting them fails with `invalid_request` / `Missing parameter:
> code_challenge_method`. This surprises most implementations.

Polling handles `authorization_pending`, `slow_down` (backs the interval off by
5s), `expired_token`, and `access_denied`. The device code lives 600 seconds.

**Why the code is printed even though Keycloak never asks for it.** RFC 8628
§3.3.1 says clients *MUST* display the `user_code` even when offering
`verification_uri_complete`, because the server is expected to echo it back and
ask the user to confirm it matches — an anti-phishing check (§5.4). **Keycloak
24 does not do that half.** It consumes the code from the query string and goes
straight to sign-in and consent, so the code appears nowhere on screen. Here the
code is therefore a *fallback*: if the long URL is mangled by terminal wrapping,
open `https://keycloak.freepod.eu/realms/freepod/device` and type it in.

`urn:ietf:wg:oauth:2.0:oob` (print-and-paste) is **not** an option — Keycloak
removed it before 24.0 and it is not registered on these clients.

### How "no browser" is detected

In order, first hit wins, all in `detect_browser()`:

1. `/.dockerenv` exists.
2. `docker`, `containerd`, `kubepods`, or `libpod` appears in `/proc/1/cgroup`.
3. On Linux, none of `DISPLAY`, `WAYLAND_DISPLAY`, `BROWSER` is set.
4. `webbrowser.get()` raises.

Any hit selects the device flow. A container is disqualifying even when a
browser binary is installed: the redirect would land on the *container's*
`127.0.0.1`, which the user's browser cannot reach.

### Tokens and storage

Scopes requested: `openid email profile offline_access`. Access tokens live
**300 seconds**; `offline_access` yields an offline refresh token (`typ:
Offline`) with no absolute expiry, valid as long as it is used at least once
every 30 days.

Access tokens live in memory only. What is stored is a **token request
record**: the environment, the token endpoint, and `request`, the form fields
to post there (`grant_type` among them). The client redeems every record the
same way and never picks the endpoint or the grant itself.

### Credential helpers

Records come from credential helpers, modeled on git's. The list is
`credential.helpers` in `/etc/freepod/config.json` (POSIX only), then in
`${XDG_CONFIG_HOME:-~/.config}/freepod/config.json`, concatenated; `""` clears
what came before. `FREEPOD_CREDENTIAL_HELPER` replaces both with one helper. An
empty list means `["store"]`.

```json
{"credential": {"helpers": ["store", "!cat /run/secrets/freepod/credential.json"]}}
```

A helper string is `store` (built in), `!<snippet>` (run with `sh -c`, the
operation as `$1`, refused on Windows), an absolute path, or a name `<n>` run as
`freepod-credential-<n>` from `PATH`. Arguments split by POSIX shell rules.
The operation (`get`, `store`, `erase`) is the last argument; stdin carries one
JSON object, `{"environment": …}` for `get` and the record otherwise; stdout is
read for `get` only; stderr passes through.

Helpers are asked in order. A record for another environment, a refused or
malformed answer, or a failing helper is skipped with a warning that names the
helper and never the output. A record the token endpoint rejects
(`invalid_grant`, `invalid_client`) is sent to every helper with `erase`, and
the next helper is asked; any other redemption failure stops the command.
Renewal after a `401 invalid_token` asks the helpers again. A login, and a
rotated refresh token, go to every helper with `store`.

The built-in `store` keeps one record per environment in
`${XDG_CONFIG_HOME:-~/.config}/freepod/tokens.json` (version 2), written
atomically at `0600` in a directory created `0700` — and re-`chmod`ed on every
use, because `mkdir` applies its mode only when it creates the directory.
Reading never creates anything. An entry in the version 1 shape (`client_id`,
`refresh_token`) is answered as a refresh token record for the issuer's token
endpoint. `erase` removes an entry only when its `request` matches.

Raw tokens are never printed. `--verbose` shows decoded *claims* (`aud`, `azp`,
`email`, `exp`, `groups`, …) — decoded for display only, never used to make a
trust decision. The edge is what verifies tokens.

**A token grants full account authority.** The API authorizes on user identity
alone and has no notion of OAuth scopes, so a token cannot be narrowed to
read-only or to a single deployment — it is equivalent to a browser session for
that user. Worth weighing before one goes into CI.

`freepod logout` erases only the **local** copies. Server-side revocation is
through the Keycloak account console (Applications → offline sessions), which
lists sessions issued to `freepod-cli-*`. Revoking stops further refresh; an
already-issued access token stays valid for up to its remaining 300 seconds.

## The API status-code contract

The platform edge refuses as RFC 6750 §3 describes, with a
`WWW-Authenticate: Bearer` challenge, and the client decides by its `error`:
`401` with `invalid_token` refreshes and retries once; `401` without an error
code stops and names the login command; `403` with `insufficient_scope` stops
without re-authenticating, since the account lacks the environment's group. A
`403` the API issues itself is a JSON document carrying `detail`, a permission
error. The table is in `freepod/api.py`.

Retries: safe methods only (`GET`, `HEAD`, `OPTIONS`), `MAX_ATTEMPTS = 3`
including the first, backoff starting at 0.5s and doubling. Anything that could
create or duplicate state fails to the caller instead.

Spec: [cli-authentication](../openspec/specs/cli-authentication/spec.md) ·
Rationale: [add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

## The deploy pipeline

`preflight → pack → upload → build → release`, in that order, so that everything
a cheap read can refuse is refused before a build is spent.

Spec: [cli-deploy](../openspec/specs/cli-deploy/spec.md) · Rationale:
[add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

Preflight, cheapest and most fatal first:

1. The project file: that it records a deployment, on this environment, and
   that its icon can be read.
2. `GET /api/me` — the first request that actually exercises the credential.
3. `GET /api/products` — the `custom` product and its canonical template.
4. The recorded deployment, so one deleted out of band is reported here rather
   than after a four-minute build.
5. Any newly required value, by asking. The answer goes with this release, not
   into the file.

Then the archive is packed, uploaded and built against that deployment, and the
build released by one update, built as `apply` builds it plus the template, the
build and its image. A deployment `init` created moments ago may still be
provisioning, so the release waits for it to settle.

Rationale: [builds-belong-to-deployments](../openspec/changes/archive/2026-09-25-builds-belong-to-deployments/design.md)
D6, and the deployment-identity-and-project-file design D3 and D7, which move
creation to `init`.

Things worth knowing about each step:

- **User values are submitted whole.** The platform replaces stored values
  wholesale, so the update carries the deployment's stored values with the
  file's keys over them (design D8 of `add-freepod-cli`).
- **The rollout is followed by generation, not by status.** `generation` is
  incremented atomically by the update and returned with it; a `ready` carrying
  an older generation belongs to the previous rollout, and reporting it would
  announce an address still serving the old image.
- **An update is refused unless the deployment is settled.** The guard is
  server-side and atomic (`WHERE status IN ('ready','error')`), so the client's
  `SETTLED_STATUSES` is a mirror of it, not the authority.
- **What preflight cannot catch** is a template that narrowed rather than grew:
  a tightened `pattern`, or a property removed under `additionalProperties:
  false`, passes every check and is refused at release, after the build is
  spent. That refusal is a 409 indistinguishable by status from "retry in a
  moment", which is why `describe_conflict()` reads the `detail` string and not
  the code, and why each mapping is pinned by a test. Anything unrecognized is
  quoted verbatim rather than guessed at — an invented message would be wrong
  exactly when it mattered most.

## Creating, linking and applying

`init` creates the deployment (`initialize.py`). It asks for the name, offering
the directory's or the first free `<name> N`, then the hostname, offering the
name as a label or the first usable `-2` to `-5` of it. `--name` and
`--hostname` skip the prompts. Before asking it makes the checks a create
needs: a free plan (`select_free_plan`: anything priced puts the deployment
behind a checkout page this client cannot drive), the handle and the terms. It
creates with no image, records only the pointer, and returns without waiting
for provisioning. An unlinked file's keys go in the create as
`managed_fields`.

`link` (`link.py`) records an existing deployment. A new file gets the
deployment's managed fields back, except the icon, so the next apply claims
them again. The picker is `prompt_toolkit`.

`apply` (`apply.py`) sends one update: the file's identity keys, the stored
chart values with the file's keys over them, and the file's keys as
`managed_fields` (`fields.claimed_body`). The platform releases only when the
running app would change. Other project commands warn, without failing, when
the file holds changes the deployment lacks.

Spec: [cli-init](../openspec/changes/deployment-identity-and-project-file/specs/cli-init/spec.md),
[cli-link](../openspec/changes/deployment-identity-and-project-file/specs/cli-link/spec.md),
[cli-apply](../openspec/changes/deployment-identity-and-project-file/specs/cli-apply/spec.md)

## Deleting a deployment

`delete` is the only destructive thing this client does, and it addresses the
deployment recorded in `.freepod.json` and nothing else. A command that could
name an arbitrary deployment would be one whose worst typo is unrecoverable,
and the project file is the only place the client knows a deployment by anyway.

Spec: [cli-delete](../openspec/specs/cli-delete/spec.md) · Rationale:
[add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

Four things about it are deliberate:

- **Nothing is deleted without an answer.** `--yes` is the only way to confirm
  in advance; without a terminal and without it, the command refuses rather
  than proceeding. An unattended run that deletes because nobody was there to
  object is the one behavior this must not have. `--quiet` silences the
  preamble, which is why the question itself names the deployment.
- **A decline is not a failure.** It returns 0 and says nothing was deleted.
  The user was asked and answered.
- **The teardown is followed to gone by default.** `DELETE` answers 204 and
  moves the deployment to `deleting`; the reconciler uninstalls the release and
  removes the namespace afterwards, and the **hostname stays claimed until that
  lands**. A `delete` that returned early would collide with itself on the next
  `deploy`. `--no-wait` opts out and says so.
- **The pointer is cleared the moment the platform accepts the deletion**, not
  once the teardown finishes. From that instant the deployment can never serve
  this project again — an update is refused for anything outside `ready`/`error`
  — so keeping the pointer would only make the next `deploy` fail on something
  the user already asked to be rid of. The user values stay: the hostname is
  intent, and re-deploying should re-claim the same name.

Three answers mean "already gone", and all three end the same way — the stale
pointer is cleared and nothing is deleted twice: a **404 on the read** (which
is what a fully torn-down deployment gives; the platform stops serving the
record rather than returning `deleted`), a read that comes back `deleting` or
`deleted`, and a **404 on the `DELETE`** itself.

A failed teardown lands in `error` with `last_error` set, exactly as a failed
rollout does, so the wait reads that as the failure it is instead of waiting
out the timeout reporting "still deleting". The 409 is the same
`DeploymentInProgressException` a release can hit, so it is read through
`deploy.describe_conflict` rather than a second copy of the same mapping.

## The build history

`builds` lists what `GET /api/users/{uid}/deployments/{id}/builds` answers
for the project's recorded deployment: **the project's** builds, and no others.
It refuses outside a project, before a first deploy, and for a project that
belongs to another environment than the one targeted. A deleted deployment's
builds are still listed.

Spec: [cli-build-history](../openspec/specs/cli-build-history/spec.md) ·
Rationale: [releases-api-and-nested-builds](../openspec/changes/archive/2026-08-22-releases-api-and-nested-builds/design.md)

The build whose image the deployment is running is flagged `*`. A deployment
that is deleted, never applied, or runs none of the listed images yields no
mark rather than a failure. The mark is a convenience; the listing is the
result.

Details worth keeping:

- **`--limit` is a display bound, not a query one.** The endpoint has no
  pagination and returns everything; the note about what was hidden goes to
  stderr.
- **Timestamps arrive naive and are UTC by construction**, so a missing offset
  is read as UTC and rendered in the reader's own zone. Reading it as local
  would misreport every duration by the reader's offset. `Z` is handled by
  hand: `fromisoformat` only learned it in 3.11 and 3.9 is the floor.
- **Duration is measured from `started_at`**, not `created_at`. The wait for a
  worker is queueing, and counting it would report a five-second build as a
  five-minute one whenever the queue was busy.
- **Digests are abbreviated to twelve characters** with the truncation marked.
  A full reference is 75 characters of which 64 are a digest, which would make
  that column wider than every other one together. `--verbose` prints it whole.

The last four apply to `releases` too, and live in `table.py` so that both
commands share one implementation rather than two that drift.

`builds log` resolves its argument against that same listing — a full ID, or
a prefix matching exactly one build, the newest when omitted — and reads the
log endpoint `deploy` follows: one ranged read from offset 0 without `-f`,
`follow_build` with it, writing to stdout because there the log is the
result. The build's outcome sets the exit code only when the command waited
for it (`-f`), as `deploy` does; printing a failed build's stored log exits 0.

## The release history

`releases` is the other listing, and the one place the two differ is scope. The
command requires a project that records a deployment, and refuses — naming the
fix — when there is none, rather than printing an empty table: an empty table
would read as "this deployment has never rolled out", which is a different and
untrue statement. A project pointing at another environment is refused the same
way `delete` refuses it, and for the same reason: reading the wrong environment
would report another deployment's history as this one's.

Spec: [cli-releases](../openspec/specs/cli-releases/spec.md) · Rationale:
[releases-api-and-nested-builds](../openspec/changes/archive/2026-08-22-releases-api-and-nested-builds/design.md)

- **The mark comes from the deployment, not from the listing.** The row flagged
  `*` is the one the deployment reports as `applied_release`. Never
  `desired_release`, and never the top row: after a failed rollout the newest
  release is not the one serving traffic, and marking it would say a failed
  release was live.
- **Releases are addressed by number.** The platform orders by it, presents it,
  and accepts it in `GET .../releases/{number}`. The `uuid4` is what gets
  stamped onto pods and never appears in a URL.
- **The image comes from the build inlined on each row**, so the table costs one
  request rather than one per row. A release naming no build shows `-` and is
  still listed — most products build nothing.
- **Every outcome is listed**, including `queued`, `abandoned` and `failed`.
  A failed release's recorded error goes to stderr, per row, so the table's
  columns stay aligned and a redirected listing still carries only rows.

## Vars

`freepod var` is the client half of the platform's runtime configuration. The
resource is `/api/users/{u}/deployments/{d}/vars/runtime` — the phase is a path
segment because it is part of a var's identity, not a filter.

Spec: [cli-vars](../openspec/specs/cli-vars/spec.md) · Rationale:
[deployment-vars](../openspec/changes/archive/2026-08-24-deployment-vars/design.md)

- **A secret is write-only, and the client never pretends otherwise.** The
  platform returns a sensitive var with **no `value` key at all** — not a mask,
  not a null. `var list` renders `<hidden>`, `var get` refuses rather than
  printing something that could be mistaken for the value, and no flag reveals
  it. The client cannot show what it was never sent.
- **That omission is what makes `--json` round-trippable.** An entry with no
  `value` means "leave this one unchanged", so
  `freepod var list --json | freepod var set -f -` deletes nothing and alters
  nothing. `load_entries` keeps only `value` and `sensitive` from each entry;
  `updated_at`/`updated_by` are the platform's and are dropped rather than
  echoed back.
- **Setting applies by default, because a recorded var that is not running is
  a trap.** `var set` writes and then rolls, which is Fly's ergonomics and what
  someone arriving from Heroku expects. `--stage` records without rolling.
  Several vars in one invocation produce **one** rollout: the write is a single
  `PATCH` and the release follows it.
- **A deployment mid-rollout is refused, not waited on.** The vars are already
  recorded by then, so waiting would hold the terminal for a rollout the caller
  did not ask for. The error names `--stage` and `freepod apply`.
- **`--secret` defers to the schema.** Where the product's template declares the
  property, the platform decides its sensitivity and rejects a caller that
  contradicts it — so the client drops the flag and says why, rather than
  sending a request it knows will 400.
- **A bare `KEY` prompts without echo**, which is the point: a secret passed as
  `KEY=VALUE` is in the shell history forever. Off a terminal it is a usage
  error rather than an empty value.

### Rolling out staged vars

Vars take effect on the next release, and staged vars alone do not make an
update release. `var set` and `apply` roll them out by naming the build the
deployment runs, which releases and keeps its image. A deployment that runs no
build yet has nothing to roll; its vars take effect with the first deploy.

## The project file

`.freepod.json`, written by `init` or `link`, meant to be committed:

```json
{
  "$schema": "https://freepod.eu/api/products/custom/project-schema",
  "version": 2,
  "deployment": "40bd8dea-54f3-430d-8ee0-f1689f9629cb",
  "name": "My app",
  "auth": {"enabled": true}
}
```

Every key other than `$schema`, `version`, `env` and `deployment` is a field the
file manages: `name`, `description`, `icon` (a path to an image), or a chart
property. It holds **intent** and nothing a deploy produces: a file holding
`image` is refused, because it is a build output. An unlinked project has no
`deployment` key; a null one is refused. A format 1 file is migrated and saved on first
read (`project.py`).

Spec: [cli-project-file](../openspec/changes/deployment-identity-and-project-file/specs/cli-project-file/spec.md)

`env` is written only for a non-default environment; absent means `prod`.
An existing `"env": "prod"` is read and preserved as is. `env` is both a record
and an instruction: it says which environment the recorded deployment lives on,
and it is the environment every command run from this directory targets unless
`--env` says otherwise. It travels with the pointer in the same write. A command
that targets another environment is refused only when the recorded pointer would
be stranded by it: `deploy` and `apply` name `freepod init --force` on the other
environment, and `delete` and `log` name the environment the deployment lives on.

`deploy` prompts for a required value the deployment lacks and sends it with the
release, rather than sending the user back to `init`. `init --force` names the
deployment it leaves running.

Required values come from the product template's `values_schema_json`, walked at
runtime, so a newly required property appears without a client release. Today
`required` is exactly `["hostname"]`. The hostname property is recognized by
`"title": "hostname"`, case-insensitively — the same rule the platform and the
UI use. A bare label is completed with the platform's first wildcard domain; a
value containing a dot is taken as already qualified, since it may be a custom
domain served via CNAME or A/AAAA records.

## Packing

File selection follows a fixed precedence, last match wins: hard excludes
(`.git/`, never overridable), the built-in defaults, the project's `.gitignore`
(layered per directory, disable with `--no-gitignore`), then `.freepodignore`
applied last so its negations outrank everything except the hard excludes. The
built-in defaults are the only copy of this list: `node_modules/`, `.venv/`,
`venv/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `target/`, `dist/`,
`build/`, `.DS_Store`, `*.swp`, `.env.local`, `.env.*.local`. A plain `.env` is
deliberately **not** excluded (design D11).

Spec: [cli-project-archive](../openspec/specs/cli-project-archive/spec.md) ·
Rationale: [add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

Matching is `pathspec`; the walk is ours, and it owns the two things `pathspec`
does not do: per-directory layering, and **pruning**. Pruning is not merely an
optimization — `pathspec` and git genuinely disagree about `node_modules/`
followed by `!node_modules/keep.txt`, where git reports `keep.txt` as ignored
and `GitIgnoreSpec.match_file()` re-includes it. Pruning yields git's answer,
which is the one a user can hold in their head, and it is what keeps a 480 MB
`node_modules` from ever being enumerated.

Pruning is also why a negation must **name the path** it re-includes:

```gitignore
!keep.txt                      # ✗ does nothing
!node_modules/keep.txt         # ✓ re-includes exactly that file
!node_modules/deep/keep.txt    # ✓ works at any depth — name the path
```

An unanchored `!keep.txt` never reaches inside a default-excluded directory,
because the directory is pruned before anything under it is considered, and
nothing tells the walk that a file called `keep.txt` might be worth descending
for. `**` does not substitute for naming the path, because the literal prefix is
what lets the walk decide to descend and `**` ends it:

```gitignore
!node_modules/**/keep.txt      # re-includes node_modules/keep.txt only
                               # — NOT node_modules/deep/keep.txt
```

`tests/test_archive.py` pins this, including a parametrized case asserting that
an unanchored negation does *not* force traversal. That test is intentional and
carries the reason in its docstring: honoring a depth-independent negation would
mean descending into every default-excluded tree on every pack — the stat storm
the defaults exist to avoid, reintroduced by a single `!*.md`.

Excluding a directory **yourself** is stricter than the built-in default, and
matches git exactly: nothing under it can be re-included. Exclude the contents
instead if an exception is needed:

```gitignore
node_modules/                  # your own exclusion — a hard wall
!node_modules/keep.txt         # ✗ ignored, exactly as git would

node_modules/*                 # exclude the contents instead
!node_modules/keep.txt         # ✓ now this works
```

The archive spools in memory up to 32 MiB and to disk beyond it. The client
enforces exactly one limit of its own — the packed size — and learns it from the
upload slot's `max_bytes` at runtime. The entry-count and uncompressed ceilings
live in the builder's environment (`CAELUS_ARCHIVE_MAX_ENTRIES`,
`CAELUS_EXTRACTED_MAX_BYTES`), are never reported to a client, and are reported
in the build log when hit.

## Builds

Three phases (designs D9, D12, D13):

1. **Mint an upload slot** — `POST /api/artifacts`, *after* the archive is
   packed. A slot lives 900s and 100 MiB over a domestic uplink can outlive
   that. Minting persists nothing, so an unused slot costs nothing.
2. **Submit the archive** — a presigned form POST straight to the object store,
   every field verbatim and in order with the file part last. The store is a
   different host with a different credential model, so it is reached with a
   plain `httpx.Client`, not `ApiClient` — no bearer token, and none of the
   401/403 contract, which describes the platform's edge. A `403` means an
   expired slot or a policy violation: mint one fresh slot and submit once more.
3. **Create and follow the build** — `POST
   /api/users/{uid}/deployments/{id}/builds` with the artifact id alone, then
   read the log by byte range until `X-Build-Status` is terminal.
   A **200** rather than 201 means the platform handed back a build already
   queued or running for this artifact instead of creating a second one, which
   is what makes re-running a deploy safe; the client says so rather than
   silently following.

`_ProgressReader.seek`/`tell` are load-bearing, not conveniences: `httpx` uses
`seek` to rewind the field before rendering it, and seek/tell to size the body
so the request carries a `Content-Length` for the policy's
`content-length-range` condition. Drop them and a retry becomes a zero-byte
upload that the policy's lower bound refuses — reported as "the fresh slot was
rejected too", blaming the platform for a client bug. `fileno` is deliberately
*not* exposed, so an archive that spilled to disk and one that did not are sized
by the same code path.

The log offset advances by **bytes read**, never by a decoded length: a chunk
boundary can fall inside a multi-byte character. Tenant build output is stored
faithfully by the platform, control characters and all, so it is written to the
stream as bytes and never decoded here. `image` is null until the build
succeeds, so it is read from the build record afterwards rather than from the
creation response.

Spec: [cli-build-submission](../openspec/specs/cli-build-submission/spec.md),
[cli-project-archive](../openspec/specs/cli-project-archive/spec.md) · Rationale:
[add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

## Terms of Service

The platform refuses to create a deployment for an account that has never
accepted the terms: `POST /api/users/{id}/deployments` answers **400** with
`Terms of Service must be accepted before deploying`. That refusal would arrive
after the archive was packed, uploaded, and built, so the client settles it in
preflight instead.

Spec: [cli-terms-acceptance](../openspec/specs/cli-terms-acceptance/spec.md) ·
Rationale: [add-freepod-cli](../openspec/changes/archive/2026-08-15-add-freepod-cli/design.md)

Two things stay separate because they need different knowledge: the **gate** is
`tos_accepted_version is not None` — the platform requires *some* acceptance,
not the current one — while **recording** an acceptance requires submitting the
exact current version, which the client reads from the same document and never
carries its own copy of. A stale copy would 409 every user of that client until
they upgraded, locking them out of deploying entirely.

Only a create is gated; an update is not, so the client asks only when it is
about to create a deployment rather than nagging on every deploy. `login` offers
the terms when they are outstanding but never requires them — it is also how a
headless box gets a credential, and how someone who only wants `whoami` gets
one. A decline is recorded nowhere.

There is **no flag that accepts on the user's behalf.** A deploy with no
terminal to ask on fails rather than proceeding unaccepted, in CI as anywhere
else.

## SSH keys

`freepod key add|list|rm` manages the account's SSH public keys. The commands
are thin; the part worth understanding is the **local record**, which exists
because the edge answers every offered key with "partial success" — a client
that offers several exhausts the server's `MaxAuthTries` — and registration is
the one moment the client holds both halves of a pair, so it is where the link
between a registered public key and a local file is established rather than
guessed later.

Spec: [cli-ssh-keys](../openspec/specs/cli-ssh-keys/spec.md) · Rationale:
[account-ssh-keys](../openspec/changes/archive/2026-08-28-account-ssh-keys/design.md)

### The record

`${XDG_CONFIG_HOME:-~/.config}/freepod/keys.json`, mode 0600, written
atomically, beside the token cache and **keyed by environment** exactly as the
token cache is. An account on dev is not the account on prod, so a key
registered against one must never be offered as this machine's key for the
other.

It holds a fingerprint and a path. **No key material** — so it is not a secret,
and losing it is recoverable.

### Recovery

When the record is missing or stale — a new machine, a cleared config
directory, a key registered through the web UI — `resolve_local_key` computes
the fingerprint of each candidate **public** key file and looks for one the
account has registered.

Public files, never private ones. That is not incidental: a key held in an
agent or on a hardware token has no private file at all, and `ssh -i <public
key>` with `IdentitiesOnly=yes` is the documented way to select such an
identity. Operating on `.pub` files is what keeps those keys working.

Exactly one match is adopted and recorded. None reports that fact and names
`freepod key add`. Among several, the client's **own generated key wins** if it
is one of them: every registered key authenticates equally, because the edge
resolves a connection against the whole account, so that tie has an answer
rather than a question. A tie among the user's own keys is still theirs to
settle, and `freepod key add <path>` settles it — naming a key the account
already holds rebinds the record instead of failing on the duplicate.

`select_local_key` is the half that returns `None` rather than raising, so
`key list` can mark what this machine can offer without a listing that fails.

Candidates are the client's own generated key first, then `~/.ssh/*.pub`.
`ssh_dir()` resolves per call rather than at import, like `config_dir()`;
binding it at import would freeze whatever `HOME` happened to be then.

### The generated key

`freepod key add` with no argument generates an ECDSA P-384 key (`id_ecdsa`)
**in the client's own config directory**, not in `~/.ssh`, at mode 0600, with
no passphrase. Clients up to 0.32.0 generated Ed25519 (`id_ed25519`) there;
that key is still recognized as the client's own and offered until the user
runs `freepod key add`, which then generates the P-384 key and names the old
one for `freepod key rm` without revoking it. Spec:
[cli-ssh-keys](../openspec/specs/cli-ssh-keys/spec.md).

Generated by shelling out to `ssh-keygen` rather than by a crypto library: the
client ships `click`, `httpx` and `pathspec` only, `ssh-keygen` is already
present wherever these keys get used, and it writes exactly the on-disk format
OpenSSH expects. If it is missing, the error says so and points at `freepod key
add <path>`.

No passphrase is deliberate: a prompt on every command that opens a connection
is hostile to a tool meant to be scriptable. The mitigation is that the key is
per machine and independently revocable. A user who wants a passphrase or a
hardware token registers their own key, and that path is first-class.

Staying out of `~/.ssh` keeps the client from writing into a directory the user
curates.

### Fingerprints in URLs

`remove_key` percent-encodes the fingerprint. It is unpadded base64, so about
half of all fingerprints contain a `/`, and interpolating one raw produces a
URL that addresses nothing.

## `freepod db status`

### Resolving the deployment

`db status` resolves the deployment the same way `delete`, `releases` and
`log` do: from the project file, through `_project_deployment`, refusing
in the same places that can be wrong (no project file, a project pointing
at another environment, no deployment recorded). The command does not
accept a deployment on the command line, on the same grounds as those —
the project file is the only place the client knows a deployment by, and
a positional argument that could name any deployment would be one whose
worst typo is unrecoverable.

### The password is masked, and that is not a disclosure rule

The default output masks the password; `--show-password` prints it.

A bare `--json` is not offered, because the command has no result that a
pipe must carry — everything it prints is human-facing. The reachability
statement is a diagnostic, not part of the result, and goes to stderr under
the client's ordinary stream discipline; `--quiet` silences it.

### No address, and no connection URL

`db status` prints the database name, role, password, usage, allowance,
measurement time and state. It prints **no host, no port, and no
`postgresql://` URL**, and offers **no flag that prints one**. The pooler
is reachable only from inside the cluster, so a host here would point at
an address that does not connect from this machine, and a URL composed
around it would look exactly like the input to `psql` and be one for
nobody holding it.

The client that genuinely needs a URL is `db proxy`, and it cannot use a
server-composed one either — its whole job is to replace the host and
port with its own local ones, so it assembles the URL itself whatever the
endpoint returns. The encode-correctly requirement is real, and moves to
the forwarding change with the command that needs it. There is then
exactly one connection URL in the product, on the one command that makes
it work, rather than two that differ.

### Absence is not a failure

A product that offers no relational storage answers with the platform's
`relational_storage_unavailable` 404. The client reads that code on the
404 and treats the deployment as having no database, which is an answer
rather than a failure of the command or of the platform. A 404 without
that code (missing, not-yours, deleted) is raised as a `FreepodError`, on
the same grounds as any other read of a deployment that does not exist.

### State is reported in the owner's terms

`readonly` is reported with its consequence (writes rejected), `blocked`
with its consequence (the application cannot connect), and a never-measured
database is reported as "not yet measured" rather than zero. A tenant
reaching for this command is often doing so because writes started
failing, and the state name on its own answers nothing — the wording
requirement is what makes the answer useful.

Spec: [cli-database-status](../openspec/specs/cli-database-status/spec.md) ·
Rationale: [database-connection-details](../openspec/changes/archive/2026-08-29-database-connection-details/design.md)

## SSH access: `shell`, `cp`, `db shell`, and `db proxy`

The four commands reach the deployment over the platform's SSH edge. They share
one connection assembly — `_connection_setup` in `cli.py`, backed by `ssh.py` —
that resolves the deployment (refusing the states with no container to connect
to), the database when the command needs one, the verified edge, and the one
key to offer. `shell` opens a session in the application container, `cp` copies
files either way, `db shell` opens `psql` server-side, and `db proxy` forwards a
local port to the database and prints a URL for the local end. The client drives
the system `ssh` and `sftp`; it implements no SSH and no transfer protocol of
its own.

Spec: [cli-ssh-access](../openspec/specs/cli-ssh-access/spec.md) ·
Rationale: [cli-ssh-access](../openspec/changes/archive/2026-09-02-cli-ssh-access/design.md)

### `cp` drives `sftp`, and the marker is a prefix

The transfer is `sftp`'s, driven by a one-line batch script on its stdin rather
than by arguments — which is what keeps a path holding a space or a glob
character out of argv parsing. `-r` is always passed and never asked for: the
protocol recurses and a single file is unaffected. `-p` is not, because it would
preserve timestamps as well as modes and only modes are promised.

Which side is the deployment's is decided by a **prefix**: a leading `:`, or the
project's own deployment name and one. A prefix rule is what lets a local file
called `notes:draft.txt` stay local, which `scp`'s "colon before the first
slash" cannot manage. A path naming some *other* deployment matches neither, so
it is refused as unmarked — with a message naming what it saw, because silently
copying to this project's deployment instead would be the worst outcome.

sftp's stdout is discarded and its stderr is the user's. In batch mode stdout is
the script echoed back and a line per directory entered — this command's own
plumbing — while every failure it can report arrives on stderr.

### The known-hosts store

The client keeps its own `known_hosts` at
`${XDG_CONFIG_HOME:-~/.config}/freepod/known_hosts`, mode 0600, beside the
token cache — **never the user's `~/.ssh/known_hosts`**. A mismatch must be
this client's failure to report, not a modification of a file the user curates,
and a user who keeps their own entry for the edge should not have it silently
overridden.

The file holds one line per environment's edge, keyed by `host:port` (port-
qualified unless the port is 22). Each environment's edge is a different
endpoint, so the file accumulates one entry per environment as you use them;
`pin_edge` upserts the line for the endpoint it is pinning and leaves the rest
alone. The line is the value the platform published on `GET /api/ssh`, so a
later `StrictHostKeyChecking=yes` connection accepts the real edge and refuses
anything else. An environment that has not published a key is refused as
"cannot verify" — never treated as permission to trust on first use.

### One identity, always

`build_args` offers exactly one key: `-o IdentitiesOnly=yes -i <path>`. The
edge answers *every* offered key with a partial success, so a client that
offers several — which a populated agent does by default — exhausts the
server's authentication budget and is refused before it reaches the right key.
The reason sits beside the flag in the code, because the flag looks like
belt-and-braces until the day someone removes it as redundant.

### The forward address is passed through, never reconstructed

`db proxy`'s `-L` destination is the address the database endpoint reports,
byte-for-byte: `{host}:{port}`. The allowlist at the far end (`PermitOpen`)
matches the destination as the client wrote it and resolves it afterwards, so
a client that "helpfully" resolves, normalises, or shortens the address
produces a refusal that reads like an authorization failure. Passing the
platform's string through unchanged makes the chart's rendered allowlist and
the client's `-L` argument the same fact with two readers — nothing is
duplicated, so nothing has to be kept in agreement.

## `freepod bucket`

Spec: [cli-bucket-status](../openspec/specs/cli-bucket-status/spec.md),
[cli-bucket-objects](../openspec/specs/cli-bucket-objects/spec.md). Unlike `db`,
nothing goes through the pod: the bucket's S3 endpoint is public, so the client
fetches the owner's credentials from `/bucket?usage=false` on every run and
talks to the store directly. They stay in memory. A cache on disk would put a
live read/write key beside the session tokens to save one request per command.

### Paths

A leading `:` marks the bucket's side, and a `/` after it is dropped: `:`,
`:/`, `:a` and `:/a` name the root, the root, and `a` twice. Garage stores a
key written with a leading slash without it, so nothing is lost. `ls`, `rm`,
`cat` and `link` only ever act on the bucket, so the colon is optional there.
`cp` and `mv` need at least one side marked.

Without a trailing `/`, a path names the object with that exact key if there is
one (`HeadObject`), and otherwise the prefix `path/` if it holds anything. A
trailing `/` always names the prefix. Destinations are never looked up:
`cp f :name` writes the key `name`, and `cp f :name/` writes `name/f`.

`cp` and `mv` recurse without a flag, like `freepod cp`. `rm` alone needs `-r`
for a prefix: it is the one command nothing can undo. Every argument is resolved
before anything is deleted, so a refusal deletes nothing.

### Keys become local paths

Keys are whatever the tenant's app wrote, and Garage stores `../../x`
verbatim. `objects.local_path` drops empty and `.` segments, resolves `..`,
and refuses a result that still leaves the destination, checking with
`realpath` so a symlink already inside it cannot carry a key out. Two keys that
land on one path (`a//b`, `a/b`) and a file/folder clash (`a`, `a/b`) are
caught as they happen, not by listing everything first, because a large tree
should start transferring at once. Each refused key is reported, the rest
still copy, and the run exits 1.

### The S3 client

Signing follows SigV4 exactly, and `test_s3.py` pins AWS's own worked
examples. Two things about the wire form are easy to break:

- **Dot segments.** httpx removes `.` and `..` from a URL path, so `a/../b`
  would be sent as `b`. `s3._encode_key` sends them as `%2E`. Garage decodes the
  path before building the canonical request, so the signature is computed over
  the *decoded* path (`Bucket.canonical_path`), not over what was sent.
- **The query** is put on the URL in its canonical form rather than passed as
  `params=`, so what is sent is what was signed.

Every body is signed with its SHA-256, so Garage refuses one that changed in
transit. Files up to 8 MiB go up in one `PutObject`. Larger ones go up as a
multipart upload with 8 MiB parts, grown only past 10,000 parts. 8 MiB fits
under the edge's 60-second read timeout down to about 1.1 Mbit/s. Each request
is retried once on a transport error or 5xx, except the ones that create or
complete an upload. A failed or interrupted upload is aborted before the
command exits. A download goes to a temporary file beside its destination,
checked against `Content-Length` (and the MD5, for a single-part ETag), and is
renamed into place only when complete.

`objects.Pool` keeps two thread pools of four, one for items and one for parts
of large files, so an item waiting on its parts can never starve them. The item
iterator is consumed lazily, so a listing feeds transfers as it arrives. Ctrl-C
sets a flag every worker checks between chunks.

Garage differs from S3 in ways the client absorbs:

- `DeleteObjects` reports an already-absent key as an error. It is dropped.
- A skewed clock is refused as "Date is too old", and only beyond about a day.
- A single `CopyObject` above 5 GiB is accepted. The client still copies in
  parts above it, which is S3's rule.

## The agent skill

`freepod skill install` writes `assets/SKILL.md` into the skills directory of
every supported coding agent it finds on the machine. `freepod skill show`
writes the same text to stdout for a runtime that keeps such files elsewhere.

`SKILL.md` with YAML frontmatter is a **cross-agent format** — Claude Code,
Codex, OpenCode, Amp, Gemini and Qwen Code all read the same document — so there
is one skill and `skill.py` is little more than a table of destinations:

| Agent       | Detected by            | User skills                    | `--project`       |
|-------------|------------------------|--------------------------------|-------------------|
| Claude Code | `~/.claude`            | `~/.claude/skills`             | `.claude/skills`  |
| Codex       | `~/.codex`             | `~/.codex/skills`              | `.codex/skills`   |
| OpenCode    | `~/.config/opencode`   | `~/.config/opencode/skills`    | `.opencode/skills`|
| Amp         | `~/.config/amp`        | `~/.config/agents/skills`      | `.agents/skills`  |
| Gemini CLI  | `~/.gemini`            | `~/.gemini/skills`             | `.gemini/skills`  |
| Qwen Code   | `~/.qwen`              | `~/.qwen/skills`               | `.qwen/skills`    |

`CLAUDE_CONFIG_DIR` and `CODEX_HOME` override their rows; `XDG_CONFIG_HOME`
moves the two under `~/.config`. **Amp is the row where detection and
destination differ**: its own directory is what says Amp is installed, but it
reads user-level skills from `~/.config/agents/skills`.

Detection is the *configuration* directory rather than the skills directory, so
an agent the user has run but never given a skill to still counts. Selecting
nothing installs for what is detected; `--agent` and `--all` override that, and
`--dest` bypasses the table for an agent that is not listed — which is the
escape hatch that keeps a user from being blocked on a release when one of
these conventions moves. Two agents resolving to one directory are written once
and reported once.

**These paths are external conventions this package does not control**, and
they are young enough to still be moving — `.agents/skills/` is visibly
emerging as a shared location, and several agents already read each other's.
`test_skill.py` therefore asserts the *shape* — one directory per agent,
`<dir>/<name>/SKILL.md`, detection by configuration directory — and pins only
the strings confirmed against a real installation of that agent.

**There is no `--force`, and an existing skill is replaced without asking.**
The path belongs to this client, the file is generated rather than authored,
and `pip install --upgrade freepod && freepod skill install` only means
something if a newer skill can supersede an older one unattended. An unchanged
file is reported rather than rewritten so a re-run stays quiet.

### Keeping it installed without being asked

A wheel has no post-install hook and Homebrew's sandbox keeps `post_install`
out of the home directory, so the install step cannot place the skill. The
client does it instead: a result callback on the root group runs
`skill.sync()` after every command that succeeds, except `skill` itself.
Running after the subcommand rather than in the group callback is what keeps
`freepod deploy --help` from writing files (the group callback runs before the
subcommand parses its arguments). The one-line notice goes to stderr through
`say`, so `--quiet` silences it and stdout stays the command's result.

`~/.config/freepod/skill.json` records every user-level destination the client
has written, by `sync` or by `skill install` (including `--dest`, excluding
`--project`). It is what makes the behaviour polite:

- a recorded copy that differs from the packaged skill is replaced;
- a recorded copy that is gone stays gone, because the user deleted it;
- a detected agent with no recorded destination gets the skill, which is how
  an agent installed later is picked up.

`skill install` ignores the record and writes wherever it is pointed. A
destination that cannot be written is skipped and not recorded, so the next
command retries it. `FREEPOD_NO_SKILL=1` turns the whole thing off.

### Why it ships as package data

The skill documents a contract — `$PORT`, no disk, no user environment
variables, S3 for state, `.freepodignore` precedence — and an agent acting on a
stale copy of that contract is worse off than an agent with none, because it
will act confidently on something untrue. Shipping it inside the wheel makes
the instructions and the client one artifact with one version, so
`pip install --upgrade freepod` is the entire update path: the next command
replaces the installed copies. A file in this repository that users copy is stale the moment the next
release changes anything.

**What belongs in it.** Only what an agent cannot discover from `--help` and
would otherwise get wrong. The bar is a wasted build cycle: the bucket name
lives in `S3_BUCKET`, which is not an `AWS_*` variable and which no SDK
supplies on its own; `init` prompts, so it needs `printf 'name\n' |` to run
unattended; there are no runtime logs, so local verification is not optional.
Everything already in `README.md` stays out of it.

`test_skill.py` pins those facts by substring. It is a coarse test and
deliberately so — the point is that an edit which drops one of them fails
loudly rather than quietly shipping instructions that no longer say the thing
that makes them worth reading.

Nothing in the file is specific to any one agent — the destination is the only
thing that varies. The `description` in the frontmatter is what every one of
them matches against a user's request, which is why it enumerates the phrasings
that should select it and why a test asserts it stays on one line: wrapped, it
truncates.

## Update notice

Nothing a user installs with keeps the client current on its own (`brew`,
`uv tool`, `pipx` and `mise` all wait for an explicit upgrade), so the client
looks for itself. The same result callback that syncs the skill calls
`update.check()`, which asks for the latest release at most once a day and
prints one line to stderr when it is newer:

    freepod 0.20.1 available (you have 0.19.0): uv tool upgrade freepod

**It asks the repository the install upgrades from.** The Homebrew tap is
published after PyPI, minutes later when the release goes to plan, so a brew
user is checked against the formula in `erikvanzijst/homebrew-tap` and everyone
else against PyPI's JSON API. Telling a brew user about a PyPI release would send them to a
`brew upgrade` that does nothing. `detect_install` reads the installer from
`sys.prefix`: a `Cellar` path is Homebrew, a `mise` path is mise (checked first,
because its `pipx:` backend installs through uv or pipx), then the
`uv-receipt.toml` and `pipx_metadata.json` markers, and plain pip otherwise.

**It stays out of the way.** The attempt is recorded in
`~/.config/freepod/update.json` before the request goes out, so an offline
machine pays the 2-second timeout once a day, not per command, and a failed
check is silent. It runs only at a terminal and not under `--quiet`, so scripts
and CI never make the request. `FREEPOD_NO_UPDATE_CHECK=1` turns it off; the
notice itself does not advertise that, to stay one line.

**It never upgrades itself.** Windows will not let a running `freepod.exe`
replace itself, and a package manager's install is that manager's to change.

## Reading logs

`freepod log` streams a deployment's application output from
`GET /api/users/{id}/deployments/{id}/log`. The transport is **Server-Sent
Events** — a line format, not a protocol, so `httpx.iter_lines()` parses it and
the package gains no dependency. A WebSocket would have needed one (`httpx` has
none) and bought a return channel nothing would use.

Spec: [cli-log](../openspec/specs/cli-log/spec.md) · Rationale:
[add-deployment-logs](../openspec/changes/archive/2026-08-18-add-deployment-logs/design.md)

**Output goes to stdout, narration to stderr** — the opposite of `deploy`, and
the reason is which of the two is the *result*. `deploy` narrates its progress
towards an address, so the address is stdout. Here the lines are what the user
asked for, so they must survive `freepod log > app.log` and a pipe into `grep`,
and anything the client says about itself must not.

### The cursor

Every event carries the nanosecond timestamp the platform recorded, and that
same field is both what `--timestamps` renders and what a reconnect resumes
from. There is deliberately no separate cursor token: two representations of
one fact drift apart, and the client parses the timestamp anyway in order to
show it.

Resumption is **inclusive** — the client hands back the last timestamp it saw,
not one nanosecond later. Every undelivered line is at or after that instant,
so an inclusive resume cannot leave a gap; its only cost is that a line sharing
the boundary nanosecond may arrive twice. That trade is deliberate and must not
be reversed: a duplicated line is cosmetic, a missing one is the one being
looked for. **The client does not deduplicate**, because suppressing a line to
avoid a repeat risks discarding one that was genuinely new.

> **Parse the timestamp with `int`, never `float`.** A nanosecond value is
> ~1.76e18 against a double's exact-integer ceiling of ~9.01e15, so any float
> round trip silently corrupts both the rendered time and the resume point.
> `tests/test_logs.py` round-trips a real value for exactly this reason.

### Silence, and how a stream ends

`DEFAULT_HTTP_TIMEOUT` (30s) is **not** applied to a followed stream. httpx
applies a read timeout per read, so it would disconnect any application quiet
for longer than an ordinary request should take — which is most of them, most
of the time, and is not a fault. `LOG_STREAM_READ_TIMEOUT` bounds the
*platform's* silence instead: the endpoint emits a keepalive comment on a fixed
interval whether or not the application says anything, so keepalives stopping
is the disconnection signal. Raising the platform's keepalive above this value
would make a healthy stream look dead, so the two move together.

Keepalives are discarded without ever reaching the output — not as a blank
line, not as an empty event — so a quiet period leaves no trace in a redirect.

A followed stream can end three ways:

| Platform says          | Client does                                              |
|------------------------|----------------------------------------------------------|
| `end` reason `lifetime` | Reconnect silently. The platform caps how long one authorization keeps serving; the user asked to watch an application, not a connection. |
| `end`, any other reason | Return. The platform said it had finished, so that is an answer. |
| nothing                 | Treat as an interruption: back off, reconnect from the cursor, and **say so on stderr**. |

Reconnection is bounded, but **progress resets the budget**: a long follow that
drops every few hours and resumes cleanly each time is working, not failing,
and counting those cumulatively would eventually abandon a healthy stream. On
exhausting its attempts the client reports an interruption and says explicitly
that this implies nothing about the application, which may still be running.

### Build provenance

`deploy` sends `build_id` alongside the image it already sends. The platform
records it on the *release*, never on the deployment. Both halves travel
together out of `build_image`, because an image reference cannot identify a
build on its own: it is `{user_id}@{digest}`, digests are content-addressed, so
image → build is many-to-one. Returning only the image, as this once did, left
every release recording a null build.

## Testing

`uv run pytest`. Around 900 cases. Apart from one suite, none touch the network:
the API, the object store, and Keycloak are all reached through
`httpx.MockTransport`. `fake_s3.py` is an in-memory bucket shaped like Garage
for the `bucket` commands. The exception is `test_s3_garage.py`, which starts a
throwaway `dxflrs/garage` container (joining this container's network in a
devcontainer) to check signing, multipart and presigning against the real
store, and skips itself when Docker is not available.
Two autouse fixtures in `conftest.py` make that safe to rely on — `isolated_home`
points `HOME` and `XDG_CONFIG_HOME` at a temp directory (so no test passes
because a real credential happened to be lying around) and `no_sleep` patches
`time.sleep`, so every backoff and poll interval is instantaneous.

| File                                                                  | Pins                                                                        |
|-----------------------------------------------------------------------|-----------------------------------------------------------------------------|
| `test_surface.py`                                                     | Streams, `--quiet`, color, the exit-code table, timeout semantics.          |
| `test_package.py`                                                     | The package's shape: modules, console script, no `api/` import, deps.       |
| `test_archive.py`                                                     | Git parity, layering, pruning, negation anchoring, special files.           |
| `test_deploy.py`                                                      | Preflight ordering, plan selection, conflict readings, rollout waits.       |
| `test_auth.py`                                                        | Both flows, PKCE, `state`, polling, the cache.                              |
| `test_api.py`                                                         | The 401/403 contract, single refresh, retries.                              |
| `test_build.py`                                                       | Slot minting, upload retry, log ranging, re-attachment.                     |
| `test_delete.py`                                                      | Confirmation, the pointer's fate, already-gone reads, teardown waits.       |
| `test_builds.py`                                                      | Listing, the deployed-build marker, durations, and the table's layout.      |
| `test_tos.py`                                                         | Gate, prompt, recording, and the create-only rule.                          |
| `test_values.py`                                                      | Schema walking, constraint checks, hostname normalization.                  |
| `test_project.py` / `test_init.py` / `test_cli.py` / `test_config.py` | The file format, `init`'s refusals, command wiring, environment resolution. |

The suite imports out of `src/`, which structurally cannot catch a module
missing from the wheel, an undeclared dependency, or a broken console script.
That is what the `package` job in CI is for: it builds the wheel, installs it
into a clean 3.9 venv, and runs `freepod --version` and `--help` from *outside*
the checkout, where `cli/src` cannot satisfy the import.

## CI and releasing

`.github/workflows/cli-checks.yml` is the single definition of "the client is
good": the suite on 3.9 and 3.13 (`uv run --frozen`, so a lockfile that drifted
from `pyproject.toml` fails here rather than being silently re-resolved), plus
the clean-install `package` job, which uploads the distribution as the
`freepod-dist` artifact. `ci.yml` calls it on every push and pull request.

`.github/workflows/publish-cli.yml` calls the **same** gate again on a release
tag and publishes the very artifact that run built — were the release to
re-derive its own build, the thing proven and the thing uploaded would be equal
only by coincidence. It has no checkout step at all.

The version's home is `__version__` in `src/freepod/__init__.py`;
`pyproject.toml` reads it through Hatch and `--version` reports installed
metadata.

```bash
# 1. Bump __version__, commit.
# 2. Rehearse: run the "Publish CLI" workflow by hand → uploads to TestPyPI.
# 3. Ship:
git tag freepod-v0.2.0 && git push origin freepod-v0.2.0
```

The workflow runs on `freepod-v*` tags only. A tag push is a distinct event from
a branch push, so no merge to `master` publishes anything, whether or not it
touched `cli/`. A publish refuses any tag whose version disagrees with the built
wheel, and concurrent runs of the same ref serialize rather than race, because
an upload is not idempotent.

Uploads authenticate with PyPI Trusted Publishing (OIDC) through the `pypi` and
`testpypi` GitHub environments. There is no PyPI token in the repository.

After the upload, the `homebrew` job dispatches the tap's `brew release`
workflow with the tag's version, using the `HOMEBREW_TAP_DISPATCH_TOKEN`
secret (a fine-grained token with Actions: write on `erikvanzijst/homebrew-tap`
only). That workflow opens a `bump-freepod-<version>` PR, which the tap's own
CI bottles and merges. Homebrew's `brew bump` holds every PyPI release back for
a day, so the tap's daily autobump is only the fallback; the workflow can also
be run by hand from the tap's Actions tab.

**A version number is spent the moment it is uploaded.** PyPI refuses a
re-upload of a version even after you delete it, so a botched release is fixed
by bumping, never by replacing. That is what the TestPyPI rehearsal is for.

## Known wrinkles

- `USER_AGENT` in `config.py` is a second copy of the version, as above. It
  currently reads `freepod/0.1.0` while `__version__` is `0.1.1`.
- `cli-distribution` says build output streamed from the platform is a result
  and belongs on **stdout**; the implementation puts it on **stderr**, and
  `test_surface.py::test_the_build_log_goes_to_stderr` pins that. The
  implementation's reasoning is that `$(freepod deploy)` should not capture a
  few hundred lines of buildkit output with the address buried at the end. One
  of the two has to move; don't "fix" the code against the spec without settling
  which.
- `archive.py`'s module docstring and two docstrings in `test_archive.py` point
  at the README for the `node_modules/*` re-inclusion idiom. Since the README
  was rewritten for PyPI it documents the anchoring rule only; the full
  treatment is in § Packing above.
