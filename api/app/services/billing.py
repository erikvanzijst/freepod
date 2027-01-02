"""Monthly bills by usage, the credit that pays for them, and which apps may run.

One query says what each app cost per unbilled month, and `bill_lines` turns a month into
lines. The bill, the page, the email and the administrators' overview all use these two,
so they always agree. Amounts are euro cents excluding VAT, months are calendar months in
UTC. Rationale: openspec/changes/archive/2026-12-31-monthly-bills/design.md and
openspec/changes/archive/2027-01-02-what-keeps-running/design.md.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import func, text
from sqlmodel import Session, select

from app.config import get_settings
from app.models import (
    AccountBilling,
    AuditAction,
    AuditLogORM,
    BillingOverview,
    BillingRead,
    BillLine,
    BillORM,
    BillRead,
    CreditORM,
    CreditRead,
    DeploymentORM,
    DeploymentStorageORM,
    MonthTotals,
    NearlyUsed,
    NotificationORM,
    PastDateApp,
    ProductORM,
    Runs,
    UserORM,
)
from app.models.billing import CREDIT_REASON_MAX, MAX_CENTS, one_line
from app.models.core import DeploymentPowerORM
from app.services import admin_notices, billing_emails, notifications, power
from app.services.admin_notices import AccountApps, FailedApp
from app.services.billing_emails import ACCOUNT_REASON, SUPPORT_EMAIL, App
from app.services.errors import ConflictException, NotFoundException, ValidationException
from app.services.reconcile_constants import (
    DEPLOYMENT_STATUS_ERROR,
    POWER_REASON_PAYMENT,
    POWER_STATE_RUNNING,
    POWER_STATE_STOPPED,
)
from app.services.usage.report import current_month, recorded_through
from app.services.usage.sampler import usage_behind

FREE_ALLOWANCE, CREDIT, CARRIED_OVER = "Free allowance", "Credit", "Carried over"
MOVED, NOT_CHARGED = "Moved to next month", "Not charged"
MIN_BILL_CENTS = 500

CUSTOM_SLUG = "custom"
# Administrators hear about missing bills from this day of the next month on.
DELAYED_FROM_DAY = 3
# How many days before an app's date its owner is reminded.
REMIND_DAYS = (30, 7, 1)

CODE_TOO_MANY_APPS = "too_many_apps"
CODE_NOTHING_PAYS = "nothing_pays"

# An account's open period starts where its last bill ended. That is looked up once per
# account, before the join: per row, it makes the query for all accounts slow.
OPEN_USAGE = text(
    """
    WITH rate AS (
        SELECT metric_id, unit_price, per_quantity, effective_from,
               lead(effective_from, 1, 'infinity') OVER (
                   PARTITION BY metric_id ORDER BY effective_from
               ) AS effective_to
        FROM usage_rate
    ),
    account AS MATERIALIZED (
        SELECT a.id AS user_id,
               greatest(CAST(:billing_start AS timestamp), max(b.period_end)) AS open_from
        FROM "user" a
        LEFT JOIN bill b ON b.user_id = a.id
        WHERE CAST(:user_id AS integer) IS NULL OR a.id = CAST(:user_id AS integer)
        GROUP BY a.id
    )
    SELECT d.user_id,
           date_trunc('month', u.window_start) AS month,
           d.id AS deployment_id,
           d.display_name AS name,
           d.hostname,
           p.free_allowance,
           round(sum(u.value * r.unit_price / r.per_quantity) * 100)::integer AS cents
    FROM usage_daily u
    JOIN rate r ON r.metric_id = u.metric_id
        AND r.effective_from <= u.window_start AND u.window_start < r.effective_to
    JOIN deployment d ON d.id = u.deployment_id
    JOIN account ON account.user_id = d.user_id AND u.window_start >= account.open_from
    JOIN product_template_version t ON t.id = d.desired_template_id
    JOIN product p ON p.id = t.product_id
    WHERE u.window_start < :until
    GROUP BY d.user_id, month, d.id, p.free_allowance
    ORDER BY d.user_id, month, cents DESC, name
    """
)


@dataclass(frozen=True)
class AppCost:
    """What one app cost in one month."""

    name: str
    hostname: str | None
    deployment_id: UUID
    free_allowance: bool
    cents: int


Months = dict[datetime, list[AppCost]]


@dataclass(frozen=True)
class BillKey:
    user_id: int
    period_end: datetime


@dataclass(frozen=True)
class Preview:
    """A month as it would be billed now, and what is left after it."""

    lines: list[BillLine]
    allowance_left_cents: int
    credit_left_cents: int
    runs: Runs


def may_run(runs: Runs, *, covered: bool) -> bool:
    """Whether an app may run, which the free allowance covers or not."""
    return runs == "all" or (runs == "covered" and covered)


def bill_lines(
    apps: list[AppCost], *, balance: int, paying: bool, allowance_cents: int
) -> list[BillLine]:
    """One month's lines: what the apps cost, then what pays for it."""
    covered = min(sum(a.cents for a in apps if a.free_allowance), allowance_cents)
    uncovered = sum(a.cents for a in apps) - covered
    owed = uncovered - balance
    rest = {
        FREE_ALLOWANCE: -covered,
        CREDIT: -min(uncovered, balance) if balance > 0 else 0,
        CARRIED_OVER: -min(balance, 0),
        MOVED: -owed if paying and 0 < owed < MIN_BILL_CENTS else 0,
        NOT_CHARGED: -owed if not paying and owed > 0 else 0,
    }
    return [
        BillLine(
            description=a.name, hostname=a.hostname, deployment_id=a.deployment_id, net_cents=a.cents
        )
        for a in apps
    ] + [
        BillLine(description=description, net_cents=cents)
        for description, cents in rest.items()
        if cents
    ]


