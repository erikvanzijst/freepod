"""deployment_storage_limits: replace plans and subscriptions

Every deployment took its storage limits from its plan. They become columns of
the deployment, and the plan, subscription and payment tables go.

A plan's `storage_bytes` was the bucket quota for a product with object storage
and the disk size for any other.

Revision ID: b6f2d8e4a1c9
Revises: d4b7a1e6c052
Create Date: 2026-12-30

"""
from alembic import op
import sqlalchemy as sa


revision = "b6f2d8e4a1c9"
down_revision = "d4b7a1e6c052"
branch_labels = None
depends_on = None

LIMITS = ("disk_limit_bytes", "database_limit_bytes", "object_limit_bytes")

HAS_OBJECT_STORAGE = (
    "coalesce(t.system_values_json -> 'objectStorage' ->> 'enabled', 'false') = 'true'"
)


def upgrade() -> None:
    for column in LIMITS:
        op.add_column("deployment", sa.Column(column, sa.BigInteger(), nullable=True))
    op.execute(
        f"""
        UPDATE deployment d
        SET disk_limit_bytes = CASE WHEN NOT {HAS_OBJECT_STORAGE} THEN nullif(v.storage_bytes, 0) END,
            object_limit_bytes = CASE WHEN {HAS_OBJECT_STORAGE} THEN nullif(v.storage_bytes, 0) END,
            database_limit_bytes = nullif(v.database_bytes, 0)
        FROM subscription s, plan_template_version v, product_template_version t
        WHERE s.id = d.subscription_id
          AND v.id = s.plan_template_id
          AND t.id = d.desired_template_id
        """
    )
    for column in LIMITS:
        op.create_check_constraint(f"ck_deployment_{column}", "deployment", f"{column} > 0")

    op.drop_column("deployment", "subscription_id")
    op.drop_column("user", "mollie_customer_id")
    op.drop_table("mollie_payment")
    op.drop_table("subscription")
    op.drop_constraint("fk_plan_template_id", "plan", type_="foreignkey")
    op.drop_table("plan_template_version")
    op.drop_table("plan")
    for enum in ("billinginterval", "subscriptionstatus", "paymentstatus", "molliepaymentstatus"):
        op.execute(f"DROP TYPE {enum}")


def downgrade() -> None:
    """Rebuilds the tables with a Free plan per product, whose versions carry the
    limits its deployments have. What the tables held before is gone."""
    op.create_table(
        "plan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["product_id"], ["product.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_product_id", "plan", ["product_id"])
    op.create_index("ix_plan_template_id", "plan", ["template_id"])
    op.create_index(
        "uq_plan_name_active",
        "plan",
        ["product_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_table(
        "plan_template_version",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column(
            "billing_interval", sa.Enum("monthly", "annual", name="billinginterval"), nullable=False
        ),
        sa.Column("storage_bytes", sa.BigInteger(), nullable=True),
        sa.Column("database_bytes", sa.BigInteger(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["plan.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_plan_template_version_plan_id", "plan_template_version", ["plan_id"])
    op.create_foreign_key(
        "fk_plan_template_id", "plan", "plan_template_version", ["template_id"], ["id"]
    )
    op.create_table(
        "subscription",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("plan_template_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.Enum("active", "cancelled", name="subscriptionstatus"), nullable=False
        ),
        sa.Column(
            "payment_status",
            sa.Enum("current", "arrears", "pending", name="paymentstatus"),
            nullable=False,
        ),
        sa.Column("cancelled_at", sa.DateTime(), nullable=True),
        sa.Column("mollie_subscription_id", sa.String(), nullable=True),
        sa.Column("mollie_mandate_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["plan_template_id"], ["plan_template_version.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_subscription_plan_template_id", "subscription", ["plan_template_id"])
    op.create_index("ix_subscription_user_id", "subscription", ["user_id"])
    op.create_table(
        "mollie_payment",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Integer(), nullable=False),
        sa.Column("mollie_payment_id", sa.String(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "open", "pending", "authorized", "paid", "canceled", "expired", "failed",
                name="molliepaymentstatus",
            ),
            nullable=False,
        ),
        sa.Column("sequence_type", sa.String(), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.ForeignKeyConstraint(["subscription_id"], ["subscription.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mollie_payment_id"),
    )
    op.create_index("ix_mollie_payment_subscription_id", "mollie_payment", ["subscription_id"])
    op.add_column("user", sa.Column("mollie_customer_id", sa.String(), nullable=True))
    op.add_column("deployment", sa.Column("subscription_id", sa.Integer(), nullable=True))

    op.execute("INSERT INTO plan (name, product_id, created_at) SELECT 'Free', id, now() FROM product")
    # The version new deployments get: the defaults the limits had.
    op.execute(
        f"""
        INSERT INTO plan_template_version
            (plan_id, price_cents, billing_interval, storage_bytes, database_bytes, created_at)
        SELECT p.id, 0, 'monthly',
               CASE WHEN {HAS_OBJECT_STORAGE} THEN 107374182400 ELSE 10737418240 END,
               1048576000, now()
        FROM plan p
        JOIN product pr ON pr.id = p.product_id
        LEFT JOIN product_template_version t ON t.id = pr.template_id
        """
    )
    op.execute(
        "UPDATE plan p SET template_id = v.id FROM plan_template_version v WHERE v.plan_id = p.id"
    )
    op.execute(
        f"""
        CREATE TEMPORARY TABLE restored ON COMMIT DROP AS
        SELECT d.id AS deployment_id, d.user_id, d.created_at, p.id AS plan_id,
               CASE WHEN {HAS_OBJECT_STORAGE} THEN coalesce(d.object_limit_bytes, 107374182400)
                    ELSE d.disk_limit_bytes END AS storage_bytes,
               coalesce(d.database_limit_bytes, 1048576000) AS database_bytes,
               nextval('subscription_id_seq') AS subscription_id
        FROM deployment d
        JOIN product_template_version t ON t.id = d.desired_template_id
        JOIN plan p ON p.product_id = t.product_id
        """
    )
    op.execute(
        """
        INSERT INTO plan_template_version
            (plan_id, price_cents, billing_interval, storage_bytes, database_bytes, created_at)
        SELECT DISTINCT r.plan_id, 0, 'monthly'::billinginterval, r.storage_bytes, r.database_bytes, now()
        FROM restored r
        WHERE NOT EXISTS (
            SELECT FROM plan_template_version v
            WHERE v.plan_id = r.plan_id AND v.database_bytes = r.database_bytes
              AND v.storage_bytes IS NOT DISTINCT FROM r.storage_bytes
        )
        """
    )
    op.execute(
        """
        INSERT INTO subscription (id, plan_template_id, user_id, status, payment_status, created_at)
        SELECT r.subscription_id, v.id, r.user_id, 'active', 'current', r.created_at
        FROM restored r
        JOIN plan_template_version v
          ON v.plan_id = r.plan_id AND v.database_bytes = r.database_bytes
         AND v.storage_bytes IS NOT DISTINCT FROM r.storage_bytes
        """
    )
    op.execute(
        "UPDATE deployment d SET subscription_id = r.subscription_id FROM restored r WHERE r.deployment_id = d.id"
    )
    op.alter_column("deployment", "subscription_id", nullable=False)
    op.create_foreign_key(
        "fk_deployment_subscription_id", "deployment", "subscription", ["subscription_id"], ["id"]
    )
    op.create_index("ix_deployment_subscription_id", "deployment", ["subscription_id"])
    for column in LIMITS:
        op.drop_column("deployment", column)
