"""The emails to an account's owner about what is left to pay for their apps, and about
apps that stop, start again or are deleted because of it (app-funding).

Each is queued in the caller's transaction. Nobody can unsubscribe from them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlmodel import Session

from app.models import BillingRead
from app.services import notifications
from app.services.notifications import euro, long_date, md, short_date

ACCOUNT_REASON = "You received this email because you have a Freepod account."
SUPPORT_EMAIL = "support@freepod.eu"
_SUPPORT = f"[{SUPPORT_EMAIL}](mailto:{SUPPORT_EMAIL})"


@dataclass(frozen=True)
class App:
    """An app as an email mentions it."""

    name: str
    hostname: str | None
    covered: bool
    # Its owner had stopped it before the platform did.
    owner_stopped: bool = False
    kept_until: date | None = None


def app_list(apps: list[App]) -> str:
    return "\n".join(f"- {_with_address(app)}" for app in apps)


def names(apps: list[App]) -> str:
    """Immich, Nextcloud and Blog."""
    *most, last = [md(app.name) for app in apps]
    return f"{', '.join(most)} and {last}" if most else last


def _with_address(app: App) -> str:
    return f"{md(app.name)} ({md(app.hostname)})" if app.hostname else md(app.name)


def _whose(covers_all: bool) -> str:
    return "Your apps" if covers_all else "The apps you build yourself"


def _one(apps: list[App], one: str, more: str) -> str:
    return one if len(apps) == 1 else more


def _queue(session: Session, kind: str, user_id: int, action: tuple[str, str], **kwargs) -> None:
    notifications.queue(
        session,
        kind=kind,
        user_id=user_id,
        action=notifications.link(*action),
        reason=ACCOUNT_REASON,
        **kwargs,
    )


_USAGE = ("View your usage", "/settings/usage")
_CREDIT = ("View your credit", "/settings/billing")
_DASHBOARD = ("Open your dashboard", "/")


def allowance_warning(session: Session, user_id: int, billing: BillingRead, running: list[App]) -> None:
    allowance = billing.allowance_cents
    used = allowance - billing.allowance_left_cents
    _queue(
        session,
        "allowance.warning",
        user_id,
        _USAGE,
        subject=f"You've used {used * 100 // allowance}% of this month's free allowance",
        body=(
            f"{_whose(billing.allowance_covers_all)} have used **{euro(used)}** of this month's "
            f"**{euro(allowance)}** free allowance:\n\n"
            f"{app_list([app for app in running if app.covered])}\n\n"
            "If it runs out, they stop until you get a new allowance on "
            f"**{short_date(billing.month_end)}**. Your data is safe.\n\n"
            f"Do you need more this month? Let us know at {_SUPPORT}."
        ),
        dedupe_key=f"{billing.month_start:%Y-%m}",
    )


def allowance_used_up(session: Session, user_id: int, billing: BillingRead, stopped: list[App]) -> None:
    until = short_date(billing.month_end)
    _queue(
        session,
        "allowance.used_up",
        user_id,
        _USAGE,
        subject=f"Your apps have stopped until {until}",
        heading="This month's free allowance is used up",
        body=(
            f"{_whose(billing.allowance_covers_all)} have used all of this month's "
            f"**{euro(billing.allowance_cents)}** free allowance, so they have stopped for now:\n\n"
            f"{app_list(stopped)}\n\n"
            f"They start again by themselves on **{until}**, when you get a new allowance. "
            "Your data is safe.\n\n"
            f"Can't wait until then? Let us know at {_SUPPORT}."
        ),
    )


def credit_warning(
    session: Session,
    user_id: int,
    billing: BillingRead,
    running: list[App],
    *,
    granted_cents: int,
    granted_at: datetime,
) -> None:
    first = [app for app in running if not app.covered]
    others = [app for app in running if app.covered]
    until = short_date(billing.month_end)
    if not first:
        text = (
            f"When it runs out, your apps stop until you get a new allowance on **{until}**. "
            "Your data stays safe."
        )
    else:
        text = f"When it runs out, {names(first)} {_one(first, 'stops', 'stop')}. Your data stays safe."
        if others and billing.allowance_left_cents:
            text += (
                f"\n{names(others)} {_one(others, 'keeps', 'keep')} running for as long as your "
                f"free allowance of {euro(billing.allowance_cents)} a month covers "
                f"{_one(others, 'it', 'them')}."
            )
        elif others:
            text += (
                f"\n{names(others)} {_one(others, 'stops', 'stop')} too, until you get a new "
                f"allowance on **{until}**."
            )
    _queue(
        session,
        "credit.warning",
        user_id,
        _CREDIT,
        subject="Your credit is almost used up",
        body=(
            f"You have **{euro(billing.credit_left_cents)}** left of your "
            f"**{euro(granted_cents)}** credit.\n\n{text}\n\n"
            f"Would you like to keep everything running? Let us know at {_SUPPORT}."
        ),
        dedupe_key=granted_at.isoformat(),
    )


def credit_used_up(
    session: Session, user_id: int, billing: BillingRead, held: list[App], running: list[App]
) -> None:
    """`held` are the apps that were just stopped, and `running` those that still run."""
    listed = [app for app in held if not app.covered]
    also_stopped = [app for app in held if app.covered and not app.owner_stopped]
    until = short_date(billing.month_end)
    stopped = [app for app in listed if not app.owner_stopped]
    if stopped:
        rows = [
            f"- {_with_address(app)}{', which you had already stopped' if app.owner_stopped else ''}"
            for app in listed
        ]
        text = (
            f"Your credit has run out, so {_one(listed, 'this app has', 'these apps have')} "
            "stopped for now:\n\n" + "\n".join(rows)
        )
    else:
        text = (
            f"Your credit has run out. You had already stopped {_one(listed, 'this app', 'these apps')}, "
            f"and {_one(listed, 'it', 'they')} can't be started without credit:\n\n{app_list(listed)}"
        )
    subject = "Your credit is used up"
    if stopped or also_stopped:
        subject += " and your apps have stopped" if not running else " and some of your apps have stopped"

    their = _one(listed, "this app and its data become", "these apps and their data become")
    parts = [
        text,
        f"Your data is safe, and we keep it until **{long_date(listed[0].kept_until)}**. After that, "
        f"{their} eligible for deletion. We'll remind you well before then.",
        f"Would you like to keep using {_one(listed, 'it', 'them')}? Let us know at {_SUPPORT}.",
    ]
    if also_stopped:
        parts.append(
            f"{names(also_stopped)} {_one(also_stopped, 'has', 'have')} stopped"
            f"{' too' if stopped else ''}, until you get a new allowance on **{until}**."
        )
    elif others := [app for app in running if app.covered]:
        parts.append(
            f"{names(others)} {_one(others, 'keeps', 'keep')} running on your free allowance. If "
            f"that runs out too, {_one(others, 'it stops', 'they stop')} until the 1st of the next month."
        )
    _queue(
        session,
        "credit.used_up",
        user_id,
        _CREDIT,
        subject=subject,
        heading="Your credit is used up",
        body="\n\n".join(parts),
    )


def apps_restarted(session: Session, user_id: int, billing: BillingRead, started: list[App]) -> None:
    body = (
        f"{_one(started, 'This app has', 'These apps have')} started again:\n\n{app_list(started)}"
    )
    if any(app.covered for app in started):
        body += (
            f"\n\nYour free allowance for {billing.month_start:%B} is "
            f"**{euro(billing.allowance_cents)}**."
        )
    _queue(
        session,
        "spending.apps_restarted",
        user_id,
        _DASHBOARD,
        subject=f"Your {_one(started, 'app is', 'apps are')} running again",
        body=body,
    )


def deletion_warning(session: Session, user_id: int, held: list[App], *, dedupe_key: str) -> None:
    """`held` are the stopped apps that still have their date ahead, the first one first."""
    rows = [f"- {_with_address(app)}: kept until **{long_date(app.kept_until)}**" for app in held]
    _queue(
        session,
        "data.deletion_warning",
        user_id,
        _CREDIT,
        subject=(
            f"We keep your stopped {_one(held, 'app', 'apps')} until {short_date(held[0].kept_until)}"
        ),
        heading=f"Your {_one(held, 'app', 'apps')} can still be kept",
        body=(
            f"{_one(held, 'This app is', 'These apps are')} stopped, because your credit is used up:\n\n"
            + "\n".join(rows)
            + f"\n\nYour data is still safe, and you can keep it. Let us know at {_SUPPORT} before "
            "then, and we'll look for a solution together.\n\n"
            f"After that, {_one(held, 'the app and its data', 'the apps and their data')} become "
            "eligible for deletion. Once deleted, we can't bring them back."
        ),
        dedupe_key=dedupe_key,
    )


def app_deleted(
    session: Session, user_id: int, app: App, *, stopped_at: datetime, has_others: bool
) -> None:
    _queue(
        session,
        "data.deleted",
        user_id,
        _DASHBOARD,
        subject=f"{app.name} has been removed",
        body=(
            f"Your credit ran out, and {_with_address(app)} had been stopped since "
            f"**{long_date(stopped_at)}**. We kept it until **{long_date(app.kept_until)}**, and "
            "have now removed it and its data.\n\n"
            f"We can't bring it back, but your account{' and your other apps are' if has_others else ' is'} "
            "still here."
        ),
    )


def still_stopped(apps: list[App]) -> str:
    """The sentence of the monthly email about apps that are kept stopped."""
    first = min(app.kept_until for app in apps)
    at_least = "at least " if any(app.kept_until != first for app in apps) else ""
    return (
        f"{names(apps)} {_one(apps, 'is', 'are')} still stopped, because your credit is used up. "
        f"We keep {_one(apps, 'it', 'them')} until {at_least}{long_date(first)}."
    )
