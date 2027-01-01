"""What bills contain, when they are made, and the credit that pays for them."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models import (
    AuditLogORM,
    BillORM,
    BuildORM,
    CreditORM,
    ProductORM,
    UsageDimension,
    UserCreate,
    UserORM,
)
from app.models.core import _utcnow
from app.services import billing, users
from app.services.billing import AppCost, BillKey, bill_lines, credit_change
from app.services.errors import IntegrityException, NotFoundException, ValidationException
from app.services.notifications import euro, md
from app.services.usage.report import query_usage
from app.services.usage.sampler import usage_behind
from app.config import get_settings
from tests.billing_fixtures import (  # noqa: F401  (fixtures)
    CONTAINERS,
    CPU,
    FEB,
    HOUR,
    JAN,
    MAR,
    account,
    add_account,
    add_app,
    amounts,
    billing_settings,
    complete,
    emails,
    give_credit,
    seeded_catalog,
    seeded_rates,
    use,
)
from tests.usage_fixtures import add_rate

pytestmark = pytest.mark.usefixtures("seeded_rates", "billing_settings")

DAY = timedelta(days=1)


def _bill(session, user, period_end=FEB) -> bool:
    return billing.make_bill(session, bill=BillKey(user_id=user.id, period_end=period_end))


def _bills(session, user) -> list[BillORM]:
    return list(
        session.exec(
            select(BillORM).where(BillORM.user_id == user.id).order_by(BillORM.period_end)
        )
    )


def _lines(bill: BillORM) -> list[tuple[str, int]]:
    return [(line["description"], line["net_cents"]) for line in bill.lines]


def _balance(session, user) -> int:
    return sum(
        session.exec(select(CreditORM.amount_cents).where(CreditORM.user_id == user.id)).all()
    )


# ── The calculation ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("apps", "balance", "paying", "after_apps", "new_balance"),
    [
        (
            [(302, False), (87, False), (72, True)], 385, False,
            [("Free allowance", -72), ("Credit", -385), ("Not charged", -4)], 0,
        ),
        ([(350, True)], 0, False, [("Free allowance", -200), ("Not charged", -150)], 0),
        (
            [(210, False), (90, True)], 1000, True,
            [("Free allowance", -90), ("Credit", -210)], 790,
        ),
        (
            [(210, False), (90, True)], 0, True,
            [("Free allowance", -90), ("Moved to next month", -210)], -210,
        ),
        (
            [(210, False), (90, True)], 150, True,
            [("Free allowance", -90), ("Credit", -150), ("Moved to next month", -60)], -60,
        ),
        (
            [(210, False), (90, True)], -300, True,
            [("Free allowance", -90), ("Carried over", 300)], 0,
        ),
    ],
)
def test_bill_lines(apps, balance, paying, after_apps, new_balance):
    costs = [AppCost(f"app {i}", None, uuid4(), covered, c) for i, (c, covered) in enumerate(apps)]
    lines = bill_lines(costs, balance=balance, paying=paying, allowance_cents=200)

    assert [line.net_cents for line in lines[: len(apps)]] == [cents for cents, _ in apps]
    assert amounts(lines[len(apps) :]) == after_apps
    assert balance + credit_change(lines) == new_balance
    assert sum(line.net_cents for line in lines) == (510 if balance == -300 else 0)


def test_an_app_named_like_a_line_is_an_app():
    app = AppCost("Credit", None, uuid4(), True, 50)
    lines = bill_lines([app], balance=0, paying=False, allowance_cents=200)
    assert credit_change(lines) == 0


def _open(session, until=FEB, user=None) -> list[tuple]:
    usage = billing._open_usage(session, until=until, user_id=user.id if user else None)
    return [
        (user_id, month, app.name, app.cents)
        for user_id, months in usage.items()
        for month, apps in months.items()
        for app in apps
    ]


def test_open_usage_includes_stopped_deleted_and_renamed_apps(db_session, account):
    deleted = add_app(db_session, account, "Deleted", deleted_at=_utcnow())
    renamed = add_app(db_session, account, "Old name", covered=False)
    use(db_session, deleted, JAN + 3 * DAY, 30)
    use(db_session, renamed, JAN, 20)
    renamed.display_name = "New name"
    db_session.commit()

    usage = billing._open_usage(db_session, until=FEB, user_id=account.id)[account.id][JAN]
    assert [(a.name, a.cents, a.free_allowance) for a in usage] == [
        ("Deleted", 30, True),
        ("New name", 20, False),
    ]
    assert usage[1].hostname == renamed.hostname


def test_open_usage_prices_each_day_at_its_rate(db_session, account):
    app = add_app(db_session, account, "App")
    add_rate(db_session, CPU, datetime(2027, 1, 16), Decimal("0.02"))
    use(db_session, app, datetime(2027, 1, 15, 23), 100)
    use(db_session, app, datetime(2027, 1, 16), 100)
    use(db_session, app, JAN, 999, metric="running_seconds")

    assert _open(db_session) == [(account.id, JAN, "App", 300)]


def test_open_usage_rounds_per_app(db_session, account):
    first, second = add_app(db_session, account, "A"), add_app(db_session, account, "B")
    use(db_session, first, JAN, "100.4")
    use(db_session, second, JAN, "200.4")

    assert _open(db_session) == [(account.id, JAN, "B", 200), (account.id, JAN, "A", 100)]


def test_open_usage_starts_with_billing_and_after_each_accounts_last_bill(db_session, account):
    other = add_account(db_session, "noor@example.com")
    apps = {user.id: add_app(db_session, user, user.email) for user in (account, other)}
    for app in apps.values():
        use(db_session, app, JAN - HOUR, 1000)
        use(db_session, app, FEB - HOUR, 10)
        use(db_session, app, FEB, 20)
    assert _bill(db_session, account)

    unbilled = (account.id, FEB, account.email, 20)
    other_months = [(other.id, JAN, other.email, 10), (other.id, FEB, other.email, 20)]
    assert _open(db_session, until=MAR, user=account) == [unbilled]
    assert _open(db_session, until=MAR, user=other) == other_months
    assert _open(db_session, until=MAR) == [unbilled, *other_months]
    assert _open(db_session, until=FEB) == other_months[:1]


def test_a_month_matches_the_usage_report(db_session, account):
    apps = [add_app(db_session, account, name) for name in ("A", "B")]
    for i, app in enumerate(apps):
        for day in range(0, 31, 5):
            use(db_session, app, JAN + day * DAY + 7 * HOUR, f"{3 + i}.37")
            use(db_session, app, JAN + day * DAY, 2**31 * (i + 1), metric="ram_byte_hours")

    report = query_usage(
        db_session, user_id=account.id, start=JAN, end=FEB, group_by={UsageDimension.DEPLOYMENT}
    )
    cost = {name: Decimal(0) for name in ("A", "B")}
    for row in report.rows:
        cost[row[2]] += Decimal(row[-1])
    billed = {name: cents for _, _, name, cents in _open(db_session)}
    assert billed == {name: round(value * 100) for name, value in cost.items()}
    assert all(billed.values())


def test_every_rate_of_the_migrations_starts_at_midnight(test_database, tmp_path):
    """`usage_daily` prices a day at the rate in effect when it starts."""
    from tests.test_migration_usage_ledger import _engine, _run

    schema = f"rates_{uuid4().hex[:8]}"
    with test_database.engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        _run("upgrade", "head", schema=schema)
        with _engine(schema).connect() as conn:
            rates = conn.execute(text("SELECT effective_from FROM usage_rate")).scalars().all()
        assert rates
        assert [r for r in rates if r != r.replace(hour=0, minute=0, second=0, microsecond=0)] == []
    finally:
        with test_database.engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


# ── This month so far ─────────────────────────────────────────────────────


def test_this_month_within_the_allowance(db_session, account, monkeypatch):
    monkeypatch.setenv("CAELUS_FREE_ALLOWANCE_CENTS", "10000")
    get_settings.cache_clear()
    use(db_session, add_app(db_session, account, "Immich"), JAN, 461)

    result = billing.read_billing(db_session, user_id=account.id, now=JAN + DAY)

    assert amounts(result.lines) == [("Immich", 461), ("Free allowance", -461)]
    assert (result.net_cents, result.allowance_left_cents, result.allowance_cents) == (0, 9539, 10000)
    assert (result.month_start, result.month_end) == (JAN, FEB)
    assert result.recorded_through == JAN + HOUR


def test_nothing_used_yet(db_session, account):
    result = billing.read_billing(db_session, user_id=account.id, now=JAN)
    assert (result.lines, result.allowance_left_cents, result.credit_left_cents) == ([], 200, 0)
    assert result.recorded_through is None


def test_last_month_counts_before_it_is_billed(db_session, account):
    give_credit(db_session, account, 500)
    app = add_app(db_session, account, "App", covered=False)
    use(db_session, app, JAN, 300)
    use(db_session, app, FEB, 50)

    before = billing.read_billing(db_session, user_id=account.id, now=FEB + HOUR)
    assert amounts(before.lines) == [("App", 50), ("Credit", -50)]
    assert before.credit_left_cents == 150

    _bill(db_session, account)
    assert billing.read_billing(db_session, user_id=account.id, now=FEB + HOUR) == before


def test_whether_the_allowance_covers_every_product(db_session, account):
    def covers_all() -> bool:
        return billing.read_billing(db_session, user_id=account.id).allowance_covers_all

    db_session.add(ProductORM(name="Custom", slug="custom", free_allowance=False))
    db_session.add(ProductORM(name="Gone", free_allowance=False, deleted_at=_utcnow()))
    db_session.commit()
    assert covers_all()

    db_session.add(ProductORM(name="Hand-made", free_allowance=False))
    db_session.commit()
    assert not covers_all()


# ── Which bills are due ───────────────────────────────────────────────────


def _due(session, now) -> list[tuple[int, datetime]]:
    return [(b.user_id, b.period_end) for b in billing.bills_to_make(session, now=now)]


def test_bills_wait_for_the_last_hour(db_session, account):
    use(db_session, add_app(db_session, account, "App"), JAN, 10)
    use(db_session, None, FEB - 2 * HOUR, 0, metric=CONTAINERS)
    assert _due(db_session, FEB + HOUR) == []

    complete(db_session, FEB)
    assert _due(db_session, FEB - HOUR) == []
    assert _due(db_session, FEB + HOUR) == [(account.id, FEB)]


def test_a_source_that_stopped_later_does_not_hold_up_an_earlier_month(db_session, account):
    app = add_app(db_session, account, "App")
    use(db_session, app, JAN, 10)
    use(db_session, app, FEB + 9 * DAY, 10)
    use(db_session, None, FEB + 9 * DAY, 0, metric=CONTAINERS)

    assert _due(db_session, MAR + HOUR) == [(account.id, FEB)]
    assert _bill(db_session, account)
    assert _due(db_session, MAR + HOUR) == []


def test_usage_behind(db_session, account):
    settings = get_settings()

    def behind():
        return [
            (s.usage, s.recorded_through)
            for s in usage_behind(db_session, until=FEB, settings=settings)
        ]

    assert behind() == []  # nothing ever recorded
    use(db_session, None, FEB - 7 * HOUR, 0, metric=CONTAINERS)
    use(db_session, None, FEB - 3 * HOUR, 0, metric="db_byte_hours")
    assert behind() == [
        ("CPU and memory usage", FEB - 6 * HOUR),
        ("database usage", FEB - 2 * HOUR),
    ]
    use(db_session, None, FEB - HOUR, 0, metric=CONTAINERS)
    use(db_session, None, FEB, 0, metric="db_byte_hours")
    assert behind() == []

    app = add_app(db_session, account, "App")

    def build(**kwargs) -> BuildORM:
        row = BuildORM(
            deployment_id=app.id, artifact_id=uuid4().hex, status="succeeded", **kwargs
        )
        db_session.add(row)
        db_session.commit()
        return row

    build(started_at=FEB, job_id="after-the-month")
    build(started_at=FEB - HOUR)  # never got a job
    assert behind() == []
    pending = build(started_at=FEB - HOUR, job_id="in-the-month")
    assert behind() == [("build usage", None)]
    pending.usage_recorded_at = FEB
    db_session.commit()
    assert behind() == []


# ── Making a bill ─────────────────────────────────────────────────────────


def test_a_bill(db_session, account):
    give_credit(db_session, account, 385)
    apps = [
        add_app(db_session, account, "Immich", covered=False),
        add_app(db_session, account, "Nextcloud", covered=False),
        add_app(db_session, account, "Booking API"),
    ]
    for app, cents in zip(apps, (302, 87, 72)):
        use(db_session, app, JAN, cents)

    assert _bill(db_session, account)

    (bill,) = _bills(db_session, account)
    assert _lines(bill) == [
        ("Immich", 302), ("Nextcloud", 87), ("Booking API", 72),
        ("Free allowance", -72), ("Credit", -385), ("Not charged", -4),
    ]
    assert bill.lines[0]["deployment_id"] == str(apps[0].id)
    assert bill.lines[0]["hostname"] == apps[0].hostname
    assert (bill.net_cents, bill.vat_percent, bill.vat_cents) == (0, 0, 0)
    assert bill.paid_at is not None and bill.recipient is None
    credit = db_session.exec(select(CreditORM).order_by(CreditORM.created_at.desc())).first()
    assert (credit.amount_cents, credit.reason) == (-385, "Bill for January 2027")
    assert _balance(db_session, account) == 0

    assert not _bill(db_session, account)
    assert len(_bills(db_session, account)) == 1

    apps[0].display_name = "Renamed"
    db_session.commit()
    (read,) = billing.list_bills(db_session, user_id=account.id)
    assert read.lines[0].description == "Immich"


def test_two_missed_months_are_two_bills(db_session, account):
    app = add_app(db_session, account, "App")
    use(db_session, app, JAN, 150)
    use(db_session, app, FEB, 150)
    complete(db_session, MAR)

    for expected in (FEB, MAR):
        (due,) = billing.bills_to_make(db_session, now=MAR + HOUR)
        assert due.period_end == expected
        assert billing.make_bill(db_session, bill=due)
    assert billing.bills_to_make(db_session, now=MAR + HOUR) == []
    assert [_lines(b) for b in _bills(db_session, account)] == [
        [("App", 150), ("Free allowance", -150)]
    ] * 2
    assert [b.period_end for b in billing.list_bills(db_session, user_id=account.id)] == [MAR, FEB]


def test_an_amount_to_pay_cannot_be_billed(db_session, account):
    give_credit(db_session, account, 100)
    account.invoice_recipient = {"name": "Alex"}
    account.mollie_customer_id = "cst_1"
    db_session.commit()
    use(db_session, add_app(db_session, account, "App"), JAN, 5000)

    with pytest.raises(NotImplementedError):
        _bill(db_session, account)
    db_session.rollback()
    assert _bills(db_session, account) == []
    assert _balance(db_session, account) == 100
    assert emails(db_session, "bill.nothing_due") == []


def test_two_processes_make_one_bill(test_database, db_session, account):
    give_credit(db_session, account, 100)
    use(db_session, add_app(db_session, account, "App", covered=False), JAN, 70)
    key = BillKey(user_id=account.id, period_end=FEB)

    def make() -> bool:
        with Session(test_database.engine) as session:
            return billing.make_bill(session, bill=key)

    # Hold the account until both wait for it, so that they really overlap.
    with Session(test_database.engine) as holder:
        billing._lock_account(holder, key.user_id)
        with ThreadPoolExecutor(2) as pool:
            made = [pool.submit(make) for _ in range(2)]
            _wait_for_blocked(test_database, 2)
            holder.rollback()
            assert sorted(future.result(timeout=30) for future in made) == [False, True]

    assert len(_bills(db_session, account)) == 1
    assert _balance(db_session, account) == 30
    assert len(emails(db_session, "bill.nothing_due")) == 1


def _wait_for_blocked(test_database, count: int) -> None:
    import time

    blocked = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    deadline = time.monotonic() + 20
    with test_database.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        while conn.execute(blocked).scalar() < count:
            assert time.monotonic() < deadline, "the sessions never waited for the lock"
            time.sleep(0.02)


# ── What the database refuses ─────────────────────────────────────────────


def _row(user, **kwargs) -> BillORM:
    values = dict(net_cents=0, vat_percent=0, vat_cents=0, paid_at=FEB, lines=[], period_end=FEB)
    return BillORM(user_id=user.id, **{**values, **kwargs})


@pytest.mark.parametrize(
    ("build", "constraint"),
    [
        (lambda u: _row(u, net_cents=600, paid_at=None), "ck_bill_recipient"),
        (lambda u: _row(u, paid_at=None), "ck_bill_nothing_due_is_paid"),
        (lambda u: _row(u, net_cents=-1, recipient={"name": "A"}), "ck_bill_net_cents"),
        (lambda u: CreditORM(user_id=u.id, amount_cents=0, reason="x"), "ck_credit_amount_cents"),
    ],
)
def test_refused_rows(db_session, account, build, constraint):
    db_session.add(build(account))
    with pytest.raises(IntegrityError, match=constraint):
        db_session.commit()
    db_session.rollback()


def test_a_second_bill_for_a_period_is_refused(test_database, db_session, account):
    db_session.add(_row(account))
    db_session.commit()
    with Session(test_database.engine) as other:
        other.add(_row(account))
        with pytest.raises(IntegrityError, match="pk_bill"):
            other.commit()


# ── Credit ────────────────────────────────────────────────────────────────


def test_a_created_account_starts_with_credit(db_session):
    user = users.create_user(db_session, UserCreate(email="new@example.com"))
    (credit,) = db_session.exec(select(CreditORM).where(CreditORM.user_id == user.id)).all()
    assert (credit.amount_cents, credit.reason) == (1000, "Starting credit")
    assert emails(db_session, "credit.granted") == []

    with pytest.raises(IntegrityException):
        users.create_user(db_session, UserCreate(email="new@example.com"))
    db_session.rollback()
    assert len(db_session.exec(select(CreditORM)).all()) == 1


def test_no_starting_credit_when_it_is_off(db_session, monkeypatch):
    monkeypatch.setenv("CAELUS_STARTING_CREDIT_CENTS", "0")
    get_settings.cache_clear()
    users.create_user(db_session, UserCreate(email="new@example.com"))
    assert db_session.exec(select(CreditORM)).all() == []


def test_granting_credit(db_session, account):
    admin = add_account(db_session, "admin@example.com", is_admin=True)
    give_credit(db_session, account, 485)
    app = add_app(db_session, account, "App", covered=False)
    use(db_session, app, billing.current_month()[0], 75)
    # This month's usage counts from the start of billing on.
    billable = billing.current_month()[0] >= JAN

    result = billing.grant_credit(
        db_session,
        user_id=account.id,
        cents=500,
        reason="  Sorry for the\n\n*outage*  on December 3 ",
        actor_user_id=admin.id,
    )

    left = 910 if billable else 985
    assert result.credit_left_cents == left
    assert _balance(db_session, account) == 985
    (log,) = db_session.exec(select(AuditLogORM)).all()
    assert (log.user_id, log.actor_user_id, log.action) == (account.id, admin.id, "credit.granted")
    assert log.detail == {"amount_cents": 500}
    (email,) = emails(db_session, "credit.granted")
    assert email.recipient_user_id == account.id
    assert email.subject == "You've received €5.00 credit"
    assert f"\n\n> {md('Sorry for the *outage* on December 3')}\n\n" in email.body
    assert f"You now have **{euro(left)}** credit." in email.body
    assert (email.action_label, email.action_url) == (
        "View your credit",
        "https://freepod.example/settings/billing",
    )


@pytest.mark.parametrize(
    ("cents", "reason"), [(0, "x"), (-5, "x"), (2**31, "x"), (5, "  "), (5, "x" * 201)]
)
def test_refused_grants(db_session, account, cents, reason):
    with pytest.raises(ValidationException):
        billing.grant_credit(
            db_session, user_id=account.id, cents=cents, reason=reason, actor_user_id=None
        )
    assert db_session.exec(select(CreditORM)).all() == []
    assert db_session.exec(select(AuditLogORM)).all() == []


def test_a_deleted_account_gets_no_credit(db_session):
    gone = add_account(db_session, "gone@example.com", deleted_at=_utcnow())
    for user_id in (gone.id, 9999):
        with pytest.raises(NotFoundException):
            billing.grant_credit(
                db_session, user_id=user_id, cents=5, reason="x", actor_user_id=None
            )
        db_session.rollback()
    assert db_session.exec(select(AuditLogORM)).all() == []


# ── The monthly email ─────────────────────────────────────────────────────


@pytest.mark.parametrize("cents, text", [
    (0, "€0.00"), (58, "€0.58"), (123450, "€1,234.50"), (-125, "−€1.25"),
])
def test_euro(cents, text):
    assert euro(cents) == text


ON_US = "No payment due: this month's on us"


@pytest.mark.parametrize(
    ("covered", "uncovered", "credit", "heading", "sentence"),
    [
        (100, 0, 0, ON_US, "Your free allowance covers everything you used in January."),
        (
            0, 100, 510, "No payment due: covered by your credit, €4.10 left",
            "Your credit covers everything you used in January.",
        ),
        (
            100, 100, 100, "No payment due: covered by your credit, €0.00 left",
            "Your free allowance and your credit cover everything you used in January.",
        ),
        (
            100, 120, 100, ON_US,
            "Your free allowance and your credit cover all but €0.20 of what you used in "
            "January. We don't charge you for the rest.",
        ),
        (
            220, 0, 0, ON_US,
            "Your free allowance covers all but €0.20 of what you used in January. "
            "We don't charge you for the rest.",
        ),
        (
            0, 120, 100, ON_US,
            "Your credit covers all but €0.20 of what you used in January. "
            "We don't charge you for the rest.",
        ),
        (0, 100, 0, ON_US, "We don't charge you for what you used in January."),
    ],
)
def test_the_monthly_email(db_session, account, covered, uncovered, credit, heading, sentence):
    if credit:
        give_credit(db_session, account, credit)
    for cents, is_covered in ((covered, True), (uncovered, False)):
        if cents:
            app = add_app(db_session, account, f"App {is_covered}", covered=is_covered)
            use(db_session, app, JAN, cents)
    _bill(db_session, account)

    (email,) = emails(db_session, "bill.nothing_due")
    assert email.subject == "No payment due for January"
    assert email.heading == heading
    assert email.body.startswith(f"{sentence}\n\n| January 2027 | Amount |\n|---|--:|\n")
    assert "| **To pay** | **€0.00** |\n\nFreepod is free for now." in email.body
    assert email.dedupe_key == "2027-01"
    assert (email.action_label, email.action_url) == (
        "View your bill",
        "https://freepod.example/settings/billing",
    )


def test_the_monthly_email_names_apps_literally(db_session, account):
    first = add_app(db_session, account, "a|b *c*", hostname="x.example.test")
    second = add_app(db_session, account, "No address", hostname=None)
    use(db_session, first, JAN, 20)
    use(db_session, second, JAN, 10)
    _bill(db_session, account)

    (email,) = emails(db_session, "bill.nothing_due")
    assert f"| {md('a|b *c*')}<br>*{md('x.example.test')}* | €0.20 |" in email.body
    assert "| No address | €0.10 |" in email.body
    assert "| Free allowance | −€0.30 |" in email.body


def test_the_monthly_email_marks_deleted_apps(db_session, account):
    live = add_app(db_session, account, "Immich", hostname="immich.example.test")
    gone = add_app(db_session, account, "Matrix", hostname="matrix.example.test")
    unnamed = add_app(db_session, account, "Wiki", hostname=None)
    for app, cents in ((live, 30), (gone, 20), (unnamed, 10)):
        use(db_session, app, JAN, cents)
    gone.deleted_at = unnamed.deleted_at = _utcnow()
    db_session.commit()
    _bill(db_session, account)

    (email,) = emails(db_session, "bill.nothing_due")
    assert f"| Immich<br>*{md('immich.example.test')}* | €0.30 |" in email.body
    assert f"| Matrix (deleted)<br>*{md('matrix.example.test')}* | €0.20 |" in email.body
    assert "| Wiki (deleted) | €0.10 |" in email.body
    assert email.body.count("(deleted)") == 2


@pytest.mark.parametrize("gone", ["account", "apps"])
def test_no_email_without_an_account_or_apps(db_session, account, gone):
    app = add_app(db_session, account, "App")
    use(db_session, app, JAN, 10)
    (account if gone == "account" else app).deleted_at = _utcnow()
    db_session.commit()

    assert _bill(db_session, account)
    assert len(_bills(db_session, account)) == 1
    assert emails(db_session, "bill.nothing_due") == []


# ── The emails to administrators ──────────────────────────────────────────


@pytest.fixture
def admin(db_session) -> UserORM:
    return add_account(db_session, "admin@example.com", is_admin=True)


def test_the_summary_is_sent_once(db_session, account, admin):
    other = add_account(db_session, "noor@example.com")
    use(db_session, add_app(db_session, account, "A"), JAN, 510)
    use(db_session, add_app(db_session, other, "B"), JAN, 50)
    complete(db_session, FEB)
    now = FEB + HOUR

    _bill(db_session, account)
    billing.report_month(db_session, now=now)
    assert emails(db_session, "admin.billing_summary") == []

    _bill(db_session, other)
    billing.report_month(db_session, now=now)
    add_account(db_session, "second-admin@example.com", is_admin=True)
    billing.report_month(db_session, now=now + 5 * DAY)

    (email,) = emails(db_session, "admin.billing_summary")
    assert email.recipient_user_id == admin.id
    assert email.subject == "January is billed: 2 bills"
    assert email.heading == "January is billed"
    assert email.body == (
        "All bills for January have been made.\n\n"
        "- **Used:** €5.60\n- **Free allowance:** €2.50\n- **Credit:** €0.00\n"
        "- **Not charged:** €3.10, for 1 account"
    )
    assert email.action_url == "https://freepod.example/admin/billing"
    assert emails(db_session, "admin.billing_delayed") == []


def test_no_summary_without_bills_or_before_billing_started(db_session, account, admin):
    use(db_session, add_app(db_session, account, "A"), JAN - DAY, 50)
    billing.report_month(db_session, now=JAN + 4 * DAY)
    billing.report_month(db_session, now=FEB + 4 * DAY)
    assert emails(db_session, "admin.billing_summary") == []
    assert emails(db_session, "admin.billing_delayed") == []


def test_the_delay_is_announced_from_the_third_on(db_session, account, admin):
    app = add_app(db_session, account, "A")
    use(db_session, app, FEB - 8 * HOUR, 50)
    use(db_session, None, FEB - 8 * HOUR, 0, metric=CONTAINERS)
    use(db_session, None, FEB - 3 * HOUR, 0, metric="db_byte_hours")

    billing.report_month(db_session, now=datetime(2027, 2, 2, 23, 20))
    assert emails(db_session, "admin.billing_delayed") == []
    for hour in (0, 1):
        billing.report_month(db_session, now=datetime(2027, 2, 3, hour, 20))

    (email,) = emails(db_session, "admin.billing_delayed")
    behind = "CPU and memory usage and database usage"
    assert email.subject == f"January can't be billed yet: {behind} are behind"
    assert email.body.startswith("Not all of January's usage has been recorded")
    assert email.body.endswith(
        f"- **Behind:** {behind}\n"
        "- **Recorded up to:** January 31, 2027, 17:00 UTC\n- **Accounts waiting:** 1"
    )
    assert email.action_url == "https://freepod.example/admin/usage"


def test_a_delay_by_builds_alone_has_no_time(db_session, account, admin):
    app = add_app(db_session, account, "A")
    use(db_session, app, JAN, 50)
    complete(db_session, FEB)
    db_session.add(
        BuildORM(
            deployment_id=app.id, artifact_id="a", status="failed", job_id="j", started_at=JAN
        )
    )
    db_session.commit()
    billing.report_month(db_session, now=FEB + 2 * DAY)

    (email,) = emails(db_session, "admin.billing_delayed")
    assert email.subject == "January can't be billed yet: build usage is behind"
    assert "Recorded up to" not in email.body


def test_failing_bills_are_announced(db_session, account, admin):
    use(db_session, add_app(db_session, account, "A"), JAN, 50)
    complete(db_session, FEB)
    billing.report_month(db_session, now=FEB + 2 * DAY)

    (email,) = emails(db_session, "admin.billing_delayed")
    assert email.subject == "January can't be billed yet: 1 bill failed"
    assert email.body == (
        "All of January's usage has been recorded, but some bills couldn't be made. "
        "Billing tries again every hour, and the worker's log says why.\n\n"
        "- **Accounts waiting:** 1"
    )
