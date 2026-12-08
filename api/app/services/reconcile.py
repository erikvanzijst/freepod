from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import logging
from uuid import UUID

from sqlmodel import Session

from app.config import get_settings
from app.models import DeploymentORM, DeploymentReleaseORM, PlanTemplateVersionORM, ProductTemplateVersionORM
from app.models.core import DeploymentPowerORM
from app import post_render
from app.provisioner import Provisioner, provisioner as default_provisioner
from app.services import (
    deployment_logs,
    log_stream,
    object_storage,
    relational_storage,
    template_values,
    var_crypto,
)
from app.services import app_access, app_auth_oidc, deployment_credentials, office
from app.services import deployments as deployment_service
from app.services import registry_tokens
from app.services import vars as vars_service
from app.services.loki import DIRECTION_BACKWARD, LokiQueryClient
from app.services.template_values import bytes_to_k8s_size
from app.services.deployments import _get_deployment_orm
from app.services.errors import IntegrityException
from app.services.reconcile_constants import (
    DEPLOYMENT_STATUS_DELETED,
    DEPLOYMENT_STATUS_ERROR,
    DEPLOYMENT_STATUS_PENDING,
    DEPLOYMENT_STATUS_READY,
    POWER_STATE_STOPPED,
)

logger = logging.getLogger(__name__)

# Wall-clock budget handed to Helm for install/upgrade/uninstall waits. Chart
# readiness behavior is the chart's own concern, so this is a single
# platform-level timeout rather than a per-template knob.
HELM_TIMEOUT_SEC = 300


def storage_secret_name(deployment: DeploymentORM) -> str:
    """Name of the Secret holding a deployment's object-storage credentials.

    Derived from the release name, so it is stable across reconciles (the Secret
    is updated in place rather than churned) and unique within the namespace.
    """
    return f"{deployment.name}-object-storage"


def database_secret_name(deployment: DeploymentORM) -> str:
    """Name of the Secret holding a deployment's database credentials.

    Stable across reconciles, like the object-storage one, so the Secret is
    updated in place rather than churned.
    """
    return f"{deployment.name}-database"


def registry_pull_secret_name(deployment: DeploymentORM) -> str:
    """Name of the Secret the node pulls the deployment's image with."""
    return f"{deployment.name}-registry-pull"


def oidc_secret_name(deployment: DeploymentORM) -> str:
    """Name of the Secret holding a deployment's OIDC client credentials."""
    return f"{deployment.name}-oidc"


OIDC_SECRET_COMPONENT = "oidc"


def office_secret_name(deployment: DeploymentORM) -> str:
    """Name of the Secret holding a deployment's office tenant secret."""
    return f"{deployment.name}-office"


OFFICE_SECRET_COMPONENT = "office"

VARS_SECRET_COMPONENT = "vars"


def vars_secret_labels(deployment: DeploymentORM) -> dict[str, str]:
    return {
        "app.kubernetes.io/managed-by": "caelus",
        "app.kubernetes.io/instance": deployment.name,
        "caelus.dev/component": VARS_SECRET_COMPONENT,
    }


def vars_secret_selector(deployment: DeploymentORM) -> str:
    """Scoped by instance too: a namespace may hold more than one deployment."""
    return (
        f"caelus.dev/component={VARS_SECRET_COMPONENT},"
        f"app.kubernetes.io/instance={deployment.name}"
    )


def vars_secret_name(deployment: DeploymentORM, release: DeploymentReleaseORM) -> str:
    """Name of the Secret holding one release's vars.

    Per `deployment_release`, not per deployment, so a Helm rollback lands on a
    Secret this apply never touched. See design.md D10.
    """
    return f"{deployment.name}-vars-{release.number}"


def plan_values(plan_template: PlanTemplateVersionORM) -> dict:
    """A plan's `caelus.plan` Helm values."""
    values: dict = {}
    if plan_template.storage_bytes:
        values["storageBytes"] = plan_template.storage_bytes
        values["storageSize"] = bytes_to_k8s_size(plan_template.storage_bytes)
    return values


@dataclass(frozen=True)
class ReconcileResult:
    status: str
    applied_template_id: int | None
    last_error: str | None
    last_reconcile_at: datetime | None
    # Helm's revision number for the release this reconcile applied, recorded
    # on the `deployment_release` row. None on the delete path and on any
    # failure that never reached Helm.
    helm_revision: int | None = None


