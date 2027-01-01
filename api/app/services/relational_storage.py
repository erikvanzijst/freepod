"""Per-deployment relational storage: policy on top of the tenant cluster.

Naming, allowances, provisioning order, teardown and quota state; the transport
it sits on is ``postgres_admin.py``.

Mirrors ``object_storage.py`` and diverges in one place: PostgreSQL keeps only a
SCRAM verifier, so the platform holds the password itself -- encrypted under the
var keyring, and written down before it is applied.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, select

from app.config import CaelusSettings, get_settings
from app.models import (
    DeploymentDatabaseORM,
    DeploymentDatabaseRead,
    DeploymentORM,
    DeploymentStorageORM,
    ProductTemplateVersionORM,
    StorageKind,
)
from app.services import storage, var_crypto
from app.services.errors import IntegrityException, NotFoundException
from app.services.postgres_admin import DatabaseStatus, PostgresAdminClient

logger = logging.getLogger(__name__)

NAME_PREFIX = "dpl_"

# Re-applied on every provision, so a tenant's `RESET` does not survive one.
ROLE_SETTINGS: dict[str, str] = {
    "temp_file_limit": "64MB",
    "statement_timeout": "30s",
    "idle_in_transaction_session_timeout": "60s",
}

# Percentage of the limit at which logins are refused.
BLOCK_THRESHOLD = 150

QUOTA_OK = "ok"
QUOTA_WARNED = "warned"
QUOTA_READONLY = "readonly"
QUOTA_BLOCKED = "blocked"

PASSWORD_BYTES = 24


@dataclass(frozen=True)
class DatabaseCredentials:
    """What a provisioned deployment needs to reach its database.

    Host and port are the pooler's, never the server's.
    """

    host: str
    port: int
    database: str
    user: str
    password: str

    @property
    def url(self) -> str:
        return (
            f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.database}"
        )


class RelationalStorageUnavailableException(NotFoundException):
    """This deployment has no database details to report.

    Carries a stable `code` because it shares 404 with "no such deployment",
    and the UI keys on the difference to hide its panel rather than to show an
    error. Both causes answer with it: a product that offers no relational
    storage, and the interval before a deployment's first reconcile has
    provisioned one -- which is exactly an interval in which the deployment is
    not settled, and is described by the deployment's own status rather than by
    a state invented here.
    """

    code = "relational_storage_unavailable"


def is_enabled(deployment: DeploymentORM) -> bool:
    """Whether this deployment's product opts into relational storage.

    Read from the template's system values, never from tenant-controlled user
    values and never from merged values.
    """
    template = deployment.desired_template
    return template is not None and template_enables(template)


def template_enables(template: ProductTemplateVersionORM) -> bool:
    declared = (template.system_values_json or {}).get("relationalStorage")
    return bool(isinstance(declared, dict) and declared.get("enabled"))


def database_name(deployment: DeploymentORM) -> str:
    return f"{NAME_PREFIX}{deployment.id.hex}"


def role_name(deployment: DeploymentORM) -> str:
    """The same string as the database's."""
    return database_name(deployment)


def resolve_quota_bytes(
    deployment: DeploymentORM, settings: CaelusSettings | None = None
) -> int:
    """The deployment's database limit, or the platform's default. Never unlimited."""
    return deployment.database_limit_bytes or (settings or get_settings()).default_database_limit_bytes


def get_record(session: Session, deployment: DeploymentORM) -> DeploymentDatabaseORM | None:
    """This deployment's row, or ``None`` -- which is the unprovisioned state."""
    return session.exec(
        select(DeploymentDatabaseORM).where(
            DeploymentDatabaseORM.deployment_id == deployment.id
        )
    ).one_or_none()