def credit_change(lines: list[BillLine]) -> int:
    """What a bill with these lines adds to the balance."""
    return sum(_amount(lines, description) for description in (CREDIT, CARRIED_OVER, MOVED))


def preview(
    months: Months, *, this_month: datetime, balance: int, paying: bool, allowance_cents: int
) -> Preview:
    """This month so far, after the earlier months that aren't billed yet."""
    for month in sorted(m for m in months if m < this_month):
        lines = bill_lines(
            months[month], balance=balance, paying=paying, allowance_cents=allowance_cents
        )
        balance += credit_change(lines)
    lines = bill_lines(
        months.get(this_month, []), balance=balance, paying=paying, allowance_cents=allowance_cents
    )
    allowance_left = allowance_cents + _amount(lines, FREE_ALLOWANCE)
    credit_left = max(balance, 0) + _amount(lines, CREDIT)
    return Preview(
        lines=lines,
        allowance_left_cents=allowance_left,
        credit_left_cents=credit_left,
        runs="all" if paying or credit_left else "covered" if allowance_left else "none",
    )


def bills_to_make(session: Session, *, now: datetime) -> list[BillKey]:
    """Each account's oldest unbilled month, if all of that month's usage is in."""
    settings = get_settings()
    this_month, _ = current_month(now)
    complete: dict[datetime, bool] = {}
    bills = []
    for user_id, months in _open_usage(session, until=this_month).items():
        _, period_end = current_month(min(months))
        if period_end not in complete:
            complete[period_end] = not usage_behind(session, until=period_end, settings=settings)
        if complete[period_end]:
            bills.append(BillKey(user_id=user_id, period_end=period_end))
    return bills


def make_bill(session: Session, *, bill: BillKey) -> bool:
    """Make one bill, take off the credit it uses, and queue its email. False when
    another process made it first."""
    account = _lock_account(session, bill.user_id)
    months = _open_usage(session, until=bill.period_end, user_id=account.id)[account.id]
    if not months:
        session.rollback()
        return False
    [(month, apps)] = months.items()
    balance = _balance(session, account.id)
    lines = bill_lines(
        apps,
        balance=balance,
        paying=_is_paying(account),
        allowance_cents=get_settings().free_allowance_cents,
    )
    net_cents = sum(line.net_cents for line in lines)
    if net_cents > 0:
        raise NotImplementedError(f"A bill of {net_cents} cents can't be charged")
    now = _utcnow()
    session.add(
        BillORM(
            user_id=account.id,
            period_end=bill.period_end,
            created_at=now,
            lines=[line.model_dump(mode="json") for line in lines],
            net_cents=net_cents,
            vat_percent=0,
            vat_cents=0,
            paid_at=now,
        )
    )
    change = credit_change(lines)
    if change:
        session.add(
            CreditORM(
                user_id=account.id,
                created_at=now,
                amount_cents=change,
                reason=f"Bill for {month:%B %Y}",
            )
        )
    session.flush()
    live = _live_apps(session, account.id)
    if account.deleted_at is None and live:
        _announce_bill(
            session, account.id, month=month, lines=lines, live=live, credit_left=balance + change
        )
    session.commit()
    return True


