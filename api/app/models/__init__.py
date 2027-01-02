"""
Models package — re-exports all models so ``from app.models import X`` keeps
working everywhere.

The models are split across these modules:
  - core.py:    User, Product, ProductTemplateVersion, Deployment,
                DeploymentReconcileJob (and their Base/Create/Update/Read
                variants).
  - build.py:   Build (and its Base/Create/Read variants). A build belongs to
                a deployment, whose owner is the build's owner.
  - build_cache.py: BuildCacheVolume -- one build cache pool slot.
  - ssh_key.py: SshKey (and its Create/Read variants). Owned by a user; one
                a delegate added follows that delegate's selection.
  - delegation.py: DeploymentDelegation -- the deployments a delegate's
                selection holds.
  - git.py:     GitConnection -- a user's OAuth connection to a git host;
                DeploymentSource -- the repository a deployment is built from.
  - app_auth.py: AppAuthConsent, AppAuthCode -- written only by `daemons/app-auth/`;
                AppAccessEntry, AppAccessInvitation -- the access lists of
                `listed` deployments, written by the API.
  - notification.py: NotificationKind, Notification -- the outbox platform
                services queue messages in, delivered by `daemons/notifier/`.
  - feedback.py: Feedback, FeedbackScreenshot -- what people send from the
                Feedback tab, and its screenshot, kept apart.
  - usage.py:   UsageMetric, UsageSubject, UsageSample -- the usage ledger, plus
                the enums naming its catalog dimensions; UsageDaily, its totals
                per deployment and day; UsageRate, what each quantity costs from
                when; and UsageReport, the priced read-back.
                Samples are written only by `caelus usage-worker`.
  - billing.py: Bill, Credit, AuditLog -- one bill per account per month, the
                credit that pays for it, and the record of what happened to an
                account; and the reads the billing API serves.
"""

from app.models.core import (  # noqa: F401
    _utcnow,
    ReleaseStatus,
    DeploymentAuthRead,
    DeploymentBase,
    DeploymentCreate,
    DeploymentCreateResponse,
    DeploymentDatabaseORM,
    DeploymentORM,
    DeploymentRead,
    DeploymentReconcileJobBase,
    DeploymentReconcileJobORM,
    DeploymentReleaseBase,
    DeploymentReleaseORM,
    DeploymentReleaseRead,
    DeploymentReleaseWithBuildRead,
    DeploymentUpdate,
    DeploymentVarORM,
    ProductBase,
    ProductCreate,
    ListingFeature,
    ListingLink,
    ProductORM,
    ProductListingRead,
    ProductReleaseORM,
    ProductReleaseRead,
    ScreenshotRead,
    ProductSummary,
    ScreenshotCredit,
    StoredScreenshot,
    screenshot_thumbnail_path,
    ProductRead,
    ProductReadBase,
    ProductTemplateVersionBase,
    ProductTemplateVersionCreate,
    ProductTemplateVersionORM,
    ProductTemplateVersionRead,
    ProductUpdate,
    ProductVisibility,
    ReleaseVarORM,
    DeploymentDatabaseRead,
    BucketUsageRead,
    DeploymentBucketRead,
    SftpCredentialsRead,
    SshEdgeRead,
    SQLModel,
    HandleClaim,
    HandleRead,
    TosAcceptanceCreate,
    TosAcceptanceRead,
    UserBase,
    UserCreate,
    UserORM,
    UserRead,
    VarRead,
    VarWriter,
    VarWrite,
    VarsRead,
    VarsWrite,
)

from app.models.build import (  # noqa: F401
    BuildBase,
    BuildCreate,
    BuildORM,
    BuildRead,
)
from app.models.build_cache import BuildCacheVolumeORM  # noqa: F401

from app.models.ssh_key import (  # noqa: F401
    SshKeyCreate,
    SshKeyORM,
    SshKeyRead,
)
from app.models.git import (  # noqa: F401
    DeploymentSourceORM,
    DeploymentSourceRead,
    DeploymentSourceWrite,
    GitConnectionORM,
    GitConnectionRead,
    GitCredentialRead,
    GitCredentialRequest,
    GitHubConnectStart,
    GitHubInstallationRead,
    GitHubRepositoryCreate,
    GitHubRepositoryListing,
    GitHubRepositoryRead,
    GitProvider,
)

from app.models.usage import (  # noqa: F401
    MetricAxis,
    MetricKind,
    MetricRole,
    MetricUnit,
    SubjectKind,
    UsageBucket,
    UsageDailyORM,
    UsageDimension,
    UsageMetricORM,
    UsageRateORM,
    UsageReport,
    UsageSampleORM,
    UsageSubjectORM,
)

# Rebuild DeploymentRead so Pydantic resolves the DeploymentReleaseRead forward
# reference (defined below it in core.py).
DeploymentRead.model_rebuild()
# Same reason, other direction: DeploymentReleaseWithBuildRead names BuildRead,
# which lives in build.py and is only imported above.
DeploymentReleaseWithBuildRead.model_rebuild()

from app.models.app_auth import (  # noqa: F401,E402
    AccessEntryCreate,
    AccessEntryRead,
    AccessListRead,
    AppAccessEntryORM,
    AppAccessInvitationORM,
    AppAuthCodeORM,
    AppAuthConsentORM,
    AppAuthOIDCCodeORM,
)

from app.models.notification import (  # noqa: F401,E402
    NotificationKindORM,
    NotificationOptoutORM,
    NotificationORM,
    NotificationState,
    UnsubscribeRead,
    UnsubscribeUpdate,
)

from app.models.feedback import (  # noqa: F401,E402
    FEEDBACK_MESSAGE_MAX,
    FEEDBACK_TOPIC_LABELS,
    FeedbackCreated,
    FeedbackListRead,
    FeedbackORM,
    FeedbackRead,
    FeedbackScreenshotORM,
    FeedbackSummary,
    FeedbackTopic,
    FeedbackUpdate,
)

from app.models.delegation import (  # noqa: F401,E402
    DelegateRead,
    DelegationRead,
    DelegationsRead,
    DeploymentDelegationORM,
)

from app.models.storage import (  # noqa: F401
    DeploymentStorageORM,
    StorageKind,
    StorageLimitsUpdate,
    StorageRead,
)

from app.models.billing import (  # noqa: F401
    AccountBilling,
    AuditAction,
    AuditLogORM,
    BillingOverview,
    BillingRead,
    BillLine,
    BillORM,
    BillRead,
    CreditGrant,
    CreditORM,
    CreditRead,
    MonthTotals,
    NearlyUsed,
    PastDateApp,
    Runs,
    SourceBehind,
)
