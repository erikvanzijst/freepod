"""``usage_daily`` always equals the additive samples, however they got there."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.models import UsageBucket, UsageDimension, UsageSubjectORM, UserORM
from app.models.core import _utcnow
from app.services.usage import ledger, report
from app.services.usage.ledger import SampleRow
from app.services.usage.report import query_usage
from app.services.usage.subjects import upsert_subject
from tests.conftest import make_bare_deployment
from tests.usage_fixtures import add_rate, seeded_catalog, seeded_rates  # noqa: F401

pytestmark = pytest.mark.usefixtures("seeded_rates")

DAY = datetime(2026, 9, 23)
HOUR = timedelta(hours=1)

EXPECTED = text(
    """
    SELECT sub.deployment_id, s.metric_id, date_trunc('day', s.window_start), sum(s.value)
    FROM usage_sample s
    JOIN usage_metric m ON m.id = s.metric_id AND m.kind = 'delta'
    JOIN usage_subject sub ON sub.id = s.subject_id
    WHERE sub.deployment_id IS NOT NULL
    GROUP BY 1, 2, 3 ORDER BY 1, 2, 3
    """
)
# A subject moved off a deployment by hand can leave that deployment a total of zero.
STORED = text(
    "SELECT deployment_id, metric_id, window_start, value FROM usage_daily "
    "WHERE value <> 0 ORDER BY 1, 2, 3"
)


def _assert_daily_matches(session) -> list:
    stored = [tuple(row) for row in session.execute(STORED)]
    assert stored == [tuple(row) for row in session.execute(EXPECTED)]
    return stored


@pytest.fixture
def user_id(db_session) -> int:
    user = UserORM(email=f"{uuid4().hex}@example.com")
    db_session.add(user)
    db_session.commit()
    return user.id


def _subject(session, deployment_id=None) -> UsageSubjectORM:
    subject = UsageSubjectORM(
        kind="container", ref=uuid4().hex, namespace="ns", deployment_id=deployment_id
    )
    session.add(subject)
    session.commit()
    return subject


def _record(session, subject_id: int, start: datetime, hours: int = 1, **values: str) -> int:
    written = ledger.record_samples(
        session,
        [
            SampleRow(
                subject_id=subject_id,
                metric=metric,
                window_start=start + hour * HOUR,
                interval_seconds=3600,
                value=Decimal(value),
            )
            for hour in range(hours)
            for metric, value in values.items()
        ],
        observed_at=_utcnow(),
        chunk_size=7,
    )
    session.commit()
    return written


def test_samples_add_up_per_deployment_and_day(db_session, user_id):
    deployment = make_bare_deployment(db_session, user_id)
    for _ in range(2):
        _record(
            db_session,
            _subject(db_session, deployment.id).id,
            DAY - 3 * HOUR,
            hours=6,
            cpu_core_hours="0.1",
            network_transmit_bytes="5",
            cpu_usage_cores_avg="0.3",  # a gauge: not additive
        )

    stored = _assert_daily_matches(db_session)

    assert [(row[2], row[3]) for row in stored] == [
        (DAY - timedelta(days=1), Decimal("0.6")),
        (DAY, Decimal("0.6")),
        (DAY - timedelta(days=1), Decimal("30")),
        (DAY, Decimal("30")),
    ]


def test_a_replayed_window_is_not_counted_twice(db_session, user_id):
    subject = _subject(db_session, make_bare_deployment(db_session, user_id).id)
    assert _record(db_session, subject.id, DAY, hours=2, cpu_core_hours="1") == 2
    assert _record(db_session, subject.id, DAY, hours=3, cpu_core_hours="1") == 1

    stored = _assert_daily_matches(db_session)

    assert [row[3] for row in stored] == [Decimal(3)]


def test_a_rolled_back_window_leaves_nothing(db_session, user_id):
    subject = _subject(db_session, make_bare_deployment(db_session, user_id).id)
    ledger.record_samples(
        db_session,
        [SampleRow(subject.id, "cpu_core_hours", DAY, 3600, Decimal(1))],
        observed_at=_utcnow(),
    )
    db_session.rollback()

    assert _assert_daily_matches(db_session) == []


def test_usage_follows_a_subject_attributed_later(db_session, user_id):
    subject = _subject(db_session)
    _record(db_session, subject.id, DAY, hours=30, cpu_core_hours="1")
    assert _assert_daily_matches(db_session) == []

    deployment = make_bare_deployment(db_session, user_id)
    upsert_subject(
        db_session,
        ref=subject.ref,
        namespace="ns",
        deployment_id=deployment.id,
        observed_at=_utcnow(),
    )
    db_session.commit()

    stored = _assert_daily_matches(db_session)
    assert [(row[0], row[3]) for row in stored] == [
        (deployment.id, Decimal(24)),
        (deployment.id, Decimal(6)),
    ]


def test_usage_moves_with_a_subject_attributed_elsewhere(db_session, user_id):
    before, after = (make_bare_deployment(db_session, user_id) for _ in range(2))
    subject = _subject(db_session, before.id)
    _record(db_session, subject.id, DAY, hours=2, cpu_core_hours="1")
    _record(db_session, _subject(db_session, before.id).id, DAY, cpu_core_hours="5")

    subject.deployment_id = after.id
    db_session.add(subject)
    db_session.commit()

    stored = {row[0]: row[3] for row in _assert_daily_matches(db_session)}
    assert stored == {before.id: Decimal(5), after.id: Decimal(2)}


def _reads_samples(monkeypatch, session, **query) -> tuple[bool, list]:
    """Whether the report went to the samples, and its rows."""
    sources = []
    execute = session.execute

    def spy(statement, *args, **kwargs):
        sources.append(str(statement))
        return execute(statement, *args, **kwargs)

    monkeypatch.setattr(session, "execute", spy)
    rows = query_usage(session, user_id=None, group_by={UsageDimension.METRIC}, **query).rows
    monkeypatch.undo()
    [statement] = [s for s in sources if "WITH rate AS" in s]
    return "usage_sample" in statement, rows


@pytest.mark.parametrize(
    "start, end, bucket, reads_samples",
    [
        (DAY, DAY + timedelta(days=7), UsageBucket.DAY, False),
        (DAY, DAY + timedelta(days=7), UsageBucket.MONTH, False),
        (DAY, DAY + timedelta(days=1), UsageBucket.HOUR, True),
        (DAY + HOUR, DAY + timedelta(days=7), UsageBucket.DAY, True),
        (DAY, DAY + timedelta(days=2, hours=5), UsageBucket.DAY, True),
    ],
)
def test_both_sources_give_the_same_report(
    db_session, user_id, monkeypatch, start, end, bucket, reads_samples
):
    subject = _subject(db_session, make_bare_deployment(db_session, user_id).id)
    _record(db_session, subject.id, DAY, hours=60, cpu_core_hours="0.25", ram_byte_hours="1e9")
    add_rate(db_session, "cpu_core_hours", DAY + timedelta(days=1), Decimal("0.5"))

    used_samples, rows = _reads_samples(
        monkeypatch, db_session, start=start, end=end, bucket=bucket
    )
    assert used_samples is reads_samples
    assert rows

    monkeypatch.setattr(report, "_splits_no_day", lambda *_: False)
    assert query_usage(
        db_session,
        user_id=None,
        group_by={UsageDimension.METRIC},
        start=start,
        end=end,
        bucket=bucket,
    ).rows == rows


def test_a_day_with_two_prices_is_read_from_its_samples(db_session, user_id, monkeypatch):
    subject = _subject(db_session, make_bare_deployment(db_session, user_id).id)
    _record(db_session, subject.id, DAY, hours=24, cpu_core_hours="1")
    add_rate(db_session, "cpu_core_hours", DAY + 6 * HOUR, Decimal("1"))

    used_samples, rows = _reads_samples(
        monkeypatch, db_session, start=DAY, end=DAY + timedelta(days=1), bucket=UsageBucket.DAY
    )

    assert used_samples
    assert rows[0][-1] == "18.06"  # six hours at 0.01, eighteen at 1
