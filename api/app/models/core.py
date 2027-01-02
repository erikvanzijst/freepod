from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field as PydanticField, field_validator, model_serializer, model_validator
from sqlmodel import Field, SQLModel, Relationship
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Enum as SAEnum,
    ForeignKey,
    Identity,
    Integer,
    Index,
    JSON,
    PrimaryKeyConstraint,
    SmallInteger,
    Text,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)

from app.config import get_settings, get_static_url_base
from app.models.storage import StorageRead
from app.services.reconcile_constants import (
    DEPLOYMENT_STATUS_DELETED,
    DEPLOYMENT_STATUS_PROVISIONING,
    KEEP_DAYS,
    POWER_REASON_PAYMENT,
    POWER_REASONS,
    POWER_STATE_RUNNING,
    POWER_STATE_STOPPED,
    POWER_STATES,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UserBase(SQLModel):
    email: str


class UserORM(UserBase, table=True):
    __tablename__ = "user"
    __table_args__ = (
        Index(
            "uq_user_active",
            func.lower(Column("email")),
            unique=True,
            postgresql_where=Column("deleted_at").is_(None),
        ),
        Index(
            "uq_user_handle_active",
            func.lower(Column("handle")),
            unique=True,
            postgresql_where=Column("deleted_at").is_(None),
        ),
        Index(
            "uq_user_keycloak_subject_active",
            "keycloak_subject",
            unique=True,
            postgresql_where=Column("deleted_at").is_(None),
        ),
        CheckConstraint("spending_limit_cents > 0", name="ck_user_spending_limit_cents"),
        CheckConstraint(
            "mollie_customer_id IS NULL OR invoice_recipient IS NOT NULL",
            name="ck_user_mollie_customer_has_recipient",
        ),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    email: str = Field(nullable=False, unique=False)
    # The Keycloak subject this record is bound to: the identity join key, an
    # opaque string compared exactly. NULL until the record is adopted
    # (openspec caller-identity-resolution). Never read or set through the API.
    keycloak_subject: Optional[str] = Field(default=None, nullable=True)
    # A copy of Keycloak's `name` claim, refreshed from the caller's headers
    # (caller-identity-resolution). NULL until the edge first presents one.
    display_name: Optional[str] = Field(default=None, nullable=True)
    is_admin: bool = Field(default=False, nullable=False)
    # Terms of Service acceptance is a user-level fact recorded once, not per
    # deployment. Both are NULL until the user's first deployment records
    # consent. `tos_accepted_version` is the accepted ToS effective date
    # (YYYY-MM-DD, recorded verbatim as displayed); `tos_accepted_at` is the
    # instant of the click (a timestamp, the evidentiary value).
    tos_accepted_version: Optional[str] = Field(default=None, nullable=True)
    tos_accepted_at: Optional[datetime] = Field(default=None, nullable=True)
    handle: Optional[str] = Field(default=None, nullable=True)
    # Set once the account has a payment method.
    mollie_customer_id: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    invoice_recipient: Optional[dict[str, Any]] = Field(
        default=None, sa_column=Column(JSONB(none_as_null=True), nullable=True)
    )
    # Null for the default limit.
    spending_limit_cents: Optional[int] = Field(default=None, nullable=True)
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
    deployments: list["DeploymentORM"] = Relationship(back_populates="user")
    deleted_at: Optional[datetime] = Field(default=None)


class UserCreate(UserBase):
    pass


class UserRead(UserBase):
    id: int
    display_name: Optional[str] = None
    is_admin: bool
    handle: Optional[str] = None
    created_at: datetime


class TosAcceptanceCreate(SQLModel):
    """Request body for recording the current user's ToS acceptance."""
    model_config = ConfigDict(extra="forbid")
    # The ToS version (effective date) the user is accepting, as displayed to
    # them. Shape-validated here; the service additionally requires it to equal
    # the current version before recording.
    version: str

    @field_validator("version")
    @classmethod
    def _validate_version(cls, v: str) -> str:
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except (ValueError, TypeError):
            raise ValueError("version must be an ISO-8601 date (YYYY-MM-DD)")
        return v


class TosAcceptanceRead(SQLModel):
    """The current user's ToS acceptance status. `version` is null until the
    user has accepted; this resource is always readable (a 200 status document,
    not a 404-when-absent).

    `current_version` is the version the platform currently requires
    (`settings.current_tos_version`) and is always present, so non-browser
    clients — which have no bundled ToS document to parse an effective date
    from — can learn which version to submit. It is independent of `version`:
    the two differ whenever the terms have changed since the user accepted.
    """
    version: Optional[str] = None
    accepted_at: Optional[datetime] = None
    current_version: str


class HandleClaim(SQLModel):
    """Request body for claiming the current user's handle."""
    model_config = ConfigDict(extra="forbid")
    handle: str


class HandleRead(SQLModel):
    """The handle an account holds. `handle` and `suffix` are null until it
    claims one; this resource is always readable, so "not claimed yet" is a 200
    rather than a 404.

    `suffix` is the exact text that follows an application label in this
    account's hostnames (`-<handle>.<tenant domain>`). Clients use it as opaque
    text rather than composing it.

    `domain` is the tenant domain, reported whether or not a handle is held,
    because a client offering the claim has to render it before there is a
    handle to compose with.
    """
    handle: Optional[str] = None
    suffix: Optional[str] = None
    domain: str


class ProductVisibility(StrEnum):
    """Whether a product is offered to end users.

    Runtime state, deliberately independent of curation: a catalog-managed
    product may be hidden, and a database-authored one may be public. New
    products start ADMIN so onboarding is never visible before it is ready.
    UNLISTED is PUBLIC to the API; only the storefront leaves it out.
    """

    PUBLIC = "public"
    UNLISTED = "unlisted"
    ADMIN = "admin"


# ---------------------------------------------------------------------------
# Store-listing content (product-listing-metadata)
# ---------------------------------------------------------------------------


LISTING_LINK_KINDS = ("website", "docs", "source", "releases", "ios", "android")
ListingLinkKind = Literal["website", "docs", "source", "releases", "ios", "android"]
ScreenshotForm = Literal["desktop", "mobile"]


def _require_https(url: str, what: str) -> str:
    if not url.startswith("https://") or len(url) <= len("https://"):
        raise ValueError(f"{what} '{url}' must be an absolute https:// URL")
    return url


class ListingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListingFeature(ListingModel):
    title: str = PydanticField(min_length=1)
    body: str = PydanticField(min_length=1)
    # A key into the UI's icon set; an unknown key renders a generic icon.
    icon: str = PydanticField(min_length=1)


class ListingLink(ListingModel):
    label: str = PydanticField(min_length=1)
    href: str
    kind: ListingLinkKind

    @field_validator("href")
    @classmethod
    def _https(cls, v: str) -> str:
        return _require_https(v, "link href")


class ScreenshotCredit(ListingModel):
    text: str = PydanticField(min_length=1)
    href: str | None = None

    @field_validator("href")
    @classmethod
    def _https(cls, v: str | None) -> str | None:
        return v if v is None else _require_https(v, "credit href")


class StoredScreenshot(ListingModel):
    """A materialized screenshot as stored on the product row."""

    # Static-storage path of the full-size rendition; the thumbnail sits next
    # to it (see `screenshot_thumbnail_path`).
    path: str
    caption: str = PydanticField(min_length=1)
    form: ScreenshotForm
    credit: ScreenshotCredit | None = None


def screenshot_thumbnail_path(path: str) -> str:
    stem, dot, ext = path.rpartition(".")
    return f"{stem}-thumb{dot}{ext}" if dot else f"{path}-thumb"


class ProductBase(SQLModel):
    name: str
    tagline: str | None = None
    # The long description, as Markdown.
    description: str | None = None
    template_id: Optional[int] = None
    category: str | None = None
    replaces: str | None = None
    visibility: ProductVisibility = ProductVisibility.ADMIN


class ProductORM(ProductBase, table=True):
    __tablename__ = "product"
    __table_args__ = (
        Index(
            "uq_product_name_active",
            func.lower(Column("name")),
            unique=True,
            postgresql_where=Column("deleted_at").is_(None),
        ),
        Index(
            "uq_product_slug_active",
            "slug",
            unique=True,
            postgresql_where=Column("deleted_at").is_(None),
        ),
        CheckConstraint("typical_cost_cents > 0", name="ck_product_typical_cost_cents"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str = Field()
    # The stable key joining this row to its `products/catalog/<slug>/` folder,
    # deliberately independent of `name` so renaming a product does not
    # orphan its catalog entry. Null for database-authored products.
    slug: Optional[str] = Field(default=None, nullable=True)
    # Whether the catalog owns this product. Written *only* by the
    # CatalogReconciler, derived from catalog file presence, so the file and
    # the flag cannot disagree.
    curated: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    # The product's canonical template used for new deployments:
    template_id: Optional[int] = Field(
        default=None, foreign_key="product_template_version.id", index=True
    )
    # Relative path to product icon under STATIC_PATH (e.g., "icons/<sha1>.png")
    rel_icon_path: Optional[str] = Field(default=None, nullable=True)
    license: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    # Listing lists, always read and written whole, so JSON rather than tables.
    features: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, server_default=text("'[]'")),
    )
    links: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, server_default=text("'[]'")),
    )
    # Written only by the catalog reconciler; see StoredScreenshot.
    screenshots: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, server_default=text("'[]'")),
    )
    visibility: ProductVisibility = Field(
        default=ProductVisibility.ADMIN,
        sa_column=Column(
            SAEnum(ProductVisibility, values_callable=lambda e: [m.value for m in e]),
            nullable=False,
            server_default=ProductVisibility.ADMIN.value,
        ),
    )
    # Whether the monthly free allowance pays for this product's apps.
    free_allowance: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
    )
    # Shown to people, never used for a bill. Written only by the catalog reconciler.
    typical_cost_cents: Optional[int] = Field(default=None, nullable=True)
    # The claim that an app's disk limit is for, with `{release}` for the release's
    # name. Null when its apps have no disk. Written only by the catalog reconciler.
    disk_claim: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    # Whether the owner of an app may give it a name, description and icon of its own.
    # Written only by the catalog reconciler.
    own_identity: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    template: "ProductTemplateVersionORM" = Relationship(
        back_populates="products",
        sa_relationship_kwargs={"foreign_keys": "ProductORM.template_id", "lazy": "joined"},
    )
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
    templates: list["ProductTemplateVersionORM"] = Relationship(
        back_populates="product",
        sa_relationship_kwargs={"foreign_keys": "ProductTemplateVersionORM.product_id"},
    )
    deleted_at: Optional[datetime] = Field(default=None)