def get_connection_details(
    session: Session,
    deployment: DeploymentORM,
    *,
    viewer_id: int | None,
    settings: CaelusSettings | None = None,
) -> DeploymentDatabaseRead:
    """This deployment's database, as its owner or an administrator sees it.

    `viewer_id` is the account reading, not the account in the path. `None`
    withholds, so a caller that cannot say who is asking never gets a secret.
    """
    if not is_enabled(deployment):
        raise RelationalStorageUnavailableException(
            "This deployment's product does not offer relational storage"
        )

    record = get_record(session, deployment)
    if record is None:
        raise RelationalStorageUnavailableException(
            "This deployment has no database"
        )

    settings = settings or get_settings()
    measured = session.get(DeploymentStorageORM, (deployment.id, StorageKind.DATABASE))
    is_owner = viewer_id is not None and deployment.user_id == viewer_id

    return DeploymentDatabaseRead(
        host=settings.tenant_db_pooler_host,
        port=settings.tenant_db_pooler_port,
        database=record.db_name,
        role=record.role_name,
        password=(
            var_crypto.decrypt(record.password_encrypted, record.key_id)
            if is_owner
            else None
        ),
        password_withheld=not is_owner,
        quota_state=record.quota_state,
        allowance_bytes=resolve_quota_bytes(deployment, settings),
        size_bytes=measured.used_bytes if measured else None,
        measured_at=measured.measured_at if measured else None,
    )


def _tenant_db_client(
    tenant_db: PostgresAdminClient | None, settings: CaelusSettings | None
) -> tuple[PostgresAdminClient, CaelusSettings]:
    settings = settings or get_settings()
    return tenant_db or PostgresAdminClient.from_settings(settings), settings


