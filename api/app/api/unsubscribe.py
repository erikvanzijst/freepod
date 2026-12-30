from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Path
from sqlmodel import Session

from app.db import get_session
from app.models import UnsubscribeRead, UnsubscribeUpdate
from app.services import notifications

router = APIRouter(prefix="/unsubscribe", tags=["unsubscribe"])

ID_DESCRIPTION = "The notification's ID, from the unsubscribe link in its email."
NOT_FOUND = {404: {"description": "No email with an unsubscribe link has this ID."}}


@router.get(
    "/{notification_id}",
    response_model=UnsubscribeRead,
    summary="Show what an unsubscribe link is for",
    response_description="When these emails are sent, and whether the recipient unsubscribed.",
    responses=NOT_FOUND,
)
def read_unsubscribe(
    notification_id: UUID = Path(..., description=ID_DESCRIPTION),
    session: Session = Depends(get_session),
) -> UnsubscribeRead:
    """Show which emails an unsubscribe link is for.

    ## Authorization
    None: whoever holds the link may use it. It reveals nothing about the
    recipient or the email.

    ## Behavior
    Changes nothing, so a mail scanner that follows the link unsubscribes no one.
    """
    return notifications.read_unsubscribe(session, notification_id)


@router.put(
    "/{notification_id}",
    response_model=UnsubscribeRead,
    summary="Unsubscribe from a kind of email, or undo it",
    response_description="The new state.",
    responses=NOT_FOUND,
)
def set_unsubscribed(
    payload: UnsubscribeUpdate,
    notification_id: UUID = Path(..., description=ID_DESCRIPTION),
    session: Session = Depends(get_session),
) -> UnsubscribeRead:
    """Stop or resume every email of the same kind to the same recipient.

    ## Authorization
    None: whoever holds the link may use it.

    ## Behavior
    Idempotent. Emails that are queued but not sent yet are stopped too.
    """
    return notifications.set_unsubscribed(session, notification_id, payload.unsubscribed)