class ProductCreate(ProductBase):
    # `slug`, `curated` and `screenshots` are reconciler-owned, so an attempt to
    # set them out of band is rejected rather than silently ignored.
    model_config = ConfigDict(extra="forbid")
    license: str | None = None
    features: list[ListingFeature] = PydanticField(default_factory=list)
    links: list[ListingLink] = PydanticField(default_factory=list)


class ProductUpdate(SQLModel):
    model_config = ConfigDict(extra="forbid")
    id: Optional[int] = None
    name: str | None = None
    template_id: Optional[int] = None
    description: str | None = None
    category: str | None = None
    replaces: str | None = None
    visibility: ProductVisibility | None = None
    tagline: str | None = None
    license: str | None = None
    features: list[ListingFeature] | None = None
    links: list[ListingLink] | None = None


class ProductReadBase(ProductBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    icon_url: Optional[str] = None
    # Read-only projections of the reconciler-owned columns; the admin UI
    # branches on `curated` to render catalog-managed products read-only.
    slug: Optional[str] = None
    curated: bool = False
    typical_cost_cents: Optional[int] = None

    @model_validator(mode="before")
    @classmethod
    def _compute_icon_url(cls, data: Any) -> Any:
        return _with_icon_url(cls, data)


def _with_icon_url(cls: type[SQLModel], data: Any) -> Any:
    """Derive icon_url from rel_icon_path when serializing from ORM."""
    from app.config import get_static_url_base

    if isinstance(data, dict):
        rel = data.get("rel_icon_path")
    else:
        rel = getattr(data, "rel_icon_path", None)
    if rel:
        if isinstance(data, dict):
            data.setdefault("icon_url", f"{get_static_url_base()}/{rel}")
        else:
            # For ORM objects, we need to return a dict so we can inject icon_url
            d = {k: getattr(data, k) for k in cls.model_fields if hasattr(data, k)}
            d["icon_url"] = f"{get_static_url_base()}/{rel}"
            return d
    return data


class ProductSummary(SQLModel):
    """A product nested inside another resource: just enough to name and show it."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: Optional[str] = None
    icon_url: Optional[str] = None
    tagline: Optional[str] = None
    template_id: Optional[int] = None
    # Whether its apps' owners may change their name, description and icon.
    own_identity: bool = False

    @model_validator(mode="before")
    @classmethod
    def _compute_icon_url(cls, data: Any) -> Any:
        return _with_icon_url(cls, data)


class ProductRead(ProductReadBase):
    template: Optional["ProductTemplateVersionRead"]


class ProductTemplateVersionBase(SQLModel):
    product_id: int
    chart_ref: str = None
    chart_version: str = None
    chart_digest: Optional[str] = None
    system_values_json: Optional[dict[str, Any]] = None
    values_schema_json: Optional[dict[str, Any]] = None


class ProductTemplateVersionORM(ProductTemplateVersionBase, table=True):
    __tablename__ = "product_template_version"
    __table_args__ = (
        # Serves the per-version `min(created_at)` behind availability dates.
        Index("ix_product_template_version_product_version", "product_id", "version"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    chart_ref: str
    chart_version: str
    system_values_json: Optional[dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    values_schema_json: Optional[dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    product_id: int = Field(
        sa_column=Column(Integer, ForeignKey("product.id"), nullable=False, index=True)
    )
    # The git commit whose catalog produced this row, stamped once on insert by
    # the reconciler. Audit metadata only: deliberately absent from the create
    # and read schemas, never read by application logic, and never part of
    # template matching (a null value simply means "not catalog-produced").
    catalog_commit: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    # The upstream version this row deploys, stamped by the catalog reconciler
    # from the document's `upstream` block. Metadata, never part of matching.
    version: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    product: ProductORM = Relationship(
        back_populates="templates",
        sa_relationship_kwargs={"foreign_keys": "ProductTemplateVersionORM.product_id", "lazy": "joined"},
    )
    products: list["ProductORM"] = Relationship(
        back_populates="template", sa_relationship_kwargs={"foreign_keys": "ProductORM.template_id"}
    )
    deployments: list["DeploymentORM"] = Relationship(
        back_populates="applied_template",
        sa_relationship_kwargs={"foreign_keys": "DeploymentORM.applied_template_id"},
    )
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
    deleted_at: Optional[datetime] = Field(default=None)


class ProductReleaseORM(SQLModel, table=True):
    """User-facing release notes for one product version, synced by the catalog
    reconciler from the product's `releases.yaml`."""

    __tablename__ = "product_release"
    __table_args__ = (
        UniqueConstraint("product_id", "version", name="uq_product_release_product_version"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    product_id: int = Field(sa_column=Column(Integer, ForeignKey("product.id"), nullable=False))
    version: str = Field(sa_column=Column(Text(), nullable=False))
    notes: str = Field(sa_column=Column(Text(), nullable=False))
    # Order in the releases file, 0 being the newest.
    position: int = Field(sa_column=Column(Integer, nullable=False))
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=_utcnow, nullable=False)


class ScreenshotRead(SQLModel):
    thumbnail_url: str
    url: str
    caption: str
    form: ScreenshotForm
    credit: Optional[ScreenshotCredit] = None


class ProductListingRead(SQLModel):
    """The store-listing content of one product, served apart from product reads."""

    product_id: int
    license: Optional[str] = None
    features: list[ListingFeature] = PydanticField(default_factory=list)
    links: list[ListingLink] = PydanticField(default_factory=list)
    screenshots: list[ScreenshotRead] = PydanticField(default_factory=list)
    version: Optional[str] = None
    version_available_at: Optional[datetime] = None
    # What the app costs in a typical month, excluding VAT.
    typical_cost_cents: Optional[int] = None
    free_allowance: bool = True


class ProductReleaseRead(SQLModel):
    version: str
    notes: str
    available_at: Optional[datetime] = None


class ProductTemplateVersionCreate(ProductTemplateVersionBase):
    product_id: Optional[int] = None


class ProductTemplateVersionRead(ProductTemplateVersionBase):
    id: Optional[int]
    created_at: datetime
    version: Optional[str] = None
    product: ProductSummary


# ---------------------------------------------------------------------------
# Deployment vars: the wire shape
# ---------------------------------------------------------------------------
#
# Declared ahead of the deployment models because the deployment and release
# read models both carry vars. The tables themselves are further down.


class VarWrite(SQLModel):
    """One entry in a var write.

    `value` is deliberately three-valued, and the three states are all
    distinct: a string sets it, an explicit `null` deletes the key, and the
    field being **absent** means "leave this key's value unchanged". The last
    is what makes a read's output safely writable -- a sensitive var is read
    back without its `value`, so a client that round-trips the response
    neither wipes nor re-submits a secret it cannot see.

    Absence is read from `model_fields_set`, so this model must not be
    constructed with `value=None` to mean "unchanged".
    """

    value: Optional[str] = None
    sensitive: Optional[bool] = None


class VarsWrite(SQLModel):
    """The body of a vars write: the same shape every read returns."""

    vars: dict[str, VarWrite] = Field(default_factory=dict)


class VarWriter(SQLModel):
    """Who last wrote a var."""
    id: int
    email: Optional[str] = None


class VarRead(SQLModel):
    """One var as it is reported. A sensitive var carries no `value`."""

    value: Optional[str] = None
    sensitive: bool = False
    updated_at: datetime
    updated_by: VarWriter

    @model_serializer(mode="wrap")
    def _omit_sensitive_value(self, handler):  # type: ignore[no-untyped-def]
        """Drop `value` for a sensitive var, structurally.

        Not a mask, which invites a caller to write it back verbatim, and not
        a null, which is how a caller *deletes* a key -- a client that
        round-tripped a read would delete every secret it could not read.

        Enforced in the serializer rather than at each call site because the
        rule has to hold on every read there will ever be: the collection, a
        single var, a deployment read, a release read.
        """
        data = handler(self)
        if self.sensitive:
            data.pop("value", None)
        return data


class VarsRead(SQLModel):
    """A deployment's vars, with whether a rollout would change the pod."""

    vars: dict[str, VarRead] = Field(default_factory=dict)
    pending: bool = False


# ---------------------------------------------------------------------------
# Deployment
# ---------------------------------------------------------------------------


class DeploymentBase(SQLModel):
    desired_template_id: int
    user_id: int
    user_values_json: Optional[dict[str, Any]] = Field(default=None)


class DeploymentORM(DeploymentBase, table=True):
    __tablename__ = "deployment"
    __table_args__ = (
        Index(
            "uq_deployment_active",
            "user_id",
            func.lower(Column("hostname")),
            "desired_template_id",
            unique=True,
            postgresql_where=Column("status") != DEPLOYMENT_STATUS_DELETED,
        ),
        Index(
            "uq_hostname_active",
            func.lower(Column("hostname")),
            unique=True,
            postgresql_where=Column("status") != DEPLOYMENT_STATUS_DELETED,
        ),
        Index(
            "uq_deployment_namespace",
            "namespace",
            unique=True,
        ),
        Index(
            "uq_deployment_display_name",
            "user_id",
            func.lower(Column("display_name")),
            unique=True,
            postgresql_where=Column("status") != DEPLOYMENT_STATUS_DELETED,
        ),
        CheckConstraint("disk_limit_bytes > 0", name="ck_deployment_disk_limit_bytes"),
        CheckConstraint("database_limit_bytes > 0", name="ck_deployment_database_limit_bytes"),
        CheckConstraint("object_limit_bytes > 0", name="ck_deployment_object_limit_bytes"),
    )

    id: UUID = Field(default_factory=uuid4, sa_column=Column(Uuid, primary_key=True))
    user_id: int = Field(foreign_key="user.id", index=True)
    desired_template_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("product_template_version.id"),
            nullable=False,
            index=True,
        ),
    )
    applied_template_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("product_template_version.id"),
            nullable=True,
            index=True,
        ),
    )
    # ── Release pointers ──────────────────────────────────────────────────
    #
    # The reference between `deployment` and `deployment_release` is mutual,
    # and under immediate constraints neither row could be inserted first:
    # the deployment would violate this NOT NULL, and the release would
    # violate its `deployment_id` FK. Both primary keys are Python-generated
    # `uuid4`, so both ids are known before either INSERT; the deployment is
    # therefore inserted with `desired_release_id` already set, the release
    # second, and DEFERRABLE INITIALLY DEFERRED defers the check to COMMIT.
    #
    # `use_alter` is what makes that work mechanically. It lifts these two
    # FKs out of the table dependency graph, which would otherwise be cyclic
    # -- breaking both `create_all`'s DDL ordering and SQLAlchemy's flush
    # ordering, and leaving `deployment_release.deployment_id` as the only
    # edge, which orders the INSERTs exactly as above.
    #
    # Deferred NO ACTION also replaces the `ON DELETE SET NULL` that would
    # otherwise be reached for, and which would contradict the NOT NULL: a
    # hard delete drops both rows in one transaction and the deferred check
    # sees neither.
    #
    # NOT NULL: every deployment is created together with its first release,
    # and the migration backfills one for every deployment that predates the
    # ledger. A deployment without a release it wants to be running is not a
    # state the system has.
    desired_release_id: UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey(
                "deployment_release.id",
                name="fk_deployment_desired_release_id",
                use_alter=True,
                deferrable=True,
                initially="DEFERRED",
            ),
            nullable=False,
            index=True,
        ),
    )
    applied_release_id: Optional[UUID] = Field(
        default=None,
        sa_column=Column(
            Uuid,
            ForeignKey(
                "deployment_release.id",
                name="fk_deployment_applied_release_id",
                use_alter=True,
                deferrable=True,
                initially="DEFERRED",
            ),
            nullable=True,
            index=True,
        ),
    )
    applied_release: Optional["DeploymentReleaseORM"] = Relationship(
        sa_relationship_kwargs={
            "viewonly": True,
            "lazy": "joined",
            "foreign_keys": "DeploymentORM.applied_release_id",
        }
    )
    desired_release: Optional["DeploymentReleaseORM"] = Relationship(
        sa_relationship_kwargs={
            "viewonly": True,
            "lazy": "joined",
            "foreign_keys": "DeploymentORM.desired_release_id",
        }
    )
    # ── Power pointers ────────────────────────────────────────────────────
    #
    # Null means running, so neither needs a backfill or a deferred check:
    # the power row is inserted first and the pointer moved after it.
    # `use_alter` keeps the mutual reference out of the table dependency
    # graph, as for the release pointers. The power service moves `desired`
    # forward; the reconciler moves `applied` to it on success, and `desired`
    # back to `applied` on failure.
    desired_power_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("deployment_power.id", name="fk_deployment_desired_power_id", use_alter=True),
            nullable=True,
        ),
    )
    applied_power_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("deployment_power.id", name="fk_deployment_applied_power_id", use_alter=True),
            nullable=True,
        ),
    )
    desired_power: Optional["DeploymentPowerORM"] = Relationship(
        sa_relationship_kwargs={
            "viewonly": True,
            "lazy": "joined",
            "foreign_keys": "DeploymentORM.desired_power_id",
        }
    )
    applied_power: Optional["DeploymentPowerORM"] = Relationship(
        sa_relationship_kwargs={
            "viewonly": True,
            "lazy": "joined",
            "foreign_keys": "DeploymentORM.applied_power_id",
        }
    )
    hostname: Optional[str] = Field(
        default=None, sa_column=Column(String(), nullable=True, index=True)
    )
    # The generated release name; reads report `display_name` as `name`
    # (deployment-naming).
    name: str = Field(sa_column=Column(String(), nullable=False, index=True))
    display_name: str = Field(sa_column=Column(String(), nullable=False))
    description: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    rel_icon_path: Optional[str] = Field(default=None, nullable=True)
    icon_source_sha256: Optional[str] = Field(default=None, nullable=True)
    managed_fields: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSON, nullable=False, server_default=text("'[]'")),
    )
    namespace: str = Field(sa_column=Column(String(), nullable=False, index=True))
    user_values_json: Optional[dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    # Set at create, never through the API (openspec deployment-storage-class D1).
    storage_class: Optional[str] = Field(default=None, nullable=True)
    status: str = Field(default=DEPLOYMENT_STATUS_PROVISIONING, nullable=False, index=True)
    generation: int = Field(default=1, nullable=False)
    last_error: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    last_reconcile_at: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
    deleted_at: Optional[datetime] = Field(default=None)
    reconcile_jobs: list["DeploymentReconcileJobORM"] = Relationship(back_populates="deployment")
    user: UserORM = Relationship(back_populates="deployments", sa_relationship_kwargs={"lazy": "joined"})
    desired_template: Optional[ProductTemplateVersionORM] = Relationship(
        sa_relationship_kwargs={"foreign_keys": "DeploymentORM.desired_template_id", "lazy": "joined"}
    )
    applied_template: Optional[ProductTemplateVersionORM] = Relationship(
        sa_relationship_kwargs={"foreign_keys": "DeploymentORM.applied_template_id", "lazy": "joined"}
    )
    # ── Storage limits ────────────────────────────────────────────────────
    #
    # What the deployment may store. Null for the database and the objects is
    # the platform's default; null for the disk leaves the size to the chart.
    disk_limit_bytes: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )
    database_limit_bytes: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )
    object_limit_bytes: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )

    @property
    def power(self) -> "DeploymentPowerRead":
        desired = self.desired_power
        applied = self.applied_power
        read = DeploymentPowerRead(
            desired=desired.state if desired is not None else POWER_STATE_RUNNING,
            applied=applied.state if applied is not None else POWER_STATE_RUNNING,
            reason=desired.reason if desired is not None and desired.state == POWER_STATE_STOPPED else None,
        )
        if desired is not None and read.reason == POWER_REASON_PAYMENT:
            held = desired.created_at.date()
            if self.desired_template.product.free_allowance:
                read.starts_again_at = date(held.year + held.month // 12, held.month % 12 + 1, 1)
            else:
                read.kept_until = held + timedelta(days=KEEP_DAYS)
        return read


_BUILD_ID_FIELD_DESCRIPTION = (
    "Build this rollout deploys, recorded on the release for provenance. "
    "Optional; it must be this deployment's own, and its image still "
    "retained (code `image_not_retained` otherwise: rebuild). Omitted on an "
    "update, the applied release's build carries over while its image is "
    "still among the user values; an explicit null records no build."
)


_VARS_FIELD_DESCRIPTION = (
    "Runtime configuration for the pod, in the same shape the vars endpoints "
    "use. Write-only: it appears on no read model, and a sensitive value "
    "cannot be read back through any endpoint. Merged into the deployment's "
    "existing vars, never replacing them."
)


_NAME_FIELD_DESCRIPTION = (
    "The deployment's own name: 1 to 100 characters after trimming, no "
    "control characters, unique among the owner's live deployments ignoring "
    "case (code `name_in_use` otherwise). Defaults on create to the product's "
    "name, suffixed ` 2`, ` 3`... while taken."
)
_DESCRIPTION_FIELD_DESCRIPTION = (
    "The deployment's own description, at most 500 characters; null clears "
    "it, so the product's shows again."
)
_ICON_FIELD_DESCRIPTION = (
    "The deployment's own icon: a base64 PNG, JPEG or WebP image of at most "
    "256 KiB, stored re-encoded; null clears it. Omitted, it is unchanged."
)
_MANAGED_FIELDS_DESCRIPTION = (
    "The top-level keys a project file manages: `name`, `description`, "
    "`icon`, or top-level chart properties. Sets the list when carried. A "
    "request without it may not change a managed value (code "
    "`managed_by_project_file`)."
)


class DeploymentCreate(DeploymentBase):
    model_config = ConfigDict(extra="forbid")
    user_values_json: dict[str, Any] = Field(default=dict())
    user_id: Optional[int] = None
    build_id: Optional[UUID] = Field(
        default=None, description=_BUILD_ID_FIELD_DESCRIPTION
    )
    vars: dict[str, VarWrite] = Field(
        default_factory=dict, description=_VARS_FIELD_DESCRIPTION
    )
    name: Optional[str] = Field(default=None, description=_NAME_FIELD_DESCRIPTION)
    description: Optional[str] = Field(default=None, description=_DESCRIPTION_FIELD_DESCRIPTION)
    icon: Optional[str] = Field(default=None, description=_ICON_FIELD_DESCRIPTION)
    managed_fields: Optional[list[str]] = Field(default=None, description=_MANAGED_FIELDS_DESCRIPTION)


class DeploymentUpdate(SQLModel):
    model_config = ConfigDict(extra="forbid")
    id: Optional[UUID] = None
    user_id: Optional[int] = None
    desired_template_id: Optional[int] = Field(
        default=None,
        description="The template version to move to; defaults to the current one.",
    )
    user_values_json: Optional[dict[str, Any]] = Field(default=None)
    build_id: Optional[UUID] = Field(
        default=None, description=_BUILD_ID_FIELD_DESCRIPTION
    )
    vars: dict[str, VarWrite] = Field(
        default_factory=dict, description=_VARS_FIELD_DESCRIPTION
    )
    name: Optional[str] = Field(default=None, description=_NAME_FIELD_DESCRIPTION)
    description: Optional[str] = Field(default=None, description=_DESCRIPTION_FIELD_DESCRIPTION)
    icon: Optional[str] = Field(default=None, description=_ICON_FIELD_DESCRIPTION)
    managed_fields: Optional[list[str]] = Field(default=None, description=_MANAGED_FIELDS_DESCRIPTION)


class DeploymentAuthRead(SQLModel):
    """Sign in with Freepod as the serving release configures it, defaults
    applied, the same way for every product (app-access-list)."""

    enabled: bool
    protocol: str
    access: str
    # How many people are on the access list; `None` unless `access` is `listed`.
    listed_count: Optional[int] = None


class DeploymentPowerRead(SQLModel):
    """Whether the deployment's workloads run: what it asks for, and what the
    last successful reconcile applied. Desired and applied differ while a
    stop or start is in progress."""

    desired: Literal["running", "stopped"]
    applied: Literal["running", "stopped"]
    # Why the desired power is `stopped`; null while it is `running`.
    reason: Optional[Literal["manual", "payment", "maintenance"]] = None
    # While it is stopped for `payment`, one of these three, as days in UTC: when it starts
    # again by itself, when its owner, who had stopped it, can start it again, or the last
    # day on which it is kept.
    starts_again_at: Optional[date] = None
    can_start_at: Optional[date] = None
    kept_until: Optional[date] = None


class DeploymentRead(DeploymentBase):
    id: UUID
    created_at: datetime
    user: UserRead
    hostname: Optional[str] = None
    desired_template: ProductTemplateVersionRead
    applied_template: Optional[ProductTemplateVersionRead]
    applied_release: Optional["DeploymentReleaseRead"] = None
    # The owner's name (`display_name`), never the release name.
    name: str
    # The deployment's own; null where the product's applies.
    description: Optional[str] = None
    icon_url: Optional[str] = None
    managed_fields: list[str] = Field(default_factory=list)
    namespace: str
    status: str
    generation: int = Field(default=1)
    last_error: Optional[str] = None
    last_reconcile_at: Optional[datetime] = None
    # Head -- the deployment's *desired* runtime configuration, which is what
    # `user_values_json` beside it reports too. Not the applied release's
    # snapshot: one response mixing desired chart values with applied runtime
    # values is the confusion `pending` exists to expose.
    #
    # `None` means "not reported", which is what the deployment *list*
    # returns: head is a query per deployment and no caller reads vars from a
    # listing. An empty object means the deployment genuinely has none.
    vars: Optional[dict[str, VarRead]] = None
    # True when rolling out would change the running pod's environment,
    # measured against the *applied* release and never the desired one.
    pending: Optional[bool] = None
    # `None` when no release is serving yet.
    auth: Optional[DeploymentAuthRead] = None
    power: DeploymentPowerRead
    # Each kind of storage that the app has, in the order disk, database, objects.
    storage: list[StorageRead] = Field(default_factory=list)
    # What a token issued now would carry: the desired template's grant.
    api_scopes: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _identity(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return data
        from app.services.deployment_credentials import grant

        d = {k: getattr(data, k) for k in cls.model_fields if k != "name" and hasattr(data, k)}
        d["name"] = data.display_name
        template = data.desired_template
        d["api_scopes"] = grant(template.system_values_json) if template is not None else []
        if data.rel_icon_path:
            d["icon_url"] = f"{get_static_url_base()}/{data.rel_icon_path}"
        return d


class SftpCredentialsRead(SQLModel):
    """SFTP connection details for a deployment with file access.

    host/port are the user-facing platform endpoint (from settings) and
    `username` is the deployment's id, which is what the SSH edge matches a
    connection on. Serving this reads nothing from the deployment's namespace.
    """

    host: str
    port: int
    username: str
    auth_method: str = "publickey"
    account_has_ssh_key: bool


class SshEdgeRead(SQLModel):
    """How to reach this environment's SSH edge, and how to verify it.

    `host` and `port` are the user-facing edge values, the same ones the SFTP
    credentials endpoint reports -- one fact, two readers. `host_key` maps each
    OpenSSH key type the edge presents to its base64 public key, preferred
    first, so a client can pin the edge in its own known_hosts rather than
    trusting whatever answers on first use. An environment that has not
    configured a key reports an empty mapping.
    """

    host_key: dict[str, str]
    host: str
    port: int


class DeploymentDatabaseRead(SQLModel):
    """A deployment's database: which one it is, its credential, and its health.

    `password` is `None` and `password_withheld` is True for a reader who is
    not the owner. The flag is what keeps "withheld" distinguishable from
    "absent", so a client is never left guessing which it is looking at.

    `size_bytes` and `measured_at` come from the housekeeping sweep, not from
    this read: a figure here is as old as the last tick, which is why its time
    travels with it. Both are `None` on a database that has never been
    measured, which is not the same as one measured at zero.
    """

    host: str
    port: int
    database: str
    role: str
    password: Optional[str] = None
    password_withheld: bool = False
    quota_state: str
    allowance_bytes: int
    size_bytes: Optional[int] = None
    measured_at: Optional[datetime] = None


class BucketUsageRead(SQLModel):
    """A bucket's usage and the limits the object store enforces on it.

    Read from Garage at request time, so it is current rather than swept.
    """

    bytes: int
    objects: int
    max_size_bytes: Optional[int] = None
    max_objects: Optional[int] = None


class DeploymentBucketRead(SQLModel):
    """A deployment's bucket: which one it is, where it is served, its credential.

    `secret_access_key` is `None` and `secret_withheld` is True for a reader who
    is not the owner, as with a database password. `usage` is `None` when the
    caller did not ask for it, which keeps "not requested" distinguishable from
    an empty bucket.
    """

    bucket: str
    endpoint: str
    region: str
    access_key_id: str
    secret_access_key: Optional[str] = None
    secret_withheld: bool = False
    usage: Optional[BucketUsageRead] = None


class DeploymentCreateResponse(SQLModel):
    """Envelope returned by the deployment creation endpoint only."""
    deployment: DeploymentRead


# ---------------------------------------------------------------------------
# Deployment release
# ---------------------------------------------------------------------------
#
# A release is the record of *one rollout* of a deployment. It is created by
# the request that asks for the rollout -- POST/PUT /deployments, in the same
# transaction as the deployment write -- and completed later by the reconciler
# that applies it. The reconciler never creates one.
#
# No column is ever revised. The request writes identity and intent
# (`number`, `template_id`, `build_id`, `values_json`, `created_at`); the
# reconciler writes outcome (`started_at`, `ended_at`, `error`,
# `helm_revision`). `started_at` is write-if-null so that a lease reclaim
# after a worker died mid-Helm still records when work *first* began -- how
# many attempts there were is `deployment_reconcile_job.attempt`, not
# something to infer from here.


class ReleaseStatus(StrEnum):
    """A release's status, always derived and never stored.

    Liveness is the opposite case and is *not* here: a release is live iff
    it is `deployment.applied_release_id`, which the reconciler writes when
    it succeeds. That is a recorded action, not an observation, so storing it
    costs one column and no subquery.
    """

    QUEUED = "queued"
    IN_FLIGHT = "in_flight"
    ABANDONED = "abandoned"
    FAILED = "failed"
    SUCCEEDED = "succeeded"


class DeploymentReleaseBase(SQLModel):
    deployment_id: UUID
    number: int
    template_id: int


class DeploymentReleaseORM(DeploymentReleaseBase, table=True):
    __tablename__ = "deployment_release"
    __table_args__ = (
        # Structural, not incidental: `number` is assigned as max+1 per
        # deployment, which is safe only because `enqueue_job` rejects a
        # second open job and `update_deployment` requires ready/error.
        # The constraint is what makes that a guarantee rather than a habit.
        UniqueConstraint("deployment_id", "number", name="uq_release_number"),
    )

    id: UUID = Field(default_factory=uuid4, sa_column=Column(Uuid, primary_key=True))
    number: int = Field(sa_column=Column(Integer, nullable=False))
    deployment_id: UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey("deployment.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    template_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("product_template_version.id"),
            nullable=False,
        )
    )
    # Nullable and routinely null: builds exist only for products that deploy
    # tenant-supplied code, so a null here is a curated product, not an
    # incomplete record.
    build_id: Optional[UUID] = Field(
        default=None,
        sa_column=Column(
            Uuid,
            ForeignKey("build.id"),
            nullable=True,
            index=True,
        ),
    )
    # The *user* values, not the merged values. System overrides do not exist
    # yet at request time and are largely per-apply platform detail; the user
    # values are the intent, and are what comparing two releases would need.
    values_json: Optional[dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
    # `lazy="raise"`: readers must ask for it with `joinedload`. Not imported --
    # `models/build.py` imports this module; the registry resolves the name.
    build: Optional["BuildORM"] = Relationship(  # noqa: F821
        sa_relationship_kwargs={"viewonly": True, "lazy": "raise"}
    )

    # ── Written by the reconciler, once each ──────────────────────────────
    started_at: Optional[datetime] = Field(default=None, nullable=True)
    ended_at: Optional[datetime] = Field(default=None, nullable=True)
    error: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))
    helm_revision: Optional[int] = Field(default=None, nullable=True)

    @property
    def status(self) -> ReleaseStatus:
        """Derive the release's status from the three outcome columns.

        A release that has been created but not yet applied is QUEUED rather
        than missing or erroneous.

        IN_FLIGHT becomes ABANDONED once work has been in flight for longer
        than the reconcile job lease, because past that point another worker
        is entitled to steal the job and the one that held it is presumed
        dead. The lease is the right threshold rather than HELM_TIMEOUT_SEC:
        a reconcile may legitimately spend the full Helm budget, and the
        lease is already tuned to sit above it.
        """
        if self.started_at is None:
            return ReleaseStatus.QUEUED
        if self.ended_at is None:
            started = self.started_at
            # Postgres hands back naive datetimes for a plain DateTime column
            # while `_utcnow()` writes aware ones; comparing the two raises.
            if started.tzinfo is None:
                started = started.replace(tzinfo=UTC)
            lease = timedelta(seconds=get_settings().reconcile_job_lease_seconds)
            if datetime.now(UTC) - started > lease:
                return ReleaseStatus.ABANDONED
            return ReleaseStatus.IN_FLIGHT
        return ReleaseStatus.FAILED if self.error else ReleaseStatus.SUCCEEDED


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class DeploymentPowerORM(SQLModel, table=True):
    """One requested power change: append-only intent, and the reconciler's
    outcome of applying it (deployment-power-data-model)."""

    __tablename__ = "deployment_power"
    __table_args__ = (
        CheckConstraint(_in("state", POWER_STATES), name="ck_deployment_power_state"),
        CheckConstraint(_in("reason", POWER_REASONS), name="ck_deployment_power_reason"),
        Index("ix_deployment_power_deployment", "deployment_id", "id"),
    )

    id: Optional[int] = Field(default=None, sa_column=Column(Integer, primary_key=True))
    deployment_id: UUID = Field(
        sa_column=Column(Uuid, ForeignKey("deployment.id", ondelete="CASCADE"), nullable=False)
    )
    state: str = Field(sa_column=Column(String(), nullable=False))
    reason: str = Field(sa_column=Column(String(), nullable=False))
    # Null for the platform, which is also what `caelus` records.
    actor_user_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("user.id"), nullable=True)
    )
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)

    # ── Written by the reconciler: started write-if-null, the rest once ───
    started_at: Optional[datetime] = Field(default=None, nullable=True)
    ended_at: Optional[datetime] = Field(default=None, nullable=True)
    error: Optional[str] = Field(default=None, sa_column=Column(Text(), nullable=True))


