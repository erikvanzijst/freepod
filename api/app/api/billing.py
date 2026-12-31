from __future__ import annotations

from fastapi import APIRouter, Depends, Path
from sqlmodel import Session

from app.db import get_session
from app.deps import require_admin, require_self
from app.models import BillingOverview, BillingRead, BillRead, CreditGrant, CreditRead, UserORM
from app.scopes import ACCOUNT_READ, ADMINISTRATION, requires
from app.services import billing

router = APIRouter(prefix="/users/{user_id}", tags=["billing"])
admin_router = APIRouter(prefix="/billing", tags=["billing"])

_FORBIDDEN_OTHERS = {403: {"description": "Caller may only read their own billing."}}
_ADMINS_ONLY = {403: {"description": "Administrators only."}}
_UNKNOWN = {404: {"description": "The account doesn't exist or was deleted."}}

_LINES = """
Each line is an app and its cost, or something that pays for it, below zero:
`Free allowance`, `Credit`, or `Not charged` for what neither covers. An app's
line has its `deployment_id`, and its `hostname` if it has one; the others have
neither. Amounts are integer euro cents excluding VAT, and `net_cents` is what
the lines add up to.
"""


@router.get(
    "/billing",
    openapi_extra=requires(ACCOUNT_READ),
    response_model=BillingRead,
    summary="Read an account's current month so far",
    response_description="The month's lines, and what is left of the allowance and credit.",
    responses={**_FORBIDDEN_OTHERS, **_UNKNOWN},
    description="""The current calendar month (UTC) as it would be billed if it ended now.

## Authorization
You may read your own billing; administrators may read any account's.

## Behavior"""
    + _LINES
    + """
`allowance_left_cents` is what is left of this month's `allowance_cents`; it
doesn't carry over. `allowance_covers_all` is false when it only pays for Custom
apps. `credit_left_cents` takes off this month's usage, and that of a past month
that isn't billed yet. `recorded_through` is how far usage has been measured.
""",
)
def get_billing(
    user_id: int = Path(..., description="ID of the account."),
    _: UserORM = Depends(require_self),
    session: Session = Depends(get_session),
) -> BillingRead:
    return billing.read_billing(session, user_id=user_id)


@router.get(
    "/bills",
    openapi_extra=requires(ACCOUNT_READ),
    response_model=list[BillRead],
    summary="List an account's bills",
    response_description="The account's bills, newest first.",
    responses={**_FORBIDDEN_OTHERS, **_UNKNOWN},
    description="""One bill per calendar month (UTC) in which the account's apps used something.

## Authorization
You may read your own bills; administrators may read any account's.

## Behavior
`period_end` is exclusive: February 1 for January's bill. A bill doesn't change
after it is made, also when an app is renamed or deleted.
"""
    + _LINES,
)
def list_bills(
    user_id: int = Path(..., description="ID of the account."),
    _: UserORM = Depends(require_self),
    session: Session = Depends(get_session),
) -> list[BillRead]:
    return billing.list_bills(session, user_id=user_id)


@router.post(
    "/credit",
    openapi_extra=requires(ADMINISTRATION),
    response_model=CreditRead,
    summary="Grant credit to an account",
    response_description="The credit the account now has left.",
    responses={**_ADMINS_ONLY, **_UNKNOWN},
    description="""Add to an account's credit, which pays for what the free allowance doesn't.

## Authorization
Administrators only, also for their own account.

## Behavior
`amount_cents` is in euro cents excluding VAT and must be more than zero.
`reason` is 1 to 200 characters. The account's owner gets an email with both.
""",
)
def grant_credit(
    payload: CreditGrant,
    user_id: int = Path(..., description="ID of the account."),
    current_user: UserORM = Depends(require_admin),
    session: Session = Depends(get_session),
) -> CreditRead:
    return billing.grant_credit(
        session,
        user_id=user_id,
        cents=payload.amount_cents,
        reason=payload.reason,
        actor_user_id=current_user.id,
    )


@admin_router.get(
    "",
    openapi_extra=requires(ADMINISTRATION),
    response_model=BillingOverview,
    summary="Read the billing of every account",
    response_description="Last month's totals, and every account's usage and credit.",
    responses=_ADMINS_ONLY,
    description="""What the last closed month's bills add up to, and where every account stands.

## Authorization
Administrators only.

## Behavior
`last_month` is null until a month has closed since billing started. Its
`missing` bills are still to be made; `behind` names the usage they wait for,
and is empty when nothing holds them up. Each account has its number of running
and stopped apps, what it used this month before anything pays for it, and the
credit it has left. Amounts are integer euro cents excluding VAT.
""",
)
def get_billing_overview(
    _: UserORM = Depends(require_admin),
    session: Session = Depends(get_session),
) -> BillingOverview:
    return billing.billing_overview(session)
