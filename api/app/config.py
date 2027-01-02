from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import ByteSize, NonNegativeInt, PositiveInt, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.storage_kind import StorageKind


class CaelusSettings(BaseSettings):
    # A dotenv file may name a setting this version doesn't have, just as the
    # process environment may.
    model_config = SettingsConfigDict(
        env_prefix="CAELUS_", env_file=(".env", ".env.local"), extra="ignore"
    )

    base_url: str = "http://localhost:5173"
    base_url_api: str = "http://localhost:8000/api"

    # Which environment this platform is, supplied per environment by Terraform.
    # Nothing derives behavior from it yet; it is here so that anything which
    # needs the distinction has one source for it.
    environment: str = "dev"

    # Current Terms of Service version (the ToS markdown's effective date). This
    # is a *release* constant, not per-environment config: it must match the ToS
    # document bundled in the same image, which is identical in dev and prod. It
    # is intentionally NOT set in .env/Terraform — a code default gives dev/prod
    # parity by construction, and a CI test binds it to the ToS markdown so the
    # two cannot drift. The CAELUS_CURRENT_TOS_VERSION override exists only as an
    # emergency escape hatch and is not populated in normal operation.
    current_tos_version: str = "2026-11-16"

    database_url: str = "postgresql+psycopg://caelus:caelus@localhost:5432/caelus"
    static_path: Path = Path(__file__).parent.parent / "static"
    log_level: str = "INFO"

    # Desired state for curated products, baked into the API image and applied
    # by the `catalog` init container. The default points at the checkout so the
    # CLI works from a dev tree without configuration.
    catalog_dir: Path = Path(__file__).parent.parent.parent / "products" / "catalog"

    domain: str = ""
    # Tenant hostnames are `<app>-<handle>.<tenant_domain>`. Nothing under a
    # platform domain may be a custom domain; both lists are the same in every
    # environment.
    tenant_domain: str = ""
    platform_domains: list[str] = []
    reserved_handles: list[str] = []

    # StorageClasses a deployment may record, and the one every new deployment
    # records (openspec default-storage-class D1). Unset records none.
    storage_classes: list[str] = []
    storage_class: str | None = None

    # cert-manager ClusterIssuer used for per-app HTTP-01 certs on custom domains.
    # Override to a `-staging` issuer during rollout. Tenant hostnames do not use
    # this — they are served Traefik's default certificate.
    # (The ACME account email and the wildcard secret name are Terraform-side: see
    # tf/deps/certmanager and tf/deps/system/traefik.tf)
    tls_cluster_issuer: str = "letsencrypt-http"

    # The app authentication verifier's in-cluster forward-auth address
    # (daemons/app-auth/).
    # Injected into every chart as caelus.appAuth.verifyUrl; the custom chart
    # routes an auth-enabled deployment through it and refuses to render one
    # without it. Empty means the environment does not run app-auth.
    app_auth_verify_url: str = ""

    # app-auth's OpenID Provider (app-oidc-provider D10): its issuer, injected
    # as caelus.oidc.issuer, and the keyring client secrets are derived with,
    # shared with app-auth. Either empty means SSO-enabled deployments get no
    # credentials.
    app_auth_oidc_issuer: str = ""
    app_auth_oidc_client_keys: str = ""
    # The provider's PEM signing keys, current first, which back-channel logout
    # tokens are signed with (app-access-list D9). Empty means a removal that
    # owes an app a logout token fails.
    app_auth_oidc_signing_keys: str = ""
    # Deployment credentials (deployment-credentials D2, D5): the keyring they
    # are derived from, `id:base64[,...]` current first; the PEM keys the token
    # endpoint signs with, current first; and the audience its tokens carry,
    # the one app-auth requires. An empty keyring or signing key turns the
    # feature off; a malformed one refuses to start.
    deployment_credential_keys: str = ""
    platform_token_signing_keys: str = ""
    api_audience: str = ""
    # The shared Document Server (tf/app/office): where tenant secrets are
    # published, the parent of every tenant's editor host, the label its
    # sidecar selects by, and the key tenant secrets are derived from. Any of
    # them empty means office-enabled deployments get no editor.
    office_namespace: str = ""
    office_base_domain: str = ""
    office_tenant_label: str = "caelus.dev/office-tenant"
    office_tenant_key: str = ""
    # Invitation emails an owner may send in 24 hours, across all their
    # deployments (app-access-list D6).
    access_invitations_per_day: int = 100
    # Where each feedback submission is emailed; empty queues no email
    # (add-feedback D12). Submissions a user may send in 24 hours.
    feedback_email: str = ""
    feedback_per_day: int = 20

    # ── Tenant network isolation ──────────────────────────────────────────
    # Cluster-specific inputs to the baseline NetworkPolicy + Pod Security labels
    # the reconciler (and `sync-network-policies`) apply to every tenant namespace.
    # Defaults match the current cluster: Traefik in kube-system, the shared SMTP
    # relay (app=smtp:25) in the `mailer` namespace, and the k3s CoreDNS ClusterIP.
    tenant_netpol_name: str = "caelus-tenant-baseline"
    # The additive overlay that grants SMTP-relay egress, applied only to
    # namespaces whose product declares the in-cluster relay (never `custom`).
    tenant_mailer_netpol_name: str = "caelus-tenant-mailer-egress"
    ingress_namespace: str = "kube-system"
    ingress_pod_label: str = "traefik"
    mailer_namespace: str = "mailer"
    mailer_pod_label: str = "smtp"
    mailer_port: int = 25
    dns_cluster_ip: str = "10.43.0.10"
    tenant_egress_except_cidrs: list[str] = [
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "169.254.0.0/16",
        "100.64.0.0/10",  # shared address space (RFC 6598)
    ]
    sshpiper_namespace: str = "sshpiper"
    sshpiper_pod_label: str = "sshpiper"
    # The shared database pooler. Its allowance is part of the one fleet-wide
    # policy, so it is present in every tenant namespace -- including those
    # whose product has no relational storage, because reachability is not
    # authorization: a deployment without credentials cannot authenticate.
    # Empty until an environment deploys a tenant cluster, which renders a rule
    # whose namespaceSelector matches nothing -- no egress, not free egress.
    tenant_db_pooler_namespace: str = ""
    tenant_db_pooler_pod_label: str = "caelus-tenant-pooler"
    sftp_sidecar_port: int = 2222
    # The egress gate (app/egress_gate.py) holds every tenant pod until the
    # policy above is enforced. Any image with bash and coreutils' `timeout`
    # serves; the SSH sidecar's is reused because tenant nodes already hold it.
    egress_gate_image: str = "ghcr.io/erikvanzijst/freepod/ssh-sidecar:0.5.3"
    egress_gate_deadline_seconds: int = 60
    # Where a stopped deployment's hostname is routed: this environment's API
    # Service, which answers with the parking page (parking-page). Empty
    # refuses every stopped render.
    parking_host: str = ""
    parking_port: int = 8000
    sftp_host: str = "freepod.eu"
    sftp_port: int = 22

    # The SSH edge's public key, which every sshd sidecar trusts.
    sftp_platform_public_key: str = ""

    # The SSH edge's own host keys, the ones it presents to clients: OpenSSH
    # public key lines, one per line, the one clients should pin first.
    ssh_edge_host_public_key: str = ""

    # ── Reconcile job lease ───────────────────────────────────────────────
    # How long a worker may hold a claimed reconcile job before another worker
    # is allowed to steal it. A worker that dies mid-reconcile (pod restart,
    # OOM kill, node eviction) leaves its job stranded at status='running' with
    # locked_by pointing at a process that will never come back; without a
    # lease the job is never retried and its deployment sits in
    # provisioning/deleting forever.
    #
    # Do NOT tune this below HELM_TIMEOUT_SEC (300s, see
    # app/services/reconcile.py): a single reconcile may legitimately spend the
    # full Helm wall-clock budget on `helm upgrade --install --wait`, and a
    # lease shorter than that would let a second worker steal the job out from
    # under a live, healthy one. 600s leaves ~2x margin.
    reconcile_job_lease_seconds: int = 600

    # ── Object store (Garage, S3-compatible) ──────────────────────────────
    s3_endpoint_url: str = ""
    s3_region: str = "garage"
    s3_bucket: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_presigned_url_expiry_seconds: int = 900

    # ── Storage limits ────────────────────────────────────────────────────
    # What a new app gets, and the highest limit that its owner can choose. The free
    # limits replace both for accounts without a payment method, where they are set.
    default_disk_limit_bytes: PositiveInt = 10 * 1024**3
    default_database_limit_bytes: PositiveInt = 1024**3
    default_object_limit_bytes: PositiveInt = 10 * 1024**3
    max_disk_limit_bytes: PositiveInt = 250 * 1024**3
    max_database_limit_bytes: PositiveInt = 10 * 1024**3
    max_object_limit_bytes: PositiveInt = 100 * 1024**3
    free_disk_limit_bytes: PositiveInt | None = None
    free_database_limit_bytes: PositiveInt | None = None
    free_object_limit_bytes: PositiveInt | None = None

    # ── Per-deployment object storage ─────────────────────────────────────
    # The API provisions a private bucket and access key for every deployment
    # whose product template opts in, so it holds a Garage admin credential.
    garage_admin_url: str = ""
    garage_admin_token: str = ""

    # Companion to the deployment's byte limit, which Garage requires to be set
    # alongside it — one cannot be changed without the other.
    deployment_bucket_max_objects: int = 1_000_000

    # Applied to a deleted deployment's bucket so Garage reclaims the objects on
    # its own.
    deployment_bucket_expiry_days: int = 1

    # ── Tenant relational storage (PostgreSQL) ────────────────────────────
    # The shared tenant cluster, which is a different PostgreSQL instance from
    # the one `database_url` names: that one holds these tables, this one holds
    # tenants' databases. Every value defaults to empty so migrations, tests
    # and the operator CLI construct settings without a tenant cluster, and so
    # an environment that has not deployed one still starts -- only a product
    # that has opted in to relational storage reads them.
    #
    # The admin connects to PostgreSQL directly rather than through the pooler:
    # `SET ROLE` followed by an owner-scoped `ALTER DATABASE` is session state,
    # which transaction pooling does not preserve.
    tenant_db_host: str = ""
    tenant_db_port: int = 5432
    tenant_db_admin_user: str = "caelus_admin"
    tenant_db_admin_password: str = ""
    # Where role and database statements are issued from. Not a tenant
    # database, and one no tenant can connect to: the bootstrap revokes CONNECT
    # on it from PUBLIC.
    tenant_db_maintenance_db: str = "postgres"

    # What a tenant's own DATABASE_URL points at. Never the server: the tenant
    # NetworkPolicy permits the pooler's port and nothing else, which is what
    # makes the pooler unbypassable. Delivered through the ConfigMap rather
    # than the admin Secret -- these are addresses, not credentials, and the
    # NetworkPolicy needs the port in processes that hold no admin password.
    tenant_db_pooler_host: str = ""
    tenant_db_pooler_port: int = 6432

    # How long a deleted deployment's database survives before the purge tick
    # drops it. Deliberately the same number as
    # `deployment_bucket_expiry_days`: a tenant reads one retention period in
    # `legal/`, and two subsystems reclaiming on different days would make that
    # statement false for one of them.
    deployment_database_purge_grace_days: int = 1

    # How often the housekeeping worker measures every provisioned database.
    # Customer-facing quota state, not cluster safety: a tenant can write
    # gigabytes inside any interval, so this is not what protects the volume.
    db_worker_quota_interval_seconds: float = 60.0
    # Purge and orphan sweeps are daily: one destroys, the other only reports.
    db_worker_purge_interval_seconds: float = 86400.0
    db_worker_orphan_interval_seconds: float = 86400.0
    # A ceiling per run, so a clock that jumped cannot cascade into destroying
    # the fleet's databases in one pass.
    db_worker_max_purges_per_run: int = 20

    # ── Usage ledger (OpenCost) ───────────────────────────────────────────
    # Empty means unconfigured, which is what the test suite runs with; the
    # sampler refuses to start rather than recording nothing silently.
    opencost_base_url: str = ""
    # Two uses: whether OpenCost's own exporter published over a window, because
    # `/allocation` answers 200 with request-only numbers when it did not; and
    # tenant database sizes, which the sampler reads from it directly.
    prometheus_base_url: str = ""
    opencost_timeout_seconds: float = 30.0
    # The namespace whose postgres_exporter this environment reads database sizes
    # from. Empty disables that source: unscoped, the other environment's exporter
    # would vouch for windows this one never measured.
    usage_tenant_db_namespace: str = ""
    # The Garage namespace whose bucket size exporter this environment reads bucket
    # sizes from. Empty disables that source, for the same reason.
    usage_bucket_namespace: str = ""
    # The namespace whose volume size exporter this environment reads persistent
    # volume sizes from. Empty disables that source, for the same reason.
    usage_volume_namespace: str = ""

    # Hourly windows, which is the granularity OpenCost's `step` supports and the
    # resolution the ledger records at. Changing it does not invalidate history:
    # every sample carries its own `interval_seconds`.
    usage_window_seconds: int = 3600
    # OpenCost's per-minute series land slightly after the minute they describe, so a
    # window is not read the instant it closes.
    usage_settle_seconds: int = 300
    # How far back the very first run reaches when the ledger is empty. Bounded well
    # inside Prometheus's ten-day retention: reaching further back cannot find data,
    # and one enormous request is how a first run fails.
    usage_first_run_lookback_seconds: int = 6 * 3600
    # A ceiling per pass, so a long gap is recovered incrementally with progress
    # committed as it goes rather than in one transaction that can be lost whole.
    usage_max_windows_per_pass: int = 24
    # The retry cadence, not the resolution. Only one pass an hour finds work; the
    # rest return immediately, and a failed pass recovers in minutes.
    usage_worker_interval_seconds: float = 600.0

    # ── Billing ───────────────────────────────────────────────────────────
    # What each account may use per calendar month before its credit is used, and
    # the credit a new account starts with. Euro cents excluding VAT.
    free_allowance_cents: NonNegativeInt = 200
    starting_credit_cents: NonNegativeInt = 1000
    # The most apps an account without a payment method can have.
    free_max_apps: PositiveInt = 3
    # Usage before this day is never billed. The first of a month, UTC.
    billing_start: date = date(2027, 1, 1)

    # ── Deployment logs (Loki) ────────────────────────────────────────────
    loki_base_url: str = ""
    loki_query_timeout_seconds: float = 30.0
    # How many trailing lines a log read starts with. A long-running
    # application's whole history is not spooled to a caller who asked to watch
    # what is happening now.
    log_tail_lines: int = 200
    # Ceiling on what a caller may ask for, and also the batch size the follow
    # loop requests. Bounding both matters: the API is a single worker process.
    log_max_tail_lines: int = 5000

    # How far back the *first* read looks. Loki's own default window for
    # `query_range` is one hour, which would silently return nothing for an
    # application that has been quiet longer than that -- the exact case a
    # reader is usually investigating. Sized to the store's retention: looking
    # further back cannot find anything.
    log_initial_lookback_seconds: int = 14 * 24 * 3600

    # How often the follow loop re-queries the store. Trades latency against
    # load on a single-replica Loki.
    log_poll_interval_seconds: float = 2.0

    # Keepalive interval for an open follow stream, as an SSE comment.
    #
    # MUST stay below the shortest connection timeout anywhere in the path,
    # which is NOT a property of this repository: proxies between the client
    # and Traefik commonly drop idle connections after 30-60s. Configurable for
    # exactly that reason. Re-measure against the live edge before raising it.
    log_keepalive_seconds: int = 10

    # Hard cap on how long one log stream may stay open, measured from when it
    # opened -- **not** from its last line.
    # It is to trigger periodic re-authorization.
    # Costs the user nothing: the stream ends with an `end` event carrying a
    # reason, and `freepod log -f` resumes from its cursor inclusively, so no
    # line is lost and no gap appears.
    log_stream_max_lifetime_seconds: int = 3600

    # How many of a failed release's own log lines get attached to the
    # deployment's `last_error`, so `freepod deploy` can report *why* the
    # application refused to start without a second command.
    log_failure_tail_lines: int = 50

    # How many concurrent log streams one user may hold. The API runs
    # `--workers 1` and serves every other endpoint from a bounded thread pool,
    # so an unbounded number of long-lived streams would deny service to every
    # endpoint, not just this one.
    log_max_streams_per_user: int = 3

    # ── Builds ────────────────────────────────────────────────────────────
    # The builder image is published by hand (see products/custom/builder/),
    # not by the API's own CI, so it is versioned independently of the API
    # image and supplied by Terraform rather than pinned here — no version
    # literal in this file means none to drift.
    #
    # Empty is not a usable value; it is what everything that is not a build
    # worker gets away with. Nothing else reads this, so requiring it would
    # only mean alembic, the tests and the local CLI could not construct
    # settings at all. `build_job_manifest` rejects the empty string, which
    # puts the failure on the one path that actually needs the image.
    builder_image: str = ""

    # Namespace the per-build Jobs run in. Deliberately neither the platform
    # namespace nor a tenant one: build pods execute untrusted tenant code and
    # get their own Pod Security Admission labels, ServiceAccount, and
    # NetworkPolicy, none of which should be shared with anything else.
    builds_namespace: str = "caelus-builds"

    # The node pool builds prefer (`caelus.dev/node-pool=<pool>`). Empty
    # schedules them like any other pod.
    build_node_pool: str = ""

    # The RuntimeClass build pods run under, such as `gvisor` for a sandbox.
    # Empty runs them on the default runtime, which needs both container
    # profiles lifted for rootless BuildKit.
    build_runtime_class: str = ""

    # Largest project archive accepted, enforced by Garage itself through the
    # presigned POST policy's content-length-range rather than by the client or
    # a proxy body limit.
    artifact_max_bytes: int = 100 * 1024 * 1024
    build_log_max_bytes: int = 10 * 1024 * 1024

    # Wall-clock budget for a single build, applied as the Job's
    # activeDeadlineSeconds so Kubernetes.
    build_deadline_seconds: int = 3600

    # How far past the deadline the worker waits before deleting the Job
    # itself. This is a backstop for Kubernetes having failed to enforce its
    # own deadline.
    build_deadline_grace_seconds: int = 300

    # How many builds may be running at once. Concurrency is this number, not
    # the worker's process count — one worker advances every running build per
    # pass without blocking on any of them.
    build_max_in_flight: int = 1

    # Sleep between worker passes.
    build_worker_interval_seconds: float = 1

    # Build cache volume pool (build-cache-volumes spec). 0 runs every build on
    # an emptyDir and has the sweep delete whatever pool volumes remain.
    build_cache_volumes: int = 0
    build_cache_storage_class: str = "local-path"
    build_cache_max_used: ByteSize = ByteSize(6 * 10**9)
    build_cache_reserved: ByteSize = ByteSize(2 * 10**9)
    build_cache_min_free: ByteSize = ByteSize(10 * 10**9)
    build_cache_sweep_interval_seconds: float = 60
    build_seed_deadline_seconds: int = 600

    # ── Tenant registry ───────────────────────────────────────────────────
    # Only the token endpoint, the build worker and the
    # reconciler's pull-Secret publication read these.
    # Keys: authenticated-tenant-registry D11, D14.
    registry_host: str = ""
    registry_token_issuer: str = ""
    registry_signing_private_key: str = ""
    registry_pull_hmac_key: str = ""

    # Image retention (tenant-image-retention spec). Earlier distinct images
    # kept per deployment beside its desired and applied ones, and how long a
    # successful build's image is kept before any release carries it.
    registry_retained_past_images: int = 2
    registry_prune_grace_hours: float = 24

    # ── Deployment var encryption ─────────────────────────────────────────
    # Fernet keys, newest first. Only the first key encrypts; every key in the
    # list can decrypt, and each stored row names the key that produced it by
    # fingerprint (app/services/var_crypto.py), so prepending a key leaves
    # history readable and renumbers nothing.
    #
    # Comma-separated rather than JSON like the other list fields above: this
    # arrives from a Kubernetes Secret an operator edits by hand, where a
    # mistyped bracket or quote costs the readability of every stored value.
    # A Fernet key is urlsafe base64, so it never contains a comma.
    var_encryption_keys: Annotated[list[str], NoDecode] = []

    # The environment's GitHub App. Unset leaves the GitHub integration off.
    github_app_id: int | None = None
    github_app_slug: str | None = None
    github_client_id: str | None = None
    github_client_secret: str | None = None
    github_private_key: str | None = None

    @model_validator(mode="after")
    def _storage_class_is_allowed(self) -> CaelusSettings:
        if self.storage_class is not None and self.storage_class not in self.storage_classes:
            raise ValueError(
                f"storage_class {self.storage_class!r} is not in storage_classes {self.storage_classes}"
            )
        return self

    @model_validator(mode="after")
    def _limits_are_within_the_maximum(self) -> CaelusSettings:
        for kind in StorageKind:
            for name in (f"default_{kind.limit_field}", f"free_{kind.limit_field}"):
                if (getattr(self, name) or 0) > self.max_limit(kind):
                    raise ValueError(f"{name} is above max_{kind.limit_field}")
        return self

    def default_limit(self, kind: StorageKind) -> int:
        return getattr(self, f"default_{kind.limit_field}")

    def max_limit(self, kind: StorageKind) -> int:
        return getattr(self, f"max_{kind.limit_field}")

    def free_limit(self, kind: StorageKind) -> int | None:
        return getattr(self, f"free_{kind.limit_field}")

    @field_validator("billing_start")
    @classmethod
    def _billing_starts_with_a_month(cls, v: date) -> date:
        if v.day != 1:
            raise ValueError("billing_start must be the 1st of a month")
        return v

    @field_validator("deployment_credential_keys")
    @classmethod
    def _credential_keyring_parses(cls, v: str) -> str:
        if v.strip():
            from app.services.app_auth_oidc import parse_keyring

            parse_keyring(v)
        return v

    @field_validator("platform_token_signing_keys")
    @classmethod
    def _signing_keys_parse(cls, v: str) -> str:
        if v.strip():
            from app.services.platform_tokens import parse_signing_keys

            parse_signing_keys(v)
        return v

    @property
    def platform_token_issuer(self) -> str:
        return f"https://{self.domain}/api/oauth"

    @property
    def platform_token_endpoint(self) -> str:
        return f"{self.platform_token_issuer}/token"

    @field_validator("var_encryption_keys", mode="before")
    @classmethod
    def _split_var_encryption_keys(cls, v: object) -> object:
        if isinstance(v, str):
            return [k.strip() for k in v.split(",") if k.strip()]
        return v


@lru_cache
def get_settings() -> CaelusSettings:
    return CaelusSettings()


def get_static_url_base() -> str:
    """Get the base URL for static file serving."""
    return "/api/static"