class DeploymentReleaseRead(DeploymentReleaseBase):
    id: UUID
    build_id: Optional[UUID] = None
    values_json: Optional[dict[str, Any]] = None
    # The vars frozen onto this release when it was created, which is what
    # makes it reproducible: later writes and deletions do not change it.
    # `None` means "not reported" -- the release listing answers in one
    # statement whatever the number of releases, and does not fan out into
    # each release's snapshot.
    vars: Optional[dict[str, VarRead]] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    error: Optional[str] = None
    helm_revision: Optional[int] = None
    # Derived on read from the property above; there is no column behind it.
    status: ReleaseStatus


class DeploymentReleaseWithBuildRead(DeploymentReleaseRead):
    """A release read as a resource, with its build inlined.

    Kept distinct from `DeploymentReleaseRead`, which is what
    `DeploymentRead.applied_release` uses: deployment queries carry no
    `joinedload`, so a `build` field there would raise.
    """

    build: Optional["BuildRead"] = None


# ---------------------------------------------------------------------------
# Deployment vars
# ---------------------------------------------------------------------------
#
# A var is one entry in a deployment's process environment. The table is
# append-only: setting a key inserts a row, deleting it inserts a *tombstone*
# -- a row with no value -- and nothing is ever updated in place except the
# re-encryption sweep, which rewrites a row's representation and never its
# plaintext.
#
# The effective set ("head") is the newest row per key with the tombstones
# filtered out (`app/services/vars.py`).
#
# `release_var` freezes head onto a release at the moment it is created, which
# is what makes a release reproducible after later writes and deletions.


