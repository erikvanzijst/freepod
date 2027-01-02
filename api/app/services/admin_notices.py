"""Notices to every administrator about new accounts, new deployments and billing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlmodel import Session, select

from app.models import DeploymentORM, MonthTotals, UserORM
from app.services import notifications

md = notifications.md


def _notify_admins(
    session: Session,
    *,
    kind: str,
    subject: str,
    heading: str,
    body: str,
    panel: str,
    actor_id: int | None = None,
    dedupe_key: str | None = None,
) -> None:
    """Queue a notice to every administrator but the one who caused it, if anyone did."""
    admins = select(UserORM.id).where(
        UserORM.is_admin.is_(True),  # type: ignore[attr-defined]
        UserORM.deleted_at.is_(None),  # type: ignore[union-attr]
    )
    if actor_id is not None:
        admins = admins.where(UserORM.id != actor_id)
    action = notifications.link(f"View {panel}", f"/admin/{panel}")
    for admin_id in session.exec(admins).all():
        notifications.queue(
            session,
            kind=kind,
            user_id=admin_id,
            subject=subject,
            heading=heading,
            body=body,
            action=action,
            reason="You received this email because you are a Freepod administrator.",
            dedupe_key=dedupe_key,
        )


def _details(rows: list[tuple[str, str | None]]) -> str:
    return "\n".join(f"- **{label}:** {value}" for label, value in rows if value is not None)


def account_created(session: Session, user: UserORM, *, ip: str | None) -> None:
    """Queue the notice for a user record that was just flushed."""
    who = notifications.person(user.display_name, user.email)
    details = _details([
        ("Name", md(user.display_name) if user.display_name else None),
        ("Email", md(user.email)),
        ("Account", str(user.id)),
        ("Subject", md(user.keycloak_subject) if user.keycloak_subject else None),
        ("IP address", md(ip) if ip else None),
        ("Created", f"{user.created_at:%-d %B %Y, %H:%M} UTC"),
    ])
    _notify_admins(
        session,
        kind="admin.account_created",
        subject=f"New account: {notifications.person_text(user.display_name, user.email)}",
        heading="A new account was created",
        body=f"{who} signed in to Freepod for the first time.\n\n{details}",
        panel="users",
        actor_id=user.id,
    )


def deployment_created(
    session: Session,
    deployment: DeploymentORM,
    *,
    owner: UserORM,
    product: str,
) -> None:
    at = f" at <https://{deployment.hostname}>" if deployment.hostname else ""
    who = notifications.person(owner.display_name, owner.email)
    details = _details([
        ("Product", md(product)),
        ("Owner", who),
        ("Handle", md(owner.handle) if owner.handle else None),
        ("Deployment", md(deployment.name)),
    ])
    _notify_admins(
        session,
        kind="admin.deployment_created",
        subject=f"New deployment: {product} by "
        f"{notifications.person_text(owner.display_name, owner.email)}",
        heading="A new app was deployed",
        body=f"{who} deployed {md(product)}{at}.\n\n{details}",
        panel="deployments",
        actor_id=owner.id,
    )


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def month_billed(
    session: Session, totals: MonthTotals, *, month: str, dedupe_key: str, past_date: int
) -> None:
    """Queue the notice that every bill of a month has been made."""
    euro = notifications.euro
    not_charged = euro(totals.not_charged_cents)
    if totals.not_charged_accounts:
        not_charged += f", for {_count(totals.not_charged_accounts, 'account')}"
    details = _details([
        ("Used", euro(totals.used_cents)),
        ("Free allowance", euro(totals.allowance_cents)),
        ("Credit", euro(totals.credit_cents)),
        ("Not charged", not_charged),
        ("Kept past their date", _count(past_date, "app") if past_date else None),
    ])
    _notify_admins(
        session,
        kind="admin.billing_summary",
        subject=f"{month} is billed: {_count(totals.bills, 'bill')}",
        heading=f"{month} is billed",
        body=f"All bills for {month} have been made.\n\n{details}",
        panel="billing",
        dedupe_key=dedupe_key,
    )


@dataclass(frozen=True)
class FailedApp:
    """An app that couldn't be stopped or started."""

    name: str
    hostname: str | None
    did: Literal["stop", "start"]


@dataclass(frozen=True)
class AccountApps:
    """What the hourly check stopped of one account, and found that had failed."""

    email: str
    stopped: int
    used_up: Literal["free allowance", "credit"]
    failed: list[FailedApp]


def apps_stopped(session: Session, accounts: list[AccountApps]) -> None:
    """Queue the notice that the hourly check stopped apps, or that some failed to stop or
    start. Without either, nothing."""
    stopped = [a for a in accounts if a.stopped]
    failed = [(a.email, app) for a in accounts for app in a.failed]
    parts = []
    if stopped:
        rows = [
            (md(a.email), f"{_count(a.stopped, 'app')}, {a.used_up} used up") for a in stopped
        ]
        parts.append(
            "The hourly check has stopped these apps, because nothing pays for them anymore:\n\n"
            + _details(rows)
        )
    if failed:
        parts.append(
            "These apps failed to stop or start. They are tried again once a day:\n\n"
            + "\n".join(
                f"- {md(app.name)} of **{md(email)}**"
                f"{f' ({md(app.hostname)})' if app.hostname else ''}: didn't {app.did}"
                for email, app in failed
            )
        )
    if stopped:
        parts.append(
            "Did you expect this? If not, check the free allowance and the prices. To start an "
            "account's apps again, grant it credit."
        )
    if len(stopped) > 1:
        subject = f"Apps of {len(stopped)} accounts have stopped"
    elif stopped:
        [one] = stopped
        have = "has" if one.stopped == 1 else "have"
        subject = f"{_count(one.stopped, 'app')} of {one.email} {have} stopped"
    elif len(failed) == 1:
        [(email, app)] = failed
        subject = f"{app.name} of {email} didn't {app.did}"
    elif failed:
        subject = f"{len(failed)} apps didn't stop or start"
    else:
        return
    _notify_admins(
        session,
        kind="admin.apps_stopped",
        subject=subject,
        heading=subject,
        body="\n\n".join(parts),
        panel="billing",
    )


def month_delayed(session: Session, totals: MonthTotals, *, month: str, dedupe_key: str) -> None:
    """Queue the notice that a month's bills are still missing, and why."""
    if totals.behind:
        usage = " and ".join(source.usage for source in totals.behind)
        why = f"{usage} {'is' if len(totals.behind) == 1 else 'are'} behind"
        text = (
            f"Not all of {month}'s usage has been recorded, so no bills have been made. "
            "Billing tries again every hour."
        )
        recorded = min(
            (s.recorded_through for s in totals.behind if s.recorded_through), default=None
        )
    else:
        usage, recorded = None, None
        why = f"{_count(totals.missing, 'bill')} failed"
        text = (
            f"All of {month}'s usage has been recorded, but some bills couldn't be made. "
            "Billing tries again every hour, and the worker's log says why."
        )
    details = _details([
        ("Behind", usage),
        ("Recorded up to", f"{recorded:%B %-d, %Y, %H:%M} UTC" if recorded else None),
        ("Accounts waiting", str(totals.missing)),
    ])
    _notify_admins(
        session,
        kind="admin.billing_delayed",
        subject=f"{month} can't be billed yet: {why}",
        heading=f"{month} can't be billed yet",
        body=f"{text}\n\n{details}",
        panel="usage",
        dedupe_key=dedupe_key,
    )