class DeploymentReconciler:
    """Reconcile a single deployment state against Kubernetes/Helm."""

    def __init__(
            self,
            *,
            session: Session,
            provisioner: Provisioner | None = None,
    ) -> None:
        self._session = session
        self._provisioner = provisioner or default_provisioner

    def reconcile(self, deployment_id: UUID) -> ReconcileResult:
        """Reconcile once."""
        logger.info("Starting reconcile for deployment_id=%s", deployment_id)
        deployment = _get_deployment_orm(self._session, deployment_id=deployment_id)
        # `release` is set only for a rollout, and `power` only for a power
        # change: each is the row whose outcome this reconcile records.
        release: DeploymentReleaseORM | None = None
        power: DeploymentPowerORM | None = None
        values_release: DeploymentReleaseORM | None = None
        try:
            # The reconciler creates no releases and no power rows. It is
            # level-triggered: it applies the desired release and power as the
            # pointers stand now, not as they stood when the request landed,
            # and decides from them, never from the job's reason.
            #
            # Nothing is claimed on the delete path -- an uninstall is not a
            # rollout of a release, and the desired release must not be marked
            # as having been applied by one.
            if deployment.deleted_at is None:
                values_release = self._desired_release(deployment)
                if deployment.applied_release_id != values_release.id:
                    release = self._claim_release(values_release)
                if (
                    deployment.desired_power_id is not None
                    and deployment.desired_power_id != deployment.applied_power_id
                ):
                    power = self._claim_power(deployment)
            self._validate_input_state(deployment)
            if deployment.deleted_at is not None:
                result = self._reconcile_delete(deployment)
            else:
                assert values_release is not None
                result = self._reconcile_apply(deployment, values_release)
        except Exception as exc:
            logger.exception("Reconcile failed for deployment_id=%s", deployment_id)
            last_error = str(exc)
            # The output of whatever booted: the new release on a rollout, the
            # serving one on a start.
            started = release.started_at if release is not None else power.started_at if power is not None else None
            if values_release is not None and started is not None:
                last_error = self._with_release_output(last_error, deployment, values_release, started)
            result = ReconcileResult(
                status=DEPLOYMENT_STATUS_ERROR,
                applied_template_id=deployment.applied_template_id,
                last_error=last_error,
                last_reconcile_at=datetime.now(UTC),
            )
        # Both paths, success and failure, in the same transaction as the
        # deployment's own status below.
        if release is not None:
            self._record_release_outcome(release, result)
        if power is not None:
            power.ended_at = result.last_reconcile_at or datetime.now(UTC)
            power.error = result.last_error
            self._session.add(power)
            if result.status == DEPLOYMENT_STATUS_READY:
                deployment.applied_power_id = power.id
            else:
                # A failed power change is finished: `--atomic` restored the
                # applied power, so desired goes back to it and the failed row
                # is never applied, or its outcome written, again.
                deployment.desired_power_id = deployment.applied_power_id
        deployment.status = result.status
        deployment.applied_template_id = result.applied_template_id
        deployment.last_error = result.last_error
        deployment.last_reconcile_at = result.last_reconcile_at
        if release is not None and result.status == DEPLOYMENT_STATUS_READY:
            # On success only. On failure this is left untouched, which is
            # *correct* rather than a missed update: `--atomic` has already
            # rolled back to the previously applied release, so the value it
            # still names is the one actually running. Nobody has to notice
            # that a rollback happened and write a transition.
            deployment.applied_release_id = release.id
        self._session.add(deployment)
        self._session.commit()
        self._session.refresh(deployment)
        logger.info(
            "Finished reconcile for deployment_id=%s status=%s applied_template_id=%s "
            "release_id=%s power_id=%s helm_revision=%s",
            deployment_id,
            result.status,
            result.applied_template_id,
            None if release is None else release.id,
            None if power is None else power.id,
            result.helm_revision,
        )
        return result

    @staticmethod
    def _with_release_output(
            message: str, deployment: DeploymentORM, release: DeploymentReleaseORM, started: datetime
    ) -> str:
        """Append the failed release's own output to the error the user will see.

        This works *only* because the lines outlive the pod that wrote them.
        Helm runs with `--atomic`, so a rollout whose pods crash on startup is
        rolled back and those pods deleted before anyone can ask -- reaching for
        the pod here would race the thing it wants to observe and usually lose.
        Alloy shipped the lines seconds earlier, so a query issued *after*
        the rollback still finds them.

        Appended after `str(exc)` rather than folded into it, and that ordering
        matters: `AdapterCommandError._build_message` truncates Helm's own
        detail at 400 characters (`app/proc.py`) while building the exception,
        long before this runs. A tail added here is past that cut and survives
        it.

        Best effort throughout. A log store that is down, unconfigured or empty
        must not turn a reported deployment failure into a different, less
        useful one -- the Helm error is the thing the user actually needs.
        """
        settings = get_settings()
        try:
            if started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            target = deployment_logs.LogTarget(
                deployment_id=str(deployment.id),
                namespace=deployment.namespace,
                name=deployment.name,
                release_id=str(release.id),
            )
            entries = LokiQueryClient.from_settings(settings).query_range(
                query=deployment_logs.build_selector(target),
                start_ns=int(started.timestamp() * log_stream.NS_PER_SECOND),
                limit=settings.log_failure_tail_lines,
                direction=DIRECTION_BACKWARD,
            )
        except Exception:
            logger.warning(
                "Could not fetch failed release output for deployment_id=%s release=%s",
                deployment.id,
                release.id,
                exc_info=True,
            )
            return message
        if not entries:
            return message
        tail = "\n".join(entry.line for entry in entries)
        return (
            f"{message}\n\n"
            f"Application output (release {release.number}, last {len(entries)} lines):\n"
            f"{tail}"
        )

    def _desired_release(self, deployment: DeploymentORM) -> DeploymentReleaseORM:
        release = self._session.get(DeploymentReleaseORM, deployment.desired_release_id)
        if release is None:
            # Not a reachable state: `desired_release_id` is NOT NULL behind a
            # foreign key. Loud rather than silently applying nothing.
            raise IntegrityException("Deployment's desired release is missing")
        return release

    def _claim_power(self, deployment: DeploymentORM) -> DeploymentPowerORM:
        """Mark the desired power row as started, committed before Helm runs
        and write-if-null, for the same reasons as `_claim_release`."""
        power = self._session.get(DeploymentPowerORM, deployment.desired_power_id)
        if power is None:
            raise IntegrityException("Deployment's desired power is missing")
        if power.started_at is None:
            power.started_at = datetime.now(UTC)
            self._session.add(power)
            self._session.commit()
        return power

    def _claim_release(self, release: DeploymentReleaseORM) -> DeploymentReleaseORM:
        """Mark the desired release as started, and commit that before Helm runs.

        Committed early on purpose. The point of `started_at` is that a worker
        killed mid-Helm leaves a release with a start and no end -- evidence
        that work began and was abandoned. Deferring the write to the end of
        the reconcile would lose exactly the case it exists to record.

        Write-if-null, so a lease reclaim after a worker died records when work
        *first* began rather than when the retry did. How many attempts there
        were is `deployment_reconcile_job.attempt`; it is not something to
        infer from here.

        Only for a rollout, `applied_release_id != desired_release_id`: a
        reconcile that only changes power re-renders the applied release and
        writes none of its columns.
        """
        if release.started_at is None:
            release.started_at = datetime.now(UTC)
            self._session.add(release)
            self._session.commit()
        return release

    @staticmethod
    def _record_release_outcome(
            release: DeploymentReleaseORM, result: ReconcileResult
    ) -> None:
        """Write the release's outcome, once.

        These three are never rewritten: a failed reconcile is terminal
        (`mark_job_failed` never re-enqueues), and a reclaimed job is by
        definition one that never wrote them. `started_at` is deliberately not
        touched here -- see `_claim_release`.
        """
        release.ended_at = result.last_reconcile_at or datetime.now(UTC)
        release.error = result.last_error
        release.helm_revision = result.helm_revision

    @staticmethod
    def _validate_input_state(deployment: DeploymentORM) -> None:
        if deployment.status == DEPLOYMENT_STATUS_PENDING:
            raise IntegrityException("Deployment is awaiting payment and cannot be reconciled")
        if not deployment.name:
            raise IntegrityException("Deployment is missing name")
        if not deployment.namespace:
            raise IntegrityException("Deployment is missing namespace")
        if deployment.user is None:
            raise IntegrityException("Deployment is missing loaded user relationship")
        if deployment.desired_template is None:
            raise IntegrityException("Deployment is missing loaded desired_template relationship")
        template = deployment.desired_template
        if template.deleted_at is not None:
            raise IntegrityException("Desired template is deleted")
        if template.chart_ref is None or template.chart_version is None:
            raise IntegrityException("Desired template chart_ref and chart_version are required")
        if template.product is None:
            raise IntegrityException("Desired template is missing loaded product relationship")

    def _reconcile_apply(
            self, deployment: DeploymentORM, release: DeploymentReleaseORM
    ) -> ReconcileResult:
        template = deployment.desired_template
        assert template is not None

        template_values.validate_user_values(deployment.user_values_json, template.values_schema_json)

        logger.debug(
            "Applying deployment_id=%s release=%s namespace=%s template_id=%s",
            deployment.id,
            deployment.name,
            deployment.namespace,
            deployment.desired_template_id,
        )

        self._provisioner.ensure_namespace(name=deployment.namespace)
        self._provisioner.ensure_tenant_network_policies(
            namespace=deployment.namespace,
            labels=deployment_service.namespace_labels(deployment),
            system_values_json=template.system_values_json,
        )

        # After the namespace exists, because the credentials Secret is written
        # into it; after the isolation jail, which nothing may precede; and
        # before Helm, so no pod ever starts expecting a Secret that is not
        # there yet. The values depend on what provisioning returns, so they are
        # built here rather than at the top.
        storage = self._ensure_object_storage(deployment)
        database = self._ensure_database(deployment)
        vars_secret = self._ensure_vars_secret(deployment, release)
        pull_secret = self._ensure_registry_pull_secret(deployment)
        oidc_secret = self._ensure_oidc_secret(deployment, template)
        office_secret = self._ensure_office_tenant(deployment, template)
        credential_secret = self._ensure_credential_secret(deployment, template, release)
        merged_values = self._build_merged_values(
            deployment,
            template,
            release=release,
            storage=storage,
            database=database,
            vars_secret=vars_secret,
            pull_secret=pull_secret,
            oidc_secret=oidc_secret,
            office_secret=office_secret,
            credential_secret=credential_secret,
        )

        settings = get_settings()
        desired_power = deployment.desired_power
        stopped = desired_power is not None and desired_power.state == POWER_STATE_STOPPED
        render = post_render.RENDER_STOPPED if stopped else post_render.RENDER_NORMAL
        outcome = self._provisioner.helm_upgrade_install(
            release_name=deployment.name,
            namespace=deployment.namespace,
            chart_ref=template.chart_ref,
            chart_version=template.chart_version,
            chart_digest=template.chart_digest,
            values=merged_values,
            timeout=HELM_TIMEOUT_SEC,
            atomic=True,
            wait=True,
            hostname=deployment.hostname,
            render=render,
            parking_host=settings.parking_host,
            parking_port=settings.parking_port,
            storage_class=deployment.storage_class,
        )
        if stopped:
            self._provisioner.sweep_stopped_workloads(namespace=deployment.namespace)

        # After Helm succeeds only: a rollback leaves the previous release's
        # Secret live, and reaping here would delete it.
        self._reap_vars_secrets(deployment, keep=vars_secret)
        if oidc_secret is None:
            self._remove_oidc_secret(deployment)
        if office_secret is None:
            self._remove_office_tenant(deployment)
        if credential_secret is None:
            self._remove_credential_secret(deployment)

        return ReconcileResult(
            status=DEPLOYMENT_STATUS_READY,
            applied_template_id=deployment.desired_template_id,
            last_error=None,
            last_reconcile_at=datetime.now(UTC),
            # getattr rather than attribute access: a provisioner double may
            # return nothing, and a missing revision is not worth failing an
            # otherwise successful apply over.
            helm_revision=getattr(outcome, "revision", None),
        )

    def _reconcile_delete(self, deployment: DeploymentORM) -> ReconcileResult:
        logger.debug(
            "Deleting deployment_id=%s release=%s namespace=%s",
            deployment.id,
            deployment.name,
            deployment.namespace,
        )
        if object_storage.is_enabled(deployment):
            object_storage.teardown_object_storage(deployment)
        if relational_storage.is_enabled(deployment):
            relational_storage.teardown_database(self._session, deployment)
        if get_settings().office_namespace:
            self._remove_office_tenant(deployment, own_namespace=False)

        self._provisioner.helm_uninstall(
            release_name=deployment.name,
            namespace=deployment.namespace,
            timeout=HELM_TIMEOUT_SEC,
            wait=True,
        )
        self._provisioner.delete_namespace(name=deployment.namespace)

        return ReconcileResult(
            status=DEPLOYMENT_STATUS_DELETED,
            applied_template_id=deployment.applied_template_id,
            last_error=None,
            last_reconcile_at=datetime.now(UTC),
        )

    def _ensure_object_storage(
            self, deployment: DeploymentORM
    ) -> object_storage.ObjectStorageCredentials | None:
        """Provision the deployment's bucket and publish its credentials.

        Returns ``None`` for a product that has not opted in, which is what the
        storage overrides key off so that such a deployment carries no storage
        block at all.

        The secret access key goes **straight into a Kubernetes Secret and never
        into the Helm values**. Merged values are logged in full at INFO by the
        provisioner and are persisted by Helm into a release Secret in the
        tenant's own namespace; a credential routed through them would be
        written to the log aggregator and to a tenant-namespace object on every
        reconcile.
        """
        if not object_storage.is_enabled(deployment):
            return None

        credentials = object_storage.ensure_object_storage(deployment)
        settings = get_settings()
        self._provisioner.upsert_secret(
            namespace=deployment.namespace,
            name=storage_secret_name(deployment),
            string_data={
                # The conventional names an S3 SDK already recognizes, so a
                # tenant's default client works with no configuration. Both
                # endpoint spellings because SDKs differ on which they read.
                "AWS_ACCESS_KEY_ID": credentials.access_key_id,
                "AWS_SECRET_ACCESS_KEY": credentials.secret_access_key,
                "AWS_REGION": settings.s3_region,
                "AWS_DEFAULT_REGION": settings.s3_region,
                "AWS_ENDPOINT_URL": settings.s3_endpoint_url,
                "AWS_ENDPOINT_URL_S3": settings.s3_endpoint_url,
                "S3_BUCKET": credentials.bucket,
                "BUCKET_NAME": credentials.bucket,
            },
            labels={
                "app.kubernetes.io/managed-by": "caelus",
                "app.kubernetes.io/instance": deployment.name,
                "caelus.dev/component": "object-storage",
            },
        )
        return credentials

    def _ensure_database(
            self, deployment: DeploymentORM
    ) -> relational_storage.DatabaseCredentials | None:
        """Provision the deployment's database and publish its credentials.

        Returns ``None`` for a product that has not opted in, which is what the
        database overrides key off so such a deployment carries no database
        block at all.

        The password goes straight into a Kubernetes Secret and never into the
        Helm values, for the reason spelled out in ``_ensure_object_storage``.
        """
        if not relational_storage.is_enabled(deployment):
            return None

        credentials = relational_storage.ensure_database(self._session, deployment)
        self._provisioner.upsert_secret(
            namespace=deployment.namespace,
            name=database_secret_name(deployment),
            string_data={
                # The URL covers every ORM; the discrete variables are what
                # libpq, psql and pg_dump read unaided.
                "DATABASE_URL": credentials.url,
                "PGHOST": credentials.host,
                "PGPORT": str(credentials.port),
                "PGUSER": credentials.user,
                "PGPASSWORD": credentials.password,
                "PGDATABASE": credentials.database,
            },
            labels={
                "app.kubernetes.io/managed-by": "caelus",
                "app.kubernetes.io/instance": deployment.name,
                "caelus.dev/component": "database",
            },
        )
        return credentials

    def _ensure_registry_pull_secret(self, deployment: DeploymentORM) -> str | None:
        """Publish the owner's pull credential for the node. Returns its name, or None.

        Every deployment gets one (authenticated-tenant-registry D11). It is
        derived rather than stored, so rewriting it on every reconcile is what
        rotates it. Nothing mounts it: it authorizes the kubelet's pull and is
        never the workload's to read. None where no registry is configured.
        """
        settings = get_settings()
        if not (settings.registry_host and settings.registry_pull_hmac_key):
            return None
        name = registry_pull_secret_name(deployment)
        self._provisioner.upsert_secret(
            namespace=deployment.namespace,
            name=name,
            string_data={
                ".dockerconfigjson": registry_tokens.pull_dockerconfig(
                    settings.registry_pull_hmac_key, settings.registry_host, deployment.user_id
                )
            },
            labels={
                "app.kubernetes.io/managed-by": "caelus",
                "app.kubernetes.io/instance": deployment.name,
                "caelus.dev/component": "registry-pull",
            },
            secret_type="kubernetes.io/dockerconfigjson",
        )
        return name

    def _ensure_oidc_secret(
            self, deployment: DeploymentORM, template: ProductTemplateVersionORM
    ) -> str | None:
        """Publish an SSO-enabled deployment's OIDC client credentials. Returns the Secret's name, or None.

        Derived rather than stored, so rewriting it on every reconcile is what
        rolls a client keyring rotation out. The secret never enters the Helm
        values, for the reason spelled out in ``_ensure_object_storage``.
        """
        if not app_access.auth_settings(template.system_values_json, deployment.user_values_json).oidc:
            return None
        settings = get_settings()
        issuer = settings.app_auth_oidc_issuer.strip()
        if not (issuer and settings.app_auth_oidc_client_keys):
            logger.warning(
                "Deployment_id=%s enables SSO, but this environment has no OIDC provider configured",
                deployment.id,
            )
            return None
        name = oidc_secret_name(deployment)
        self._provisioner.upsert_secret(
            namespace=deployment.namespace,
            name=name,
            string_data={
                "OIDC_ISSUER": issuer,
                "OIDC_CLIENT_ID": app_auth_oidc.client_id(deployment.id),
                "OIDC_CLIENT_SECRET": app_auth_oidc.oidc_client_secret(deployment.id),
            },
            labels={
                "app.kubernetes.io/managed-by": "caelus",
                "app.kubernetes.io/instance": deployment.name,
                "caelus.dev/component": OIDC_SECRET_COMPONENT,
            },
        )
        return name

    def _remove_oidc_secret(self, deployment: DeploymentORM) -> None:
        """Drop the OIDC Secret of a deployment that no longer enables SSO.

        After Helm succeeds only, like vars reaping: a rollback leaves the
        previous release, which may still read it, live.
        """
        try:
            self._provisioner.delete_secrets_by_label(
                namespace=deployment.namespace,
                selector=(
                    f"app.kubernetes.io/instance={deployment.name},"
                    f"caelus.dev/component={OIDC_SECRET_COMPONENT}"
                ),
            )
        except Exception:  # noqa: BLE001 - never fail a good rollout over cleanup
            logger.warning(
                "Failed to remove the OIDC Secret of deployment_id=%s", deployment.id, exc_info=True
            )

    def _ensure_credential_secret(
            self,
            deployment: DeploymentORM,
            template: ProductTemplateVersionORM,
            release: DeploymentReleaseORM,
    ) -> str | None:
        """Publish an opted-in deployment's credential for the release being
        applied. Returns the Secret's name, or None.

        Derived rather than stored, so rewriting it on every reconcile is what
        rotates it on a release and rolls a keyring rotation out. The credential
        never enters the Helm values.
        """
        if not deployment_credentials.grant(template.system_values_json):
            return None
        keyring = deployment_credentials.keys()
        if not keyring:
            logger.warning(
                "Deployment_id=%s is granted API scopes, but this environment has no credential keyring",
                deployment.id,
            )
            return None
        name = deployment_credentials.secret_name(deployment)
        self._provisioner.upsert_secret(
            namespace=deployment.namespace,
            name=name,
            string_data={
                deployment_credentials.SECRET_KEY: deployment_credentials.record(
                    deployment, keyring[0], release.number
                )
            },
            labels={
                "app.kubernetes.io/managed-by": "caelus",
                "app.kubernetes.io/instance": deployment.name,
                "caelus.dev/component": deployment_credentials.SECRET_COMPONENT,
            },
        )
        return name

    def _remove_credential_secret(self, deployment: DeploymentORM) -> None:
        """Drop the credential Secret of a deployment that no longer opts in.
        After Helm succeeds only, like the OIDC Secret."""
        try:
            self._provisioner.delete_secrets_by_label(
                namespace=deployment.namespace,
                selector=(
                    f"app.kubernetes.io/instance={deployment.name},"
                    f"caelus.dev/component={deployment_credentials.SECRET_COMPONENT}"
                ),
            )
        except Exception:  # noqa: BLE001 - never fail a good rollout over cleanup
            logger.warning(
                "Failed to remove the credential Secret of deployment_id=%s", deployment.id, exc_info=True
            )

    def _ensure_office_tenant(
            self, deployment: DeploymentORM, template: ProductTemplateVersionORM
    ) -> str | None:
        """Make an office-enabled deployment a tenant of the shared Document Server.

        Publishes its derived secret into its own namespace, for the chart, and
        into the office namespace, for the Document Server. Returns the first
        Secret's name, or None.
        """
        if not office.is_enabled(template):
            return None
        if not office.is_configured():
            logger.warning(
                "Deployment_id=%s enables office, but this environment has no Document Server configured",
                deployment.id,
            )
            return None
        settings = get_settings()
        secret = office.tenant_secret(deployment.id)
        self._provisioner.upsert_secret(
            namespace=settings.office_namespace,
            name=office.tenant_secret_name(deployment.id),
            string_data={"secret.key": secret},
            labels={
                "app.kubernetes.io/managed-by": "caelus",
                settings.office_tenant_label: "true",
                office.DEPLOYMENT_LABEL: str(deployment.id),
            },
            annotations={office.TARGET_DIRECTORY_ANNOTATION: str(deployment.id)},
        )
        name = office_secret_name(deployment)
        self._provisioner.upsert_secret(
            namespace=deployment.namespace,
            name=name,
            string_data={"OFFICE_JWT_SECRET": secret},
            labels={
                "app.kubernetes.io/managed-by": "caelus",
                "app.kubernetes.io/instance": deployment.name,
                "caelus.dev/component": OFFICE_SECRET_COMPONENT,
            },
        )
        return name

    def _remove_office_tenant(self, deployment: DeploymentORM, *, own_namespace: bool = True) -> None:
        """End a deployment's tenancy: its secret in the office namespace and,
        unless that is about to go, its own. Best-effort."""
        settings = get_settings()
        try:
            if settings.office_namespace:
                self._provisioner.delete_secrets_by_label(
                    namespace=settings.office_namespace,
                    selector=office.tenant_selector(deployment.id),
                )
            if not own_namespace:
                return
            self._provisioner.delete_secrets_by_label(
                namespace=deployment.namespace,
                selector=(
                    f"app.kubernetes.io/instance={deployment.name},"
                    f"caelus.dev/component={OFFICE_SECRET_COMPONENT}"
                ),
            )
        except Exception:  # noqa: BLE001 - never fail a good rollout over cleanup
            logger.warning(
                "Failed to remove the office tenant of deployment_id=%s", deployment.id, exc_info=True
            )

    def _ensure_vars_secret(
            self, deployment: DeploymentORM, release: DeploymentReleaseORM
    ) -> str | None:
        """Publish a release's vars as a Secret. Returns its name, or None.

        The release's snapshot, not head. Decrypts everything before writing
        anything, so an unreadable row writes no Secret rather than a partial
        one. Values never enter the Helm values -- see `_ensure_object_storage`.
        """
        snapshot = vars_service.snapshot(self._session, release.id)
        if not snapshot:
            return None

        name = vars_secret_name(deployment, release)
        string_data = {
            row.key: var_crypto.decrypt(row.value_encrypted, row.key_id) for row in snapshot
        }
        self._provisioner.upsert_secret(
            namespace=deployment.namespace,
            name=name,
            string_data=string_data,
            labels=vars_secret_labels(deployment),
        )
        logger.debug(
            "Published %d vars for deployment_id=%s release=%s",
            len(string_data),
            deployment.id,
            release.number,
        )
        return name

    def _reap_vars_secrets(self, deployment: DeploymentORM, keep: str | None) -> None:
        """Drop superseded vars Secrets. Best-effort: leftovers are only litter."""
        try:
            self._provisioner.delete_secrets_by_label(
                namespace=deployment.namespace,
                selector=vars_secret_selector(deployment),
                except_name=keep,
            )
        except Exception:  # noqa: BLE001 - never fail a good rollout over cleanup
            logger.warning(
                "Failed to reap superseded vars Secrets for deployment_id=%s",
                deployment.id,
                exc_info=True,
            )

    def _build_merged_values(
            self,
            deployment: DeploymentORM,
            template: ProductTemplateVersionORM,
            *,
            release: DeploymentReleaseORM,
            storage: object_storage.ObjectStorageCredentials | None = None,
            database: relational_storage.DatabaseCredentials | None = None,
            vars_secret: str | None = None,
            pull_secret: str | None = None,
            oidc_secret: str | None = None,
            office_secret: str | None = None,
            credential_secret: str | None = None,
    ) -> dict:
        template_values.validate_user_values(deployment.user_values_json, template.values_schema_json)
        system_overrides = self._build_system_overrides(
            deployment,
            release=release,
            storage=storage,
            database=database,
            vars_secret=vars_secret,
            pull_secret=pull_secret,
            oidc_secret=oidc_secret,
            office_secret=office_secret,
            credential_secret=credential_secret,
        )
        return template_values.merge_values_scoped(
            template.system_values_json,
            deployment.user_values_json,
            system_overrides,
        )

    @classmethod
    def _build_system_overrides(
            cls,
            deployment: DeploymentORM,
            *,
            release: DeploymentReleaseORM,
            storage: object_storage.ObjectStorageCredentials | None = None,
            database: relational_storage.DatabaseCredentials | None = None,
            vars_secret: str | None = None,
            pull_secret: str | None = None,
            oidc_secret: str | None = None,
            office_secret: str | None = None,
            credential_secret: str | None = None,
    ) -> dict | None:
        """Combine all system-controlled value overrides under the ``caelus`` namespace.

        Each contributor returns a ``{"caelus": {...}}`` fragment; they are deep-merged
        so e.g. ``caelus.plan`` and ``caelus.ingress`` coexist. Returns ``None`` when nothing
        is contributed (preserving prior behaviour for plan-less, hostname-less releases).
        """
        overrides: dict = {}
        for part in (
                cls._build_plan_overrides(deployment),
                cls._build_ingress_overrides(deployment),
                cls._build_owner_overrides(deployment),
                cls._build_deployment_overrides(deployment),
                cls._build_object_storage_overrides(deployment, storage),
                cls._build_database_overrides(deployment, database),
                cls._build_vars_overrides(vars_secret),
                cls._build_release_overrides(release),
                cls._build_ssh_overrides(),
                cls._build_app_auth_overrides(),
                cls._build_registry_overrides(pull_secret),
                cls._build_oidc_overrides(deployment, oidc_secret),
                cls._build_office_overrides(deployment, office_secret),
                cls._build_credential_overrides(credential_secret),
        ):
            if part:
                overrides = template_values.deep_merge(overrides, part)
        return overrides or None

    @staticmethod
    def _build_ssh_overrides() -> dict | None:
        """The platform SSH key every sidecar trusts, from per-environment settings."""
        key = get_settings().sftp_platform_public_key.strip()
        return {"caelus": {"ssh": {"platformPublicKey": key}}} if key else None

    @staticmethod
    def _build_app_auth_overrides() -> dict | None:
        """Where auth-enabled apps send Traefik's forward-auth, from per-environment settings.

        Platform-owned, like the SSH key above: user values can never name the
        verifier, or a tenant could point its own authentication anywhere.
        """
        url = get_settings().app_auth_verify_url.strip()
        return {"caelus": {"appAuth": {"verifyUrl": url}}} if url else None

    @staticmethod
    def _build_oidc_overrides(deployment: DeploymentORM, oidc_secret: str | None) -> dict | None:
        """Where an SSO-enabled chart finds its OIDC client: the issuer and client
        ID in the clear, the secret by Secret name only. No block without a
        published Secret."""
        if oidc_secret is None:
            return None
        return {
            "caelus": {
                "oidc": {
                    "issuer": get_settings().app_auth_oidc_issuer.strip(),
                    "clientId": app_auth_oidc.client_id(deployment.id),
                    "secretName": oidc_secret,
                }
            }
        }

    @staticmethod
    def _build_credential_overrides(credential_secret: str | None) -> dict | None:
        """Where an opted-in chart finds its credential: the Secret by name and
        the environment the record is for. No block without a published Secret."""
        if credential_secret is None:
            return None
        return {
            "caelus": {
                "api": {"secretName": credential_secret, "environment": get_settings().environment}
            }
        }

    @staticmethod
    def _build_office_overrides(deployment: DeploymentORM, office_secret: str | None) -> dict | None:
        """The tenant's editor URL, and its secret by Secret name only."""
        if office_secret is None:
            return None
        return {
            "caelus": {
                "office": {
                    "url": office.editor_url(deployment.id),
                    "secretName": office_secret,
                }
            }
        }

    @staticmethod
    def _build_registry_overrides(pull_secret: str | None) -> dict | None:
        """Where this environment's tenant images live, and the Secret to pull with.

        Injected rather than defaulted in a chart, because each environment has
        its own registry (registry-chart-contract). No block without a published
        pull Secret, so a chart that needs one fails loudly.
        """
        if pull_secret is None:
            return None
        prefix = f"{get_settings().registry_host}/{registry_tokens.IMAGE_REPOSITORY_PREFIX}"
        return {"caelus": {"registry": {"prefix": prefix, "pullSecret": pull_secret}}}

    @staticmethod
    def _build_vars_overrides(vars_secret: str | None) -> dict | None:
        """Project the Secret's name only; values never enter the Helm values.

        No block at all when the release carries no vars, so a chart that
        requires them fails loudly instead of rendering an empty `envFrom`.
        """
        if vars_secret is None:
            return None
        return {"caelus": {"vars": {"secretName": vars_secret}}}

    @staticmethod
    def _build_deployment_overrides(deployment: DeploymentORM) -> dict:
        """The deployment's own id, which its owner sees in `.freepod.json` and the dashboard."""
        return {"caelus": {"deployment": {"id": str(deployment.id)}}}

    @staticmethod
    def _build_release_overrides(release: DeploymentReleaseORM) -> dict:
        return {
            "caelus": {
                "releaseId": str(release.id),
                "releaseNumber": str(release.number),
            }
        }

    @staticmethod
    def _build_object_storage_overrides(
            deployment: DeploymentORM,
            storage: object_storage.ObjectStorageCredentials | None,
    ) -> dict | None:
        """Project object-storage *references* into the ``caelus.objectStorage`` namespace.

        References only — the bucket, the endpoint, the region and the name of
        the Secret holding the credentials. The secret access key is deliberately
        absent: see ``_ensure_object_storage``. A chart reads the Secret by name
        with ``envFrom``; nothing needs the credential to pass through here.

        No ``enabled`` flag here: that is the chart's own top-level
        ``objectStorage.enabled``, a static product declaration coming from the
        catalog's system values. These are the per-deployment runtime facts, and
        keeping the two apart is what makes "what did the platform inject?"
        answerable at a glance.

        Emits no block at all for a product that has not opted in, so such a
        deployment renders exactly as it did before.
        """
        if storage is None:
            return None
        settings = get_settings()
        return {
            "caelus": {
                "objectStorage": {
                    "bucket": storage.bucket,
                    "endpoint": settings.s3_endpoint_url,
                    "region": settings.s3_region,
                    "secretName": storage_secret_name(deployment),
                }
            }
        }

    @staticmethod
    def _build_database_overrides(
            deployment: DeploymentORM,
            database: relational_storage.DatabaseCredentials | None,
    ) -> dict | None:
        """Project database *references* into the ``caelus.database`` namespace.

        References only -- the password is deliberately absent; see
        ``_ensure_database``. The host and port are the pooler's, which is the
        only route a tenant pod has to a database.

        No ``enabled`` flag here: that is the chart's own top-level
        ``relationalStorage.enabled``, a static product declaration from the
        catalog's system values.
        """
        if database is None:
            return None
        return {
            "caelus": {
                "database": {
                    "host": database.host,
                    "port": database.port,
                    "name": database.database,
                    "user": database.user,
                    "secretName": database_secret_name(deployment),
                }
            }
        }

    @staticmethod
    def _build_owner_overrides(deployment: DeploymentORM) -> dict | None:
        """Project the owning user's identity into the ``caelus.owner`` namespace.

        Fields are only included when present, and no block is emitted when neither
        is, so charts that require one fail loudly rather than rendering a blank.
        """
        user = getattr(deployment, "user", None)
        if user is None:
            return None
        owner: dict = {}
        email = getattr(user, "email", None)
        if email:
            owner["email"] = email
        user_id = getattr(user, "id", None)
        if user_id is not None:
            owner["id"] = user_id
        subject = getattr(user, "keycloak_subject", None)
        if subject:
            owner["subject"] = subject
        name = getattr(user, "display_name", None)
        if name:
            owner["name"] = name
        handle = getattr(user, "handle", None)
        if handle:
            owner["handle"] = handle
        return {"caelus": {"owner": owner}} if owner else None

    @staticmethod
    def _build_ingress_overrides(deployment: DeploymentORM) -> dict | None:
        """Project system ingress + TLS settings into the ``caelus.ingress`` namespace.

        ``caelus.ingress.enabled`` marks that the platform exposes this deployment via an
        Ingress (true for any hostname-bearing deployment); ``caelus.ingress.host`` is the
        routing host and cert SAN. ``caelus.ingress.tls`` carries only the cert strategy:
        hosts under the tenant domain (``*.freepod.app``) are served by Traefik's default
        certificate (``wildcard: true``, no per-app cert), while custom
        domains get a per-app HTTP-01 certificate via cert-manager (issuer + secret name
        injected here). Deployments without a hostname get no block at all.
        """
        hostname = deployment.hostname
        if not hostname:
            return None
        settings = get_settings()
        host = hostname.lower()
        tenant_domain = settings.tenant_domain
        is_wildcard = bool(tenant_domain) and (
                host == tenant_domain or host.endswith(f".{tenant_domain}")
        )
        tls: dict = {"wildcard": is_wildcard}
        if not is_wildcard:
            tls["issuer"] = settings.tls_cluster_issuer
            tls["secretName"] = f"{deployment.name}-tls"
        return {"caelus": {"ingress": {"enabled": True, "host": host, "tls": tls}}}

    @staticmethod
    def _build_plan_overrides(deployment: DeploymentORM) -> dict | None:
        """Project plan-level constraints into the caelus.plan Helm values namespace.

        Always injects ``caelus.plan`` when the deployment has a subscription so
        that chart templates using ``| default`` fail loudly if the key is
        unexpectedly absent (indicating a reconciler bug). Storage fields are
        only included when the plan defines a positive storage quota.
        """
        if not deployment.subscription or not deployment.subscription.plan_template:
            return None
        return {"caelus": {"plan": plan_values(deployment.subscription.plan_template)}}