def report_month(session: Session, *, now: datetime) -> None:
    """Tell administrators, once each, that last month is billed or can't be yet."""
    this_month, _ = current_month(now)
    totals = _month_totals(session, period_end=this_month)
    if totals is None:
        return
    month = _month_of(this_month)
    if totals.missing:
        kind, announce = "admin.billing_delayed", admin_notices.month_delayed
        due = now.day >= DELAYED_FROM_DAY
    else:
        kind, announce = "admin.billing_summary", admin_notices.month_billed
        due = totals.bills > 0
    key = f"{month:%Y-%m}"
    announced = select(NotificationORM.id).where(
        NotificationORM.kind == kind, NotificationORM.dedupe_key == key
    )
    if due and session.exec(announced.limit(1)).first() is None:
        extra = {} if totals.missing else {"past_date": len(_past_date(session, now=now))}
        announce(session, totals, month=f"{month:%B}", dedupe_key=key, **extra)
        session.commit()


def read_billing(session: Session, *, user_id: int, now: datetime | None = None) -> BillingRead:
    """An account's current month so far, and what is left to pay for it."""
    account = _live_account(session, user_id)
    return _read(session, account, _account_preview(session, account, now=now), now=now)


def _read(
    session: Session, account: UserORM, result: Preview, *, now: datetime | None
) -> BillingRead:
    this_month, next_month = current_month(now)
    not_covered = select(ProductORM.id).where(
        ProductORM.deleted_at.is_(None),
        ProductORM.free_allowance.is_(False),
        ProductORM.slug.is_distinct_from(CUSTOM_SLUG),
    )
    apps = _apps(session, account.id)
    return BillingRead(
        month_start=this_month,
        month_end=next_month,
        lines=result.lines,
        net_cents=sum(line.net_cents for line in result.lines),
        allowance_cents=get_settings().free_allowance_cents,
        allowance_left_cents=result.allowance_left_cents,
        allowance_covers_all=session.exec(not_covered.limit(1)).first() is None,
        credit_left_cents=result.credit_left_cents,
        recorded_through=recorded_through(session),
        runs=result.runs,
        nearly_used=_nearly_used(session, account, result, apps),
        apps=len(apps),
        max_apps=max_apps(account),
    )


def list_bills(session: Session, *, user_id: int) -> list[BillRead]:
    """An account's bills, newest first."""
    account = _live_account(session, user_id)
    bills = session.exec(
        select(BillORM).where(BillORM.user_id == account.id).order_by(BillORM.period_end.desc())
    )
    return [BillRead.model_validate(bill, from_attributes=True) for bill in bills]


def billing_overview(session: Session, *, now: datetime | None = None) -> BillingOverview:
    """Last month's totals, and what every account used this month and has left."""
    this_month, next_month = current_month(now)
    usage = _open_usage(session, until=next_month)
    balances = dict(
        session.exec(
            select(CreditORM.user_id, func.sum(CreditORM.amount_cents)).group_by(CreditORM.user_id)
        ).all()
    )
    running: dict[int, int] = defaultdict(int)
    stopped: dict[int, int] = defaultdict(int)
    # No power row means running.
    for user_id, power, count in session.exec(
        select(DeploymentORM.user_id, DeploymentPowerORM.state, func.count())
        .join(
            DeploymentPowerORM,
            DeploymentPowerORM.id == DeploymentORM.desired_power_id,
            isouter=True,
        )
        .where(DeploymentORM.deleted_at.is_(None))
        .group_by(DeploymentORM.user_id, DeploymentPowerORM.state)
    ):
        (stopped if power == POWER_STATE_STOPPED else running)[user_id] += count

    accounts = []
    for account in session.exec(
        select(UserORM).where(UserORM.deleted_at.is_(None)).order_by(UserORM.id)
    ):
        months = usage[account.id]
        result = preview(
            months,
            this_month=this_month,
            balance=balances.get(account.id, 0),
            paying=_is_paying(account),
            allowance_cents=get_settings().free_allowance_cents,
        )
        accounts.append(
            AccountBilling(
                user_id=account.id,
                email=account.email,
                running=running[account.id],
                stopped=stopped[account.id],
                used_cents=sum(app.cents for app in months.get(this_month, [])),
                credit_left_cents=result.credit_left_cents,
            )
        )
    return BillingOverview(
        month_start=this_month,
        last_month=_month_totals(session, period_end=this_month, usage=usage),
        accounts=accounts,
        past_date=_past_date(session, now=now),
    )


