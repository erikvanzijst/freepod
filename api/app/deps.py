from __future__ import annotations

from urllib.parse import unquote

from fastapi import Depends, HTTPException, Path, Request, status
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.models import UserORM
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


def _resolve_user(session: Session, email: str, subject: str | None, ip: str | None) -> UserORM:
    """The ladder of caller-identity-resolution: the record bound to the
    subject, then an unbound record holding the email (adopted), then a new
    record. A bound record is never reached by email, and no write may leave
    two live records holding one address (design D3, D7)."""
    if subject:
        user = _live_user(session, UserORM.keycloak_subject == subject)
        if user is not None:
            if user.email.lower() != email:
                if _live_user(session, func.lower(UserORM.email) == email) is not None:
                    raise _address_taken()
                user.email = email
                session.commit()
            return user

    user = _live_user(session, func.lower(UserORM.email) == email)
    if user is not None:
        if subject is None:
            return user
        if user.keycloak_subject is not None:
            raise _address_taken()
        user.keycloak_subject = subject
        session.commit()
        return user

    user = UserORM(email=email, keycloak_subject=subject)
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

    The ``X-Freepod-*`` set counts only with a credential kind the edge
    names. The ``X-Auth-Request-*`` set is read only when no
    ``X-Freepod-Email`` is present, as a session, and the two sets are never
    mixed (platform-auth-on-app-auth D10).
    """
    h = request.headers
    email = (h.get("x-freepod-email") or "").strip()
    if email:
        credential = h.get("x-freepod-credential", "")
        if credential not in CREDENTIAL_KINDS:
            return None
        subject = h.get("x-freepod-user")
    else:
        email = (h.get("x-auth-request-email") or "").strip()
        if not email:
            return None
        credential = "session"
        subject = h.get("x-auth-request-user")
    return email.lower(), (subject or "").strip() or None, credential


def get_current_user(
    request: Request,
    session: Session = Depends(get_session),
) -> UserORM:
    """The caller's user record, resolved by the Keycloak subject the edge
    sends. A request without one (local development, tests) resolves by email
    alone and binds nothing. How the caller authenticated is left in
    ``request.state.credential``."""
    caller = _caller_headers(request)
    if caller is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not authenticated")

    email, subject, credential = caller
    request.state.credential = credential
    ip = request.client.host if request.client else None
    try:
        return _resolve_user(session, email, subject, ip)
    except IntegrityError:
        # A concurrent first request created or bound the same record.
        session.rollback()
        return _resolve_user(session, email, subject, ip)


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
    percent-encodes as UTF-8 (``+`` stays literal, so not ``unquote_plus``)."""
    raw = request.headers.get("x-freepod-name")
    if raw is None or not (request.headers.get("x-freepod-email") or "").strip() or _caller_headers(request) is None:
        return None
    return unquote(raw, errors="replace")[:MAX_NAME_LENGTH]


def require_admin(
    current_user: UserORM = Depends(get_current_user),
) -> UserORM:
    if not current_user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return current_user


def require_self(
    user_id: int = Path(..., description="ID of the user whose resources are being accessed."),
    current_user: UserORM = Depends(get_current_user),
) -> UserORM:
    if current_user.id != user_id and not current_user.is_admin:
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
