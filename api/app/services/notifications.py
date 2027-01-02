"""Queueing notifications for people (notification-outbox).

The API does not deliver mail: it queues a row in the caller's transaction and
`daemons/notifier/` renders and sends it. The body is Markdown, so every value
a producer interpolates goes through `md` first; the producer's own links stay
links.

The notifier adds an unsubscribe link to every kind that allows it, and skips
recipients who used it; producers need not know. The link holds the
notification's random id, which stands for its recipient and kind.
"""

from __future__ import annotations

import string
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from app.config import get_settings
from app.models import (
    NotificationKindORM,
    NotificationOptoutORM,
    NotificationORM,
    UnsubscribeRead,
)
from app.services.errors import NotFoundException

_ESCAPES = str.maketrans({c: "\\" + c for c in string.punctuation})


def md(text: str) -> str:
    """`text` as literal Markdown: CommonMark lets a backslash escape any ASCII
    punctuation, so nothing in it can open a link, emphasis or HTML."""
    return text.translate(_ESCAPES)


NAME_MAX = 64


def display_name(name: str | None, email: str) -> str | None:
    """`name` with its whitespace collapsed, or None when it is missing, the
    email itself, or longer than `NAME_MAX`."""
    name = " ".join((name or "").split())
    if not name or len(name) > NAME_MAX or name.lower() == email.lower():
        return None
    return name


def person(name: str | None, email: str) -> str:
    """A person as Markdown: their display name with their email beside it, or
    the email alone. A display name is free text, so the email always comes along."""
    name = display_name(name, email)
    return f"{md(name)} ({md(email)})" if name else md(email)


def person_text(name: str | None, email: str) -> str:
    """`person` as plain text, for a subject."""
    name = display_name(name, email)
    return f"{name} ({email})" if name else email


@dataclass(frozen=True)
class Action:
    label: str
    url: str


def link(label: str, path: str) -> Action | None:
    """An action that opens a page of the dashboard, or None where that is served over
    plain HTTP, as in local development: an action may not link to that."""
    url = f"{get_settings().base_url.rstrip('/')}{path}"
    return Action(label, url) if url.startswith("https://") else None


def euro(cents: int) -> str:
    """An amount as people read it: €1,234.50, or −€1.25 below zero."""
    whole, rest = divmod(abs(cents), 100)
    return f"{'−' if cents < 0 else ''}€{whole:,}.{rest:02d}"


def long_date(day: date) -> str:
    """March 3, 2027."""
    return f"{day:%B} {day.day}, {day.year}"


def short_date(day: date) -> str:
    """February 1."""
    return f"{day:%B} {day.day}"


def queue(
    session: Session,
    *,
    kind: str,
    subject: str,
    body: str,
    reason: str,
    user_id: int | None = None,
    email: str | None = None,
    heading: str | None = None,
    action: Action | None = None,
    dedupe_key: str | None = None,
) -> None:
    """Queue one notification for one recipient, a user or an address, in the
    caller's transaction. Never commits.

    With a dedupe key, a second notification of the same kind and key is
    dropped. `ON CONFLICT` names no target, as naming one needs SELECT on its
    columns, which producer roles lack; the only other unique key is the id.
    """
    values = {
        "kind": kind,
        "recipient_user_id": user_id,
        "recipient_email": email,
        "subject": subject,
        "heading": heading,
        "body": body,
        "action_label": action.label if action else None,
        "action_url": action.url if action else None,
        "reason": reason,
        "dedupe_key": dedupe_key,
    }
    session.execute(insert(NotificationORM.__table__).values(**values).on_conflict_do_nothing())


def _unsubscribe_target(session: Session, notification_id: UUID) -> tuple[int, str, str]:
    """The recipient, kind and kind's description an unsubscribe link stands for."""
    row = session.exec(
        select(NotificationORM.recipient_user_id, NotificationKindORM.kind, NotificationKindORM.description)
        .join(NotificationKindORM, NotificationKindORM.kind == NotificationORM.kind)
        .where(
            NotificationORM.id == notification_id,
            NotificationORM.recipient_user_id.is_not(None),
            NotificationKindORM.unsubscribable,
        )
    ).one_or_none()
    if row is None:
        raise NotFoundException("This unsubscribe link doesn't work")
    return row


def read_unsubscribe(session: Session, notification_id: UUID) -> UnsubscribeRead:
    user_id, kind, description = _unsubscribe_target(session, notification_id)
    optout = session.get(NotificationOptoutORM, (user_id, kind))
    return UnsubscribeRead(description=description, unsubscribed=optout is not None)


def set_unsubscribed(session: Session, notification_id: UUID, unsubscribed: bool) -> UnsubscribeRead:
    """Stop or resume the kind of email this notification is, for its recipient."""
    user_id, kind, description = _unsubscribe_target(session, notification_id)
    if unsubscribed:
        optout = insert(NotificationOptoutORM.__table__).values(user_id=user_id, kind=kind)
        session.execute(optout.on_conflict_do_nothing())
    else:
        session.execute(
            delete(NotificationOptoutORM).where(
                NotificationOptoutORM.user_id == user_id, NotificationOptoutORM.kind == kind
            )
        )
    session.commit()
    return UnsubscribeRead(description=description, unsubscribed=unsubscribed)