def add_starting_credit(session: Session, *, user_id: int) -> None:
    """Give a new account its starting credit, in the caller's transaction."""
    cents = get_settings().starting_credit_cents
    if cents:
        session.add(CreditORM(user_id=user_id, amount_cents=cents, reason="Starting credit"))


def grant_credit(
    session: Session, *, user_id: int, cents: int, reason: str, actor_user_id: int | None
) -> CreditRead:
    """Add credit to an account, record who did, and tell its owner."""
    reason = one_line(reason)
    if not 0 < cents <= MAX_CENTS:
        raise ValidationException(f"The amount must be 1 to {MAX_CENTS} cents")
    if not 1 <= len(reason) <= CREDIT_REASON_MAX:
        raise ValidationException(f"The reason must be 1 to {CREDIT_REASON_MAX} characters")
    now = _utcnow()
    account = _lock_account(session, user_id)
    if account is None or account.deleted_at is not None:
        raise NotFoundException("User not found")
    session.add(CreditORM(user_id=account.id, amount_cents=cents, reason=reason))
    session.add(
        AuditLogORM(
            user_id=account.id,
            actor_user_id=actor_user_id,
            action=AuditAction.CREDIT_GRANTED,
            detail={"amount_cents": cents},
        )
    )
    session.flush()
    result = _account_preview(session, account, now=now)
    left = result.credit_left_cents
    started = [
        _as_app(app)
        for app in _locked_apps(session, account.id)
        if may_run(result.runs, covered=_covered(app))
        and power.can_release(session, app, now=now)
        and _release(session, app, now=now).runs
    ]
    starting = ""
    if started:
        which = "This app is" if len(started) == 1 else "These apps are"
        starting = f"\n\n{which} starting again:\n\n{billing_emails.app_list(started)}"
    notifications.queue(
        session,
        kind="credit.granted",
        user_id=account.id,
        subject=f"You've received {notifications.euro(cents)} credit",
        body=(
            f"We've added **{notifications.euro(cents)}** credit to your account:\n\n"
            f"> {notifications.md(reason)}\n\n"
            f"You now have **{notifications.euro(left)}** credit. It covers any app, and what "
            f"you don't use carries over to the next month.{starting}"
        ),
        action=notifications.link("View your credit", "/settings/billing"),
        reason=ACCOUNT_REASON,
    )
    session.commit()
    return CreditRead(credit_left_cents=left)


# ── What may run ──────────────────────────────────────────────────────────


def accounts_with_apps(session: Session) -> list[int]:
    """Every account that has an app, deleted accounts included."""
    return list(
        session.exec(
            select(DeploymentORM.user_id)
            .where(DeploymentORM.deleted_at.is_(None))
            .distinct()
            .order_by(DeploymentORM.user_id)
        )
    )


@dataclass(frozen=True)
class Enforced:
    """What one check of an account did."""

    stopped: int
    started: int
    # For the email to administrators, which leaves out repeated attempts.
    report: AccountApps


