from __future__ import annotations

from urllib.parse import unquote
from uuid import UUID

from fastapi import Depends, HTTPException, Path, Request, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.models import UserORM
from app.scopes import ADMIN, Scopes, authorize_route, caller_scopes
from app.services import admin_notices
from app.services import delegation
from app.services.errors import NotFoundException
from app.services.mollie import MolliePaymentProvider, PaymentProvider


def _live_user(session: Session, *where) -> UserORM | None:
    return session.exec(
        select(UserORM).where(*where, UserORM.deleted_at.is_(None))  # type: ignore[union-attr]
    ).one_or_none()


def _address_taken() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="This email address is held by another Freepod account. Contact support to resolve it.",
    )


def _take_name(user: UserORM, name: str | None) -> bool:
    """Record the presented display name; a request presenting none leaves the
    stored one alone."""
    if name is None or user.display_name == name:
        return False
    user.display_name = name
    return True


def _resolve_user(
    session: Session, email: str, subject: str | None, ip: str | None, *, name: str | None = None
) -> UserORM:
    """The ladder of caller-identity-resolution: the record bound to the
    subject, then an unbound record holding the email (adopted), then a new
    record. A bound record is never reached by email, and no write may leave
    two live records holding one address (design D3, D7)."""
    if subject:
        user = _live_user(session, UserORM.keycloak_subject == subject)
        if user is not None:
            changed = False
            if user.email.lower() != email:
                if _live_user(session, func.lower(UserORM.email) == email) is not None:
                    raise _address_taken()
                user.email = email
                changed = True
            if _take_name(user, name) or changed:
                session.commit()
            return user

    user = _live_user(session, func.lower(UserORM.email) == email)
    if user is not None:
        if subject is None:
            if _take_name(user, name):
                session.commit()
            return user
        if user.keycloak_subject is not None:
            raise _address_taken()
        user.keycloak_subject = subject
        _take_name(user, name)
        session.commit()
        return user

    user = UserORM(email=email, keycloak_subject=subject, display_name=name)
    session.add(user)
    session.flush()
    admin_notices.account_created(session, user, ip=ip)
    session.commit()
    session.refresh(user)
    return user


CREDENTIAL_KINDS = frozenset({"session", "bearer"})
MAX_NAME_LENGTH = 200


def _caller_headers(request: Request) -> tuple[str, str | None, str] | None:
    """The caller's email, subject and credential kind as the edge sent them.
    An identity counts only with a credential kind the edge names."""
    h = request.headers
    email = (h.get("x-freepod-email") or "").strip()
    credential = h.get("x-freepod-credential", "")
    if not email or credential not in CREDENTIAL_KINDS:
        return None
    subject = h.get("x-freepod-user")
    return email.lower(), (subject or "").strip() or None, credential


def get_current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> UserORM:
    """The caller's user record, resolved by the Keycloak subject the edge
    sends. A request without one (local development, tests) resolves by email
    alone and binds nothing. How the caller authenticated is left in
    ``request.state.credential``, what it may do in ``request.state.scopes``,
    already checked against the matched route's declaration, and the delegate
    it acts through, if any, in ``request.state.delegate``."""
    caller = _caller_headers(request)
    if caller is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not authenticated")

    email, subject, credential = caller
    scopes = Scopes.parse(request.headers.get("x-freepod-scope"))
    request.state.credential = credential
    request.state.scopes = scopes
    authorize_route(request, scopes)
    request.state.delegate = None
    ip = request.client.host if request.client else None
    name = get_caller_name(request)
    try:
        user = _resolve_user(session, email, subject, ip, name=name)
    except IntegrityError:
        # A concurrent first request created or bound the same record.
        session.rollback()
        user = _resolve_user(session, email, subject, ip, name=name)
    request.state.delegate = _delegate(request, session, user)
    return user


def _delegate(request: Request, session: Session, user: UserORM) -> UUID | None:
    """The deployment the caller acts through, from ``X-Freepod-Delegate``, or
    None for a person. A delegate that is not a live deployment of the account
    is refused outright (`deployment-selection` D2)."""
    value = request.headers.get("x-freepod-delegate")
    if value is None:
        return None
    delegate_id = delegation.live_delegate(session, user_id=user.id, value=value)
    if delegate_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This credential's delegate is not a live deployment of the account",
        )
    return delegate_id


def caller_delegate(request: Request) -> UUID | None:
    """The delegate ``get_current_user`` resolved for this request, if any."""
    return getattr(request.state, "delegate", None)


def require_in_selection(
    request: Request,
    deployment_id: UUID = Path(..., description="UUID of the deployment."),
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> None:
    """For a caller acting through a delegate, a deployment outside its
    selection does not exist. Required on every route that names one."""
    delegate_id = caller_delegate(request)
    if delegate_id is not None and not delegation.in_selection(
        session, delegate_id=delegate_id, deployment_id=deployment_id
    ):
        raise NotFoundException("Deployment not found")


def get_optional_user(
    request: Request,
    session: Session = Depends(get_session),
) -> UserORM | None:
    """The caller when the request carries an identity, else None.

    ``get_current_user`` 404s an anonymous request; endpoints that are public
    but shaped by who is asking need it to be None instead.
    """
    if _caller_headers(request) is None:
        return None
    return get_current_user(request, session)


def get_caller_name(request: Request) -> str | None:
    """The caller's display name from ``X-Freepod-Name``, which the edge
    percent-encodes as UTF-8 (``+`` stays literal, so not ``unquote_plus``).

    None when the account has no name: the edge then falls back to the
    username, which in this realm is the email address."""
    raw = request.headers.get("x-freepod-name")
    caller = _caller_headers(request)
    if raw is None or caller is None:
        return None
    name = unquote(raw, errors="replace").strip()[:MAX_NAME_LENGTH]
    if not name or name.lower() == caller[0]:
        return None
    return name


def acts_as_admin(request: Request, user: UserORM | None) -> bool:
    """Whether this request may exercise its account's administrator rights:
    the account must be an administrator and the caller hold ``admin``."""
    return bool(user is not None and user.is_admin and caller_scopes(request).holds(ADMIN))


def require_admin(
    request: Request,
    current_user: UserORM = Depends(get_current_user),
) -> UserORM:
    if not acts_as_admin(request, current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return current_user


def require_self(
    request: Request,
    user_id: int = Path(..., description="ID of the user whose resources are being accessed."),
    current_user: UserORM = Depends(get_current_user),
) -> UserORM:
    if current_user.id != user_id and not acts_as_admin(request, current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return current_user


def get_payment_provider() -> PaymentProvider | None:
    """Return a MolliePaymentProvider when configured, None otherwise.

    When None, all plans are treated as free regardless of price_cents.
    """
    settings = get_settings()
    if settings.mollie_api_key:
        return MolliePaymentProvider(api_key=settings.mollie_api_key)
    return None