class DeploymentVarORM(SQLModel, table=True):
    __tablename__ = "deployment_var"
    __table_args__ = (
        CheckConstraint(
            "(value_encrypted IS NULL) = (key_id IS NULL)",
            name="ck_deployment_var_tombstone",
        ),
        # Head resolution: newest row per key within one deployment.
        Index("ix_deployment_var_head", "deployment_id", "key", text("id DESC")),
        # Serves key retirement and the re-encryption sweep.
        Index("ix_deployment_var_key_id", "key_id"),
    )

    # `Identity(always=True)` because nothing may choose an id here: head
    # resolution and the release snapshot both order by it, so the sequence is
    # the record of what was written after what.
    id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            BigInteger(),
            Identity(always=True),
            primary_key=True,
            autoincrement=True,
        ),
    )
    deployment_id: UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey("deployment.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    key: str = Field(sa_column=Column(String(64), nullable=False))
    # NULL is meaningful: it is the tombstone. Never plaintext -- non-sensitive
    # values are encrypted by the same code path as sensitive ones.
    value_encrypted: Optional[str] = Field(
        default=None, sa_column=Column(Text(), nullable=True)
    )
    # The fingerprint of the encrypting key (8 hex chars), not its position in
    # the configured list: keys are introduced by prepending, which would
    # silently renumber every historical row.
    key_id: Optional[str] = Field(default=None, sa_column=Column(String(8), nullable=True))
    # Per row rather than per key, which is what lets a key be flipped to
    # sensitive by writing a new row.
    sensitive: bool = Field(
        default=False, sa_column=Column(Boolean, nullable=False, server_default=text("false"))
    )
    created_by: int = Field(
        sa_column=Column(Integer, ForeignKey("user.id"), nullable=False)
    )
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)