def enforce(session: Session, *, user_id: int, now: datetime) -> Enforced:
    """Stop the apps that nothing pays for, start those that may run again, and email
    their owner. Doing it again changes nothing."""
    account = _lock_account(session, user_id)
    assert account is not None
    result = _account_preview(session, account, now=now)
    apps = _locked_apps(session, account.id)
    failed = [
        FailedApp(
            app.display_name, app.hostname, "stop" if row.reason == POWER_REASON_PAYMENT else "start"
        )
        for app in apps
        if (row := power.failed_since(session, app, since=now - timedelta(hours=1)))
    ]
    held: list[App] = []
    started: list[App] = []
    stopped_count = started_count = 0
    for app in apps:
        if may_run(result.runs, covered=_covered(app)):
            if power.can_release(session, app, now=now):
                released = _release(session, app, now=now)
                started_count += released.runs
                if released.runs and released.first:
                    started.append(_as_app(app))
        elif power.can_hold(session, app, now=now):
            owner_stopped = (
                power.owners_choice(session, app.id) == POWER_STATE_STOPPED
            )
            first = power.hold(session, app, now=now)
            stopped_count += not owner_stopped
            if first:
                held.append(_as_app(app, owner_stopped=owner_stopped))

    announced = sum(not app.owner_stopped for app in held)
    uncovered = any(not app.covered for app in held)
    if account.deleted_at is None:
        _email_owner(session, account, result, held=held, started=started, now=now)
    session.commit()
    return Enforced(
        stopped=stopped_count,
        started=started_count,
        report=AccountApps(
            email=account.email,
            stopped=announced,
            used_up="credit" if uncovered else "free allowance",
            failed=failed,
        ),
    )


def _email_owner(
    session: Session,
    account: UserORM,
    result: Preview,
    *,
    held: list[App],
    started: list[App],
    now: datetime,
) -> None:
    """Queue what follows from a check: about the apps it held and started, and the
    warnings and reminders that are due."""
    read = _read(session, account, result, now=now)
    apps = _apps(session, account.id)
    running = [_as_app(app) for app in apps if _runs(app)]
    if any(not app.covered for app in held):
        billing_emails.credit_used_up(session, account.id, read, held, running)
    elif stopped := [app for app in held if not app.owner_stopped]:
        billing_emails.allowance_used_up(session, account.id, read, stopped)
    if started:
        billing_emails.apps_restarted(session, account.id, read, started)

    if read.nearly_used == "allowance":
        billing_emails.allowance_warning(session, account.id, read, running)
    elif read.nearly_used == "credit":
        grant = _last_grant(session, account.id)
        assert grant is not None
        billing_emails.credit_warning(
            session,
            account.id,
            read,
            running,
            granted_cents=grant.amount_cents,
            granted_at=grant.created_at,
        )

    today = now.date()
    kept = [
        app
        for app in map(_as_app, apps)
        if app.kept_until
        and app.kept_until >= today
        and not may_run(result.runs, covered=app.covered)
    ]
    kept.sort(key=lambda app: app.kept_until)
    for day in sorted({app.kept_until for app in kept}):
        due = [days for days in REMIND_DAYS if (day - today).days <= days]
        if due:
            billing_emails.deletion_warning(
                session, account.id, kept, dedupe_key=f"{_reminder_key(day)}{min(due)}"
            )


def _reminder_key(kept_until: date) -> str:
    """What the dedupe keys of all reminders of a date start with."""
    return f"{kept_until:%Y-%m-%d}:"


def _nearly_used(
    session: Session, account: UserORM, result: Preview, apps: list[DeploymentORM]
) -> NearlyUsed | None:
    """Which of the allowance and the credit is at least 80% used, if apps that run now
    would stop without the rest."""
    covered = [_covered(app) for app in apps if _runs(app)]
    if result.runs == "covered":
        nearly = result.allowance_left_cents * 5 <= get_settings().free_allowance_cents
        return "allowance" if nearly and any(covered) else None
    if result.runs == "none" or _is_paying(account):
        return None
    need_credit = any(not c or not result.allowance_left_cents for c in covered)
    grant = _last_grant(session, account.id) if need_credit else None
    nearly = grant is not None and result.credit_left_cents * 5 <= grant.amount_cents
    return "credit" if nearly else None


def _last_grant(session: Session, user_id: int) -> CreditORM | None:
    return session.exec(
        select(CreditORM)
        .where(CreditORM.user_id == user_id, CreditORM.amount_cents > 0)
        .order_by(CreditORM.created_at.desc())
        .limit(1)
    ).first()