def _store_password(
    session: Session,
    deployment: DeploymentORM,
    record: DeploymentDatabaseORM | None,
) -> tuple[DeploymentDatabaseORM, str]:
    """Persist the row and its encrypted password, returning the plaintext.

    Committed here, applied to the role by the caller, in that order (D4). An
    existing row's password is reused rather than rotated.
    """
    if record is not None:
        return record, var_crypto.decrypt(record.password_encrypted, record.key_id)

    password = secrets.token_hex(PASSWORD_BYTES)
    ciphertext, key_id = var_crypto.encrypt(password)
    record = DeploymentDatabaseORM(
        deployment_id=deployment.id,
        db_name=database_name(deployment),
        role_name=role_name(deployment),
        password_encrypted=ciphertext,
        key_id=key_id,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return record, password


def ensure_database(
    session: Session,
    deployment: DeploymentORM,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> DatabaseCredentials:
    """Provision (or repair) this deployment's role, database and limits.

    Each step reads before it writes and is verified independently, so an
    interrupted run is finished by the next one (design D6).
    """
    tenant_db, settings = _tenant_db_client(tenant_db, settings)

    quota_bytes = resolve_quota_bytes(deployment, settings)
    role = role_name(deployment)
    database = database_name(deployment)

    record, password = _store_password(session, deployment, get_record(session, deployment))

    if not tenant_db.role_exists(role):
        tenant_db.execute(
            "CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
            "NOREPLICATION NOBYPASSRLS",
            identifiers={"role": role},
        )
        logger.info("Created database role deployment_id=%s role=%s", deployment.id, role)

    # CREATEROLE confers admin_option but not set_option, and without SET the
    # admin can neither create a database owned by this role nor act on one.
    tenant_db.execute(
        "GRANT {role} TO {admin} WITH SET TRUE, INHERIT FALSE",
        identifiers={"role": role, "admin": settings.tenant_db_admin_user},
    )

    tenant_db.execute(
        "ALTER ROLE {role} WITH PASSWORD {password}",
        identifiers={"role": role},
        literals={"password": password},
    )

    # Checked on its own rather than inferred from the role's existence.
    if not tenant_db.database_exists(database):
        tenant_db.execute_autocommit(
            "CREATE DATABASE {database} OWNER {role}",
            identifiers={"database": database, "role": role},
        )
        logger.info(
            "Created tenant database deployment_id=%s database=%s", deployment.id, database
        )

    _revoke_public_access(tenant_db, database=database, role=role, deployment=deployment)

    for name, value in ROLE_SETTINGS.items():
        tenant_db.execute(
            f"ALTER ROLE {{role}} SET {name} = {{value}}",
            identifiers={"role": role},
            literals={"value": value},
        )

    # A reconcile must not mail anyone; the housekeeping worker does that.
    evaluate_quota_state(
        session, deployment, tenant_db=tenant_db, settings=settings, notify=False, record=record
    )

    logger.info(
        "Ensured tenant database deployment_id=%s database=%s quota_bytes=%s",
        deployment.id,
        database,
        quota_bytes,
    )
    return DatabaseCredentials(
        host=settings.tenant_db_pooler_host,
        port=settings.tenant_db_pooler_port,
        database=database,
        user=role,
        password=password,
    )


def _revoke_public_access(
    tenant_db: PostgresAdminClient,
    *,
    database: str,
    role: str,
    deployment: DeploymentORM,
) -> None:
    """Take PUBLIC's access away from a tenant database, and prove it worked.

    Owner-scoped, so it runs under `SET ROLE`; read back afterwards because a
    revoke that is not owner-scoped warns rather than failing (design D6 5b).
    """
    with tenant_db.session() as tenant_session:
        with tenant_session.as_role(role):
            tenant_session.execute(
                "REVOKE ALL ON DATABASE {database} FROM PUBLIC",
                identifiers={"database": database},
            )

    if tenant_db.public_can_connect(database):
        raise IntegrityException(
            f"Deployment {deployment.id}: PUBLIC still holds CONNECT on {database} after "
            "the revocation; refusing to report a provisioned database that every other "
            "role can reach"
        )


def teardown_database(
    session: Session,
    deployment: DeploymentORM,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> None:
    """Revoke the role's login and record when the data may be destroyed.

    Drops nothing. Idempotent, and a no-op for a deployment that never had a
    database.
    """
    tenant_db, settings = _tenant_db_client(tenant_db, settings)

    record = get_record(session, deployment)
    if record is None:
        return

    if tenant_db.role_exists(record.role_name):
        tenant_db.execute("ALTER ROLE {role} NOLOGIN", identifiers={"role": record.role_name})
        tenant_db.terminate_backends(record.role_name)

    if record.purge_after is None:
        record.purge_after = _utcnow() + timedelta(
            days=settings.deployment_database_purge_grace_days
        )
        session.add(record)
        session.commit()

    logger.info(
        "Revoked tenant database access deployment_id=%s database=%s purge_after=%s",
        deployment.id,
        record.db_name,
        record.purge_after,
    )


def purge_database(
    session: Session,
    record: DeploymentDatabaseORM,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> None:
    """Destroy a deleted deployment's database and role, and forget the row.

    The only irreversible operation in this subsystem. It refuses a row whose
    grace period has not elapsed, so a caller with a bad clock or a bad query
    cannot use it to skip the window.

    `DROP DATABASE` is owner-scoped and cannot run in a transaction; the role
    must outlive it, since assuming the role is what makes the drop possible.
    """
    tenant_db, settings = _tenant_db_client(tenant_db, settings)

    if record.purge_after is None or record.purge_after > _utcnow():
        raise IntegrityException(
            f"Deployment {record.deployment_id} is not due for purge "
            f"(purge_after={record.purge_after})"
        )

    with tenant_db.session(autocommit=True) as tenant_session:
        if tenant_db.database_exists(record.db_name):
            with tenant_session.as_role(record.role_name):
                tenant_session.execute(
                    "DROP DATABASE {database} WITH (FORCE)",
                    identifiers={"database": record.db_name},
                )
        if tenant_db.role_exists(record.role_name):
            tenant_session.execute(
                "DROP ROLE {role}", identifiers={"role": record.role_name}
            )

    session.delete(record)
    session.commit()
    logger.info(
        "Purged tenant database deployment_id=%s database=%s role=%s",
        record.deployment_id,
        record.db_name,
        record.role_name,
    )


def find_orphans(
    session: Session,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
) -> dict[str, list[str]]:
    """Cluster objects no `deployment_database` row accounts for.

    Not a guard against vanished rows -- those never vanish outside a purge --
    but against partial provisioning: the role and database are created before
    the row is written, so a worker killed in between leaves objects behind.
    Roles as well as databases, since the role is created first.
    """
    tenant_db, settings = _tenant_db_client(tenant_db, settings)

    records = session.exec(select(DeploymentDatabaseORM)).all()
    known_databases = {record.db_name for record in records}
    known_roles = {record.role_name for record in records}

    return {
        "databases": [
            name
            for name in tenant_db.databases_with_prefix(NAME_PREFIX)
            if name not in known_databases
        ],
        "roles": [
            name
            for name in tenant_db.roles_with_prefix(NAME_PREFIX)
            if name not in known_roles
        ],
    }


def _utcnow() -> datetime:
    """Naive UTC, matching the schema's timestamp columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def _state_for(percent: int) -> str:
    if percent >= BLOCK_THRESHOLD:
        return QUOTA_BLOCKED
    if percent >= storage.FULL:
        return QUOTA_READONLY
    if percent >= storage.WARN:
        return QUOTA_WARNED
    return QUOTA_OK


def evaluate_quota_state(
    session: Session,
    deployment: DeploymentORM,
    *,
    tenant_db: PostgresAdminClient | None = None,
    settings: CaelusSettings | None = None,
    notify: bool = True,
    record: DeploymentDatabaseORM | None = None,
    status: DatabaseStatus | None = None,
    stored: DeploymentStorageORM | None = None,
) -> str:
    """Measure this deployment's database and apply the state it lands in.

    Shared by the reconcile (`notify=False`) and the quota tick, so read-only is
    re-asserted rather than cleared. The tick reads *status* and *stored* for all
    databases at once. If both are as they should be, this does nothing.
    """
    tenant_db, settings = _tenant_db_client(tenant_db, settings)
    record = record or get_record(session, deployment)
    if record is None:
        raise IntegrityException(
            f"Deployment {deployment.id} has no provisioned database to evaluate"
        )

    status = status or tenant_db.database_statuses([record.db_name]).get(record.db_name)
    if status is None:
        raise IntegrityException(f"Deployment {deployment.id}: {record.db_name} doesn't exist")

    allowance = resolve_quota_bytes(deployment, settings)
    size_bytes = status.size_bytes
    state = _state_for(storage.percent_full(size_bytes, allowance))
    previous = record.quota_state
    if (
        state == previous
        and state != QUOTA_BLOCKED  # Its sessions are ended on every pass.
        and (status.read_only, status.can_login) == _settings_for(state)
        and storage.is_recorded(
            deployment, StorageKind.DATABASE, size_bytes, None, stored, settings
        )
    ):
        return state

    # Read again, because the tick's copy is older: re-asserting LOGIN below
    # would undo a teardown.
    record = get_record(session, deployment)
    if record is None or record.purge_after is not None:
        return previous

    _apply_quota_state(tenant_db, record=record, state=state, status=status)

    now = _utcnow()
    record.quota_state = state
    if state == QUOTA_READONLY and previous != QUOTA_READONLY:
        record.readonly_at = now
    if state == QUOTA_BLOCKED and previous != QUOTA_BLOCKED:
        record.blocked_at = now
    storage.record(
        session, deployment, StorageKind.DATABASE, size_bytes, notify=notify, settings=settings
    )
    session.add(record)
    session.commit()

    if state != previous:
        logger.info(
            "Quota state changed deployment_id=%s database=%s %s -> %s size_bytes=%s "
            "allowance_bytes=%s",
            deployment.id,
            record.db_name,
            previous,
            state,
            size_bytes,
            allowance,
        )
    return state


def _settings_for(state: str) -> tuple[str | None, bool]:
    """The database's read-only setting and whether its role may log in."""
    return "on" if state in (QUOTA_READONLY, QUOTA_BLOCKED) else None, state != QUOTA_BLOCKED


def _apply_quota_state(
    tenant_db: PostgresAdminClient,
    *,
    record: DeploymentDatabaseORM,
    state: str,
    status: DatabaseStatus,
) -> None:
    """Make the cluster agree with the state just derived.

    Compared with the cluster rather than with the last state: an owner can
    change read-only on their own database.
    """
    read_only, can_login = _settings_for(state)

    if status.read_only != read_only:
        setting = "default_transaction_read_only"
        change = f"SET {setting} = {read_only}" if read_only else f"RESET {setting}"
        with tenant_db.session() as tenant_session:
            with tenant_session.as_role(record.role_name):
                tenant_session.execute(
                    f"ALTER DATABASE {{database}} {change}",
                    identifiers={"database": record.db_name},
                )

    if status.can_login != can_login:
        tenant_db.execute(
            f"ALTER ROLE {{role}} {'LOGIN' if can_login else 'NOLOGIN'}",
            identifiers={"role": record.role_name},
        )
    if state == QUOTA_BLOCKED:
        # NOLOGIN alone leaves already-authenticated pooler connections usable.
        tenant_db.terminate_backends(record.role_name)
