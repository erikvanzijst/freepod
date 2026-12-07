from __future__ import annotations

from urllib.parse import unquote

from fastapi import Depends, HTTPException, Path, Request, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.models import UserORM
from app.scopes import ADMIN, Scopes, authorize_route, caller_scopes
from app.services import admin_notices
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
    ``request.state.credential``, and what it may do in ``request.state.scopes``,
    already checked against the matched route's declaration."""
    caller = _caller_headers(request)
    if caller is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not authenticated")

    email, subject, credential = caller
    scopes = Scopes.parse(request.headers.get("x-freepod-scope"))
    request.state.credential = credential
    request.state.scopes = scopes
    authorize_route(request, scopes)
    ip = request.client.host if request.client else None
    name = get_caller_name(request)
    try:
        return _resolve_user(session, email, subject, ip, name=name)
    except IntegrityError:
        # A concurrent first request created or bound the same record.
        session.rollback()
        return _resolve_user(session, email, subject, ip, name=name)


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