def max_apps(account: UserORM) -> int | None:
    """The most apps an account can have, or None without a maximum."""
    return None if _is_paying(account) else get_settings().free_max_apps


def require_can_add(session: Session, *, user: UserORM, product: ProductORM) -> None:
    """Refuse a new app that nothing would pay for, or one too many. Locks the account
    until the caller's transaction ends, so that two at once can't both be the last."""
    account = _lock_account(session, user.id)
    assert account is not None
    most = max_apps(account)
    if most is not None and len(_live_apps(session, account.id)) >= most:
        raise ConflictException(
            f"An account can have {most} {'app' if most == 1 else 'apps'}. Remove one to add "
            f"another, or contact {SUPPORT_EMAIL} if you need more.",
            code=CODE_TOO_MANY_APPS,
        )
    now = _utcnow()
    if may_run(
        _account_preview(session, account, now=now).runs, covered=product.free_allowance
    ):
        return
    if product.free_allowance:
        _, next_month = current_month(now)
        detail = (
            "This month's free allowance is used up. You can add this app from "
            f"{notifications.short_date(next_month)}."
        )
    else:
        detail = (
            f"You have no credit left, so this app can't be added. Contact {SUPPORT_EMAIL} "
            "if you'd like to use it."
        )
    raise ConflictException(detail, code=CODE_NOTHING_PAYS)


def record_deletion(
    session: Session, deployment: DeploymentORM, *, actor_user_id: int | None
) -> None:
    """Record that someone else than its owner deletes an app, and tell the owner if it was
    past its date. In the caller's transaction, before the app is marked as deleted."""
    if actor_user_id == deployment.user_id:
        return
    session.add(
        AuditLogORM(
            user_id=deployment.user_id,
            actor_user_id=actor_user_id,
            action=AuditAction.APP_DELETED,
            detail={"deployment_id": str(deployment.id)},
        )
    )
    account = deployment.user
    if account.deleted_at is not None or not _past_its_date(
        deployment, _account_preview(session, account).runs, today=_utcnow().date()
    ):
        return
    billing_emails.app_deleted(
        session,
        account.id,
        _as_app(deployment),
        stopped_at=deployment.desired_power.created_at,
        has_others=len(_live_apps(session, account.id)) > 1,
    )


def _past_its_date(app: DeploymentORM, runs: Runs, *, today: date) -> bool:
    kept_until = app.power.kept_until
    return (
        kept_until is not None and kept_until < today and not may_run(runs, covered=_covered(app))
    )


def _past_date(session: Session, *, now: datetime | None) -> list[PastDateApp]:
    """The apps that were kept until a day that has passed, oldest first."""
    now = now or _utcnow()
    held = session.exec(
        select(DeploymentORM)
        .join(DeploymentPowerORM, DeploymentPowerORM.id == DeploymentORM.desired_power_id)
        .where(
            DeploymentORM.deleted_at.is_(None),
            DeploymentPowerORM.reason == POWER_REASON_PAYMENT,
        )
    ).all()
    today = now.date()
    late = [app for app in held if (app.power.kept_until or today) < today]
    runs = {
        account.id: _account_preview(session, account, now=now).runs
        for account in {app.user_id: app.user for app in late}.values()
    }
    late = [app for app in late if _past_its_date(app, runs[app.user_id], today=today)]
    if not late:
        return []
    stored = dict(
        session.exec(
            select(DeploymentStorageORM.deployment_id, func.sum(DeploymentStorageORM.used_bytes))
            .where(DeploymentStorageORM.deployment_id.in_([app.id for app in late]))
            .group_by(DeploymentStorageORM.deployment_id)
        ).all()
    )
    reminders = session.exec(
        select(
            NotificationORM.recipient_user_id, NotificationORM.dedupe_key, NotificationORM.sent_at
        )
        .where(
            NotificationORM.kind == "data.deletion_warning",
            NotificationORM.recipient_user_id.in_(list(runs)),
            NotificationORM.sent_at.is_not(None),
        )
    ).all()
    return sorted(
        (
            PastDateApp(
                deployment_id=app.id,
                user_id=app.user_id,
                email=app.user.email,
                name=app.display_name,
                hostname=app.hostname,
                stopped_at=app.desired_power.created_at,
                kept_until=app.power.kept_until,
                stored_bytes=int(stored.get(app.id, 0)),
                reminded_at=max(
                    (
                        sent_at
                        for user_id, key, sent_at in reminders
                        if user_id == app.user_id
                        and key.startswith(_reminder_key(app.power.kept_until))
                    ),
                    default=None,
                ),
            )
            for app in late
        ),
        key=lambda app: (app.stopped_at, app.name),
    )


