# Hermes Agent — Freepod chart

A self-contained Helm chart for [Hermes Agent](https://github.com/NousResearch/hermes-agent),
Nous Research's self-hosted personal agent. It runs upstream's own image in its
own supervised mode, serves the gateway's Webapp behind Sign in with Freepod,
and keeps all of Hermes's state on one volume. Its only dependency is Freepod's
`ssh-sidecar` library chart.

## What it deploys

| Component | Object(s) |
|-----------|-----------|
| Hermes (gateway, Webapp, cron, chat-app adapters) | Deployment `<release>-app` (`Recreate`, + SSH sidecar, + `managed` init container), Service `<release>-app` `:80` → `9120` |
| State | PVC `data` (plan-sized) at `/opt/data`, Hermes's `HERMES_HOME` |
| Managed settings | ConfigMap `<release>-managed`, copied with a generated `.env` into a memory `emptyDir` mounted read-only at `/etc/hermes` |
| Ingress | `<release>-ingress` (per-deployment TLS via `caelus.ingress.tls`) |
| File access | Service `<release>-ssh` only (`ssh-sidecar`); session rooted at `volume:/data`, all of `/opt/data` |

The image is upstream's own `nousresearch/hermes-agent`, started with its own
entrypoint and `gateway run`. Its entrypoint makes s6-overlay PID 1 when it can,
which supervises the gateway, fixes `/opt/data`'s ownership and drops to the
`hermes` user (uid 10000). So the pod shares no process namespace and sets no
`runAsUser`: either would push the image onto its unsupervised fallback.

The catalog runs it under gVisor on the tenant node pool, like App Studio: the
agent runs any command and opens any site the model asks for. The sandbox's own
CPU and memory are added to the container's requests and limits
(`tenant-sandbox-runtime`).

The tenant's `timezone` (default `Europe/Amsterdam` in the catalog) becomes the
container's `TZ`. Hermes uses the local time for routines and the time it gives
the model, until its own `timezone` setting is set; that setting stays the
tenant's to change.

`/dev/shm` is a 512 MiB memory volume for Chromium (the browser tools), and
`/tmp` an `emptyDir` under gVisor, which otherwise keeps it in memory.

## Sign in with Freepod

Hermes refuses to serve its Webapp on a public address without a sign-in
provider, so the chart refuses to render unless the template sets
`auth.enabled: true` and `auth.protocol: oidc`, and the catalog leaves `auth` out
of the user schema. The template declares `/auth/callback`, Hermes's callback.

Hermes's bundled self-hosted OIDC provider does the sign-in, against the
platform's OpenID Provider. Its settings go through Hermes's
[managed scope](https://hermes-agent.nousresearch.com/docs/user-guide/managed-scope):
`/etc/hermes/config.yaml` and `/etc/hermes/.env` win over the tenant's own
`config.yaml`, `.env` and environment, for exactly the keys they pin, and
`hermes config set` refuses those keys. The chart pins:

- `webapp.enabled`, `webapp.host`, `webapp.port` and `webapp.public_url`
  (`https://<caelus.ingress.host>`), so the Webapp is served where the Ingress
  points and its callback matches the one the template declares;
- `dashboard.oauth.provider: self-hosted`;
- `dashboard.trusted_proxies`, the pod network Traefik runs on. With it, Hermes
  sees HTTPS and its session cookies are `__Host-` and `Secure`, which matters
  on the shared `freepod.app` site;
- in the `.env`, `HERMES_DASHBOARD_OIDC_ISSUER`, `_CLIENT_ID` and
  `_CLIENT_SECRET`, which the `managed` init container writes from the OIDC
  Secret on every start (`app-oidc-chart-contract`).

The mount is read-only, so neither the tenant nor the agent can change them. The
client secret is readable inside the container, as it must be for the gateway to
use it.

Access is `listed`: the provider admits only the owner and the deployment's
access list. Hermes has one owner, and everyone it admits acts as that owner; it
logs a warning about this at every start, which is expected.

## Manual install

```bash
helm dependency build products/hermes/chart
helm upgrade --install hermes products/hermes/chart \
  --namespace hermes --create-namespace \
  --set image.tag=<tag> \
  --set auth.enabled=true --set auth.protocol=oidc \
  --set caelus.ingress.enabled=true --set caelus.ingress.host=hermes.example.com \
  --set caelus.ingress.tls.wildcard=true
```

Without `caelus.oidc` (an OIDC Secret the platform publishes), the Webapp has no
sign-in provider and Hermes refuses to serve it.

## Build and publish

Published to `oci://ghcr.io/erikvanzijst/freepod/charts/hermes` by
[`scripts/publish-charts.sh`](../../scripts/publish-charts.sh), which CI runs on
every merge to `master`: bump `version` in `chart/Chart.yaml` and that version
is published. To publish by hand, from the repository root:

```bash
./scripts/publish-charts.sh hermes
```

| Field               | Value                                                              |
|---------------------|--------------------------------------------------------------------|
| Chart ref           | `oci://ghcr.io/erikvanzijst/freepod/charts/hermes`                 |
| Chart version       | `template.chart_version` in [`products/catalog/hermes/hermes.yaml`](../catalog/hermes/hermes.yaml) |
| User values schema  | see [`products/catalog/hermes/hermes.yaml`](../catalog/hermes/hermes.yaml) |
| Default Helm values | see [`products/catalog/hermes/hermes.yaml`](../catalog/hermes/hermes.yaml) |

## Upstream references

What a version upgrade has to review beyond the tag in
[`products/catalog/hermes/hermes.yaml`](../catalog/hermes/hermes.yaml), whose
`upstream` block detects new releases from the `vX.Y.Z` tags of
`docker.io/nousresearch/hermes-agent`.

- **Release notes:** the GitHub releases of `NousResearch/hermes-agent`
  (`vX.Y.Z`). Releases come about weekly. Docker Hub also carries `latest`,
  `stable`, `main`, `canary`, `rc.N-vX.Y.Z` and per-architecture tags; only plain
  `vX.Y.Z` is a release.
- **Versioning history:** upstream released CalVer tags (`v2026.3.12`
  through `v2026.9.24`, March–September 2026), then moved to semver with
  `v0.21.6` in October 2026 and `v1.0.0` in December 2026. The old
  `v2026.x` tags are still in the registry and still match
  `upstream.match`, and they order above every `v1.x` tag when versions
  compare as integer tuples. Choose an upgrade target by release date, not
  by the largest tuple: the CalVer series predates the semver line, so the
  tuple maximum can be a downgrade.
- **Reference deployment:** upstream ships no Helm chart. The image's runtime
  is defined by `Dockerfile` (runtime stage: `VOLUME /opt/data`,
  `HERMES_HOME=/opt/data`, the `ENTRYPOINT`), and by `docker/entrypoint-dispatch.sh`,
  `docker/main-wrapper.sh`, `docker/stage2-hook.sh` and `docker/s6-rc.d/`.
  `docker-compose.yml` is the documented compose deployment.
- **Container and Webapp docs:** in the repository,
  `apps/docs/content/en/user-guide/docker.md` (supervision, the Webapp, proxies),
  `user-guide/features/webapp-auth.md` (sign-in providers, the gate, trusted
  proxies, cookies) and `user-guide/managed-scope.md`.

Pitfalls:

- **The managed keys are the sign-in.** If a release renames or drops
  `webapp.*`, `dashboard.oauth.provider`, `dashboard.trusted_proxies` or the
  `HERMES_DASHBOARD_OIDC_*` variables, or changes how the managed scope
  overrides them, the Webapp loses its sign-in and stops serving. Check
  `webapp-auth.md` and `managed-scope.md` in every release, and that
  `/api/status` reports `"auth_providers": ["self-hosted"]` after an upgrade.
- **The callback path is a contract.** The template declares `/auth/callback`;
  if Hermes's self-hosted provider moves it, update `auth.oidc.redirectPaths`.
- **Keep s6 as PID 1.** Don't add `shareProcessNamespace`, `runAsUser` or a
  `command` to the app container. Outside PID 1 the image skips s6-overlay's
  `/init` and starts without its supervision tree, so nothing restarts a
  crashed gateway.
- **The legacy dashboard is deprecated.** Never set `HERMES_DASHBOARD`; the
  gateway's Webapp replaces it.
- **Probes use `/api/status`**, which answers without signing in. If a release
  gates it, the probes need another endpoint.
- **Hermes migrates its SQLite stores on start,** so an older image started
  after an upgrade may meet a newer schema. Read a release's notes for storage
  changes before shipping it.
- **The SQLite warning about a cross-VM filesystem is expected.** Hermes sees
  gVisor's filesystem as virtiofs/9p and opens its databases without WAL.
- **Chat apps that need inbound webhooks don't work** (the WhatsApp Business
  Cloud API on port 8090, Microsoft Teams on 3978): the Ingress routes only the
  Webapp. Offering them would mean routing their paths to those ports.

## What the tenant can change

Hermes's settings are the tenant's, apart from the managed keys above.

Two of them start from Freepod's defaults instead of upstream's, so that
Hermes 1.1's new defaults don't raise the tenant's model spend unasked:
`display.prompt_suggestions: false` (each suggested next prompt is a model
request) and `goals.max_turns: 20` (upstream raised it from 20 to 250). They are
`tenantDefaults` in `values.yaml`. On every start, the `managed` init container
runs `files/seed-defaults.py`, which writes each one into the tenant's
`/opt/data/config.yaml` only where that file doesn't set the key, keeping the
rest of the file and its comments. A missing `config.yaml` is first seeded
from upstream's `cli-config.yaml.example`, as the image's entrypoint would. So
the tenant can change both, and any value they set, `true` or `250` included,
is kept. Deleting the key brings Freepod's default back. The init container
runs as root on a volume the agent writes, so the script leaves a link or
anything other than a regular file alone, replaces the file rather than
writing through it, and logs and skips any problem rather than stop the start.

Things a
tenant can break from inside Hermes, which upstream offers no way to lock:

- **Stopping the gateway.** `hermes gateway stop` (from Hermes's terminal)
  records the stop in `gateway_state.json` on the volume, and the gateway stays
  down across restarts until `hermes gateway start` is run. The Webapp is
  served by the gateway, so it goes down with it.
- **The agent's terminal runs as the `hermes` user** with write access to all of
  `/opt/data`, so the agent can delete or corrupt its own state when asked to.