class ReleaseVarORM(SQLModel, table=True):
    """The var rows a release was created with. Immutable once written.

    No `key` column: it is reachable through the join, and denormalizing it
    would create a second place for a key name to be wrong.
    """

    __tablename__ = "release_var"
    __table_args__ = (
        PrimaryKeyConstraint("release_id", "var_id"),
        Index("ix_release_var_var", "var_id"),
    )

    release_id: UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey("deployment_release.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    var_id: int = Field(
        sa_column=Column(
            BigInteger(),
            ForeignKey("deployment_var.id", ondelete="CASCADE"),
            nullable=False,
        )
    )


class DeploymentReconcileJobBase(SQLModel):
    deployment_id: UUID
    reason: str
    status: str = Field(default="queued")
    run_after: datetime = Field(default_factory=_utcnow, nullable=False)
    # Number of times this job has been re-claimed after its lease expired,
    # i.e. how often a worker died mid-reconcile while holding it. Bumped by
    # JobService._claim_next_job_* on reclaim only, never on a first claim.
    attempt: int = Field(default=0, nullable=False)
    locked_by: Optional[str] = None
    locked_at: Optional[datetime] = None
    last_error: Optional[str] = None


class DeploymentReconcileJobORM(DeploymentReconcileJobBase, table=True):
    __tablename__ = "deployment_reconcile_job"
    __table_args__ = (
        Index(
            "uq_open_reconcile_job_per_deployment",
            "deployment_id",
            unique=True,
            postgresql_where=Column("status").in_(("queued", "running")),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    deployment_id: UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey("deployment.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    deployment: DeploymentORM = Relationship(back_populates="reconcile_jobs")
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=_utcnow, nullable=False)


class DeploymentDatabaseORM(SQLModel, table=True):
    """One row per deployment that has a database on the tenant cluster.

    **Its absence means "not provisioned."** That is the whole state model: no
    nullable columns on `deployment`, and nothing added to the platform's
    hottest, most-joined table for a subsystem most deployments never touch.

    No `deleted_at`. A soft-delete column would make "deleted" a third state
    alongside present and absent, and the row must outlive the deployment's own
    deletion anyway -- it is what `purge_after` is recorded on, and what the
    purge tick reads to know there is still a database to drop.
    """

    __tablename__ = "deployment_database"
    __table_args__ = (
        # Read by the housekeeping worker's quota sweep.
        Index("ix_deployment_database_quota_state", "quota_state"),
        # The usage sampler joins measured sizes to this table by name.
        Index("uq_deployment_database_db_name", "db_name", unique=True),
        # Partial: only rows awaiting a purge are of interest, and a deployment
        # that was never deleted must not sit in this index at all.
        Index(
            "ix_deployment_database_purge_after",
            "purge_after",
            postgresql_where=Column("purge_after").isnot(None),
        ),
    )

    id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            BigInteger(),
            Identity(always=True),
            primary_key=True,
            autoincrement=True,
        ),
    )
    # No `ondelete="CASCADE"`, unlike `deployment_var`: this row records a
    # database that still exists on another server, so it must not vanish with
    # the deployment row. Deletion is a soft delete plus `purge_after`, and the
    # purge tick is what finally drops both the objects and this row.
    deployment_id: UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey("deployment.id"),
            nullable=False,
            unique=True,
        )
    )

    # D2: both are `dpl_` plus the deployment UUID as hex, so one string
    # identifies the tenant across pg_database, pg_roles, pg_stat_activity, the
    # pooler and here. Stored rather than derived so that changing the
    # derivation rule cannot orphan an existing database, and so operator SQL
    # joins without recomputing a hex transform.
    db_name: str = Field(sa_column=Column(String(63), nullable=False))
    role_name: str = Field(sa_column=Column(String(63), nullable=False))

    # PostgreSQL keeps only a SCRAM verifier, so the platform must hold the
    # password to re-assert it. Same shape as `deployment_var`: ciphertext as
    # text under the rotatable keyring, naming its key by fingerprint.
    password_encrypted: str = Field(sa_column=Column(Text(), nullable=False))
    key_id: str = Field(sa_column=Column(String(8), nullable=False))

    # 'ok' | 'warned' | 'readonly' | 'blocked'. Deliberately not projected onto
    # `deployment.status`: a deployment over its quota still has a healthy
    # rollout, and conflating the two would make the rollout state lie.
    quota_state: str = Field(
        sa_column=Column(String(16), nullable=False, server_default=text("'ok'"))
    )

    size_bytes: Optional[int] = Field(default=None, sa_column=Column(BigInteger, nullable=True))
    measured_at: Optional[datetime] = Field(default=None)
    # 80 | 90 | 100 -- which threshold the owner was last mailed about, so a
    # deployment hovering above one is not mailed on every sweep.
    warned_threshold: Optional[int] = Field(
        default=None, sa_column=Column(SmallInteger, nullable=True)
    )
    warned_at: Optional[datetime] = Field(default=None)
    readonly_at: Optional[datetime] = Field(default=None)
    blocked_at: Optional[datetime] = Field(default=None)

    # Set on the delete reconcile; the purge tick refuses a null or future one.
    purge_after: Optional[datetime] = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow, nullable=False)