@dataclass(frozen=True)
class _Released:
    runs: bool
    first: bool


def _release(session: Session, app: DeploymentORM, *, now: datetime) -> _Released:
    first = power.release(session, app, now=now)
    return _Released(runs=_runs(app), first=first)


def _covered(app: DeploymentORM) -> bool:
    return app.desired_template.product.free_allowance


def _runs(app: DeploymentORM) -> bool:
    """Whether an app is meant to run. One whose installation failed never has."""
    never_ran = app.status == DEPLOYMENT_STATUS_ERROR and app.applied_release_id is None
    return app.power.desired == POWER_STATE_RUNNING and not never_ran


def _as_app(app: DeploymentORM, *, owner_stopped: bool = False) -> App:
    return App(
        name=app.display_name,
        hostname=app.hostname,
        covered=_covered(app),
        owner_stopped=owner_stopped,
        kept_until=app.power.kept_until,
    )


def _apps(session: Session, user_id: int) -> list[DeploymentORM]:
    """An account's apps, by name."""
    return list(
        session.exec(
            select(DeploymentORM)
            .where(DeploymentORM.user_id == user_id, DeploymentORM.deleted_at.is_(None))
            .order_by(func.lower(DeploymentORM.display_name))
        )
    )


def _locked_apps(session: Session, user_id: int) -> list[DeploymentORM]:
    """An account's apps, each locked. Its account has to be locked first."""
    for deployment_id in sorted(_live_apps(session, user_id)):
        power.locked_deployment(session, deployment_id=deployment_id)
    return _apps(session, user_id)


def _announce_bill(
    session: Session,
    user_id: int,
    *,
    month: datetime,
    lines: list[BillLine],
    live: set[UUID],
    credit_left: int,
) -> None:
    """Queue the monthly email about a bill that comes to nothing."""
    euro, md = notifications.euro, notifications.md
    not_charged = -_amount(lines, NOT_CHARGED)
    payers = [
        payer
        for payer, description in (("your free allowance", FREE_ALLOWANCE), ("your credit", CREDIT))
        if _amount(lines, description)
    ]
    who = " and ".join(payers)
    covers = f"{who[:1].upper()}{who[1:]} {'covers' if len(payers) == 1 else 'cover'}"
    if not payers:
        text = f"We don't charge you for what you used in {month:%B}."
    elif not_charged:
        text = (
            f"{covers} all but {euro(not_charged)} of what you used in {month:%B}. "
            "We don't charge you for the rest."
        )
    else:
        text = f"{covers} everything you used in {month:%B}."
    heading = "No payment due: this month's on us"
    if _amount(lines, CREDIT) and not not_charged:
        heading = f"No payment due: covered by your credit, {euro(credit_left)} left"

    rows = [f"| {month:%B %Y} | Amount |", "|---|--:|"]
    for line in lines:
        name = md(line.description)
        if line.deployment_id and line.deployment_id not in live:
            name += " (deleted)"
        if line.hostname:
            name += f"<br>*{md(line.hostname)}*"
        rows.append(f"| {name} | {euro(line.net_cents)} |")
    rows.append(f"| **To pay** | **{euro(sum(line.net_cents for line in lines))}** |")
    table = "\n".join(rows)
    kept = [
        app
        for app in map(_as_app, _apps(session, user_id))
        if app.kept_until and app.kept_until >= _utcnow().date()
    ]
    # With credit, they are about to start.
    stopped = f"{billing_emails.still_stopped(kept)}\n\n" if kept and not credit_left else ""
    notifications.queue(
        session,
        kind="bill.nothing_due",
        user_id=user_id,
        subject=f"No payment due for {month:%B}",
        heading=heading,
        body=(
            f"{text}\n\n{table}\n\n{stopped}"
            "Freepod is free for now. We'll tell you at least 30 days before that changes."
        ),
        action=notifications.link("View your bill", "/settings/billing"),
        reason=ACCOUNT_REASON,
        dedupe_key=f"{month:%Y-%m}",
    )


