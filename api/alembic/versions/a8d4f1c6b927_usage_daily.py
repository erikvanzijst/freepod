"""usage_daily: the ledger's additive samples summed per deployment and UTC day

A month's report reads some 200k samples and a year's more than a million, which no
index makes quick. Triggers keep the sums rather than the writers, so that a sample
recorded by any code, including a worker of the previous release still running during a
rollout, is counted exactly once.

The ledger's tables are locked against writes first, so that no sample is missed or
counted twice between the backfill and the triggers. They are locked together and in the
order every writer takes them, the subject before its samples; the other way round
deadlocks with a writer between the two. Reads are not blocked, nor are writes to any
other table until the foreign keys are added at the end.

Revision ID: a8d4f1c6b927
Revises: e5b1c9d3a7f2
Create Date: 2026-12-30

"""
from alembic import op
import sqlalchemy as sa


revision = "a8d4f1c6b927"
down_revision = "e5b1c9d3a7f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("LOCK TABLE usage_subject, usage_sample IN SHARE ROW EXCLUSIVE MODE")
    op.create_table(
        "usage_daily",
        sa.Column("deployment_id", sa.Uuid(), nullable=False),
        sa.Column("metric_id", sa.SmallInteger(), nullable=False),
        sa.Column("window_start", sa.DateTime(), nullable=False),
        sa.Column("value", sa.Numeric(), nullable=False),
        sa.PrimaryKeyConstraint("deployment_id", "metric_id", "window_start"),
    )
    op.create_index("ix_usage_daily_window", "usage_daily", ["window_start"])

    op.execute(
        """
        CREATE FUNCTION usage_daily_add_samples() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO usage_daily AS daily
                (deployment_id, metric_id, window_start, value)
            SELECT sub.deployment_id, s.metric_id, date_trunc('day', s.window_start),
                   sum(s.value)
            FROM inserted s
            JOIN usage_metric m ON m.id = s.metric_id AND m.kind = 'delta'
            JOIN usage_subject sub ON sub.id = s.subject_id
            WHERE sub.deployment_id IS NOT NULL
            GROUP BY 1, 2, 3
            ORDER BY 1, 2, 3
            ON CONFLICT (deployment_id, metric_id, window_start)
            DO UPDATE SET value = daily.value + excluded.value;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER usage_daily_add_samples
        AFTER INSERT ON usage_sample
        REFERENCING NEW TABLE AS inserted
        FOR EACH STATEMENT EXECUTE FUNCTION usage_daily_add_samples()
        """
    )

    # A subject's deployment may be filled in after samples were recorded against it.
    op.execute(
        """
        CREATE FUNCTION usage_daily_move_subject() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO usage_daily AS daily
                (deployment_id, metric_id, window_start, value)
            SELECT side.deployment_id, s.metric_id, date_trunc('day', s.window_start),
                   sum(side.sign * s.value)
            FROM usage_sample s
            JOIN usage_metric m ON m.id = s.metric_id AND m.kind = 'delta'
            CROSS JOIN (
                VALUES (OLD.deployment_id, -1), (NEW.deployment_id, 1)
            ) AS side (deployment_id, sign)
            WHERE s.subject_id = NEW.id AND side.deployment_id IS NOT NULL
            GROUP BY 1, 2, 3
            ORDER BY 1, 2, 3
            ON CONFLICT (deployment_id, metric_id, window_start)
            DO UPDATE SET value = daily.value + excluded.value;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER usage_daily_move_subject
        AFTER UPDATE OF deployment_id ON usage_subject
        FOR EACH ROW WHEN (OLD.deployment_id IS DISTINCT FROM NEW.deployment_id)
        EXECUTE FUNCTION usage_daily_move_subject()
        """
    )

    op.execute(
        """
        INSERT INTO usage_daily (deployment_id, metric_id, window_start, value)
        SELECT sub.deployment_id, s.metric_id, date_trunc('day', s.window_start),
               sum(s.value)
        FROM usage_sample s
        JOIN usage_metric m ON m.id = s.metric_id AND m.kind = 'delta'
        JOIN usage_subject sub ON sub.id = s.subject_id
        WHERE sub.deployment_id IS NOT NULL
        GROUP BY 1, 2, 3
        ORDER BY 3, 1, 2
        """
    )
    # The catalog and rates are too small for autovacuum ever to analyze them; without
    # statistics the planner expects hundreds of rates and sorts the usage to join them.
    for table in ("usage_daily", "usage_metric", "usage_rate"):
        op.execute(f"ANALYZE {table}")

    # Last, because it blocks writes to the referenced tables until the commit, and
    # nothing that touches a deployment should wait for the backfill.
    for column, referenced in (("deployment_id", "deployment"), ("metric_id", "usage_metric")):
        op.create_foreign_key(
            f"usage_daily_{column}_fkey", "usage_daily", referenced, [column], ["id"]
        )


def downgrade() -> None:
    op.execute("DROP TRIGGER usage_daily_move_subject ON usage_subject")
    op.execute("DROP FUNCTION usage_daily_move_subject()")
    op.execute("DROP TRIGGER usage_daily_add_samples ON usage_sample")
    op.execute("DROP FUNCTION usage_daily_add_samples()")
    op.drop_table("usage_daily")