def _month_totals(
    session: Session, *, period_end: datetime, usage: dict[int, Months] | None = None
) -> MonthTotals | None:
    """What a closed month's bills add up to, or None from before billing started."""
    month = _month_of(period_end)
    if month < _billing_start():
        return None
    usage = usage if usage is not None else _open_usage(session, until=period_end)
    missing = sum(month in months for months in usage.values())
    bills = [
        [BillLine.model_validate(line) for line in lines]
        for lines in session.exec(select(BillORM.lines).where(BillORM.period_end == period_end))
    ]
    return MonthTotals(
        period_end=period_end,
        bills=len(bills),
        missing=missing,
        behind=usage_behind(session, until=period_end, settings=get_settings()) if missing else [],
        used_cents=sum(line.net_cents for bill in bills for line in bill if line.deployment_id),
        allowance_cents=-sum(_amount(bill, FREE_ALLOWANCE) for bill in bills),
        credit_cents=-sum(_amount(bill, CREDIT) for bill in bills),
        not_charged_cents=-sum(_amount(bill, NOT_CHARGED) for bill in bills),
        not_charged_accounts=sum(_amount(bill, NOT_CHARGED) != 0 for bill in bills),
    )


def _account_preview(
    session: Session, account: UserORM, *, now: datetime | None = None
) -> Preview:
    this_month, next_month = current_month(now)
    return preview(
        _open_usage(session, until=next_month, user_id=account.id)[account.id],
        this_month=this_month,
        balance=_balance(session, account.id),
        paying=_is_paying(account),
        allowance_cents=get_settings().free_allowance_cents,
    )


def _open_usage(
    session: Session, *, until: datetime, user_id: int | None = None
) -> dict[int, Months]:
    """What each app cost before `until`, per account and month without a bill."""
    usage: dict[int, Months] = defaultdict(dict)
    params = {"billing_start": _billing_start(), "until": until, "user_id": user_id}
    for row in session.execute(OPEN_USAGE, params):
        usage[row.user_id].setdefault(row.month, []).append(
            AppCost(
                name=row.name,
                hostname=row.hostname,
                deployment_id=row.deployment_id,
                free_allowance=row.free_allowance,
                cents=row.cents,
            )
        )
    return usage


def _amount(lines: list[BillLine], description: str) -> int:
    """The amount of the line that isn't an app's and has this description, or 0."""
    return sum(
        line.net_cents
        for line in lines
        if line.deployment_id is None and line.description == description
    )


def _live_account(session: Session, user_id: int) -> UserORM:
    account = session.get(UserORM, user_id)
    if account is None or account.deleted_at is not None:
        raise NotFoundException("User not found")
    return account


def _lock_account(session: Session, user_id: int) -> UserORM | None:
    """The account, or None, locked against other changes to its credit and bills. Rows that only
    refer to it can still be added."""
    return session.exec(
        select(UserORM)
        .where(UserORM.id == user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).one_or_none()


def _balance(session: Session, user_id: int) -> int:
    return session.exec(
        select(func.coalesce(func.sum(CreditORM.amount_cents), 0)).where(
            CreditORM.user_id == user_id
        )
    ).one()


def _live_apps(session: Session, user_id: int) -> set[UUID]:
    live = select(DeploymentORM.id).where(
        DeploymentORM.user_id == user_id, DeploymentORM.deleted_at.is_(None)
    )
    return set(session.exec(live))


def _is_paying(account: UserORM) -> bool:
    return account.mollie_customer_id is not None


def _billing_start() -> datetime:
    return datetime.combine(get_settings().billing_start, time.min)


def _month_of(period_end: datetime) -> datetime:
    """The start of the month that a period ends."""
    return current_month(period_end - timedelta(microseconds=1))[0]


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
