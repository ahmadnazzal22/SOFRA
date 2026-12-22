from __future__ import annotations

import os
import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.core.client_ip import resolve_client_ip
from app.core.config import get_delivery_tracking_mode
from app.db.session import get_db
from app.models.authentication import AdminMfaCredential, RefreshSession
from app.models.identity import User
from app.services.authorization import (
    AuthorizationDenied,
    require_admin,
    require_staff_or_admin,
)
from app.services.identity_verification import has_verified_identity
from app.services.tokens import InvalidToken, decode_access_token

_bearer = HTTPBearer(auto_error=False)


def is_test_environment() -> bool:
    """Single source of truth for the test-only endpoint gate."""
    return os.getenv("SOFRA_ENVIRONMENT") == "test"


def require_test_environment() -> None:
    if not is_test_environment():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="This endpoint is available only in the test environment.",
        )


def require_delivery_tracking() -> None:
    """Gate the delivery tracking surface on an explicit operating mode.

    ``disabled`` (the default outside the test environment) keeps the whole
    surface offline. ``test`` and ``live`` are both reachable, but the service
    layer enforces the database/test-data rules for each.
    """
    if get_delivery_tracking_mode() == "disabled":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Delivery tracking is disabled.",
        )


def get_auth_settings() -> AuthSettings:
    try:
        return AuthSettings.from_environment()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured.",
        ) from exc


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> User:
    # Backward-compatible handling for tests that call get_current_user directly
    # with the old (credentials, session, settings) positional convention.
    # Production code always receives a real Request from FastAPI and never hits
    # this branch.
    if isinstance(request, HTTPAuthorizationCredentials):
        # Old-style call with credentials: (credentials, session, settings).
        credentials, session, settings, request = (
            request,
            credentials,
            session,
            None,
        )
    elif request is None and not isinstance(credentials, HTTPAuthorizationCredentials):
        # Old-style call without credentials: (None, session, settings).
        session, settings, request, credentials = (
            credentials,
            session,
            None,
            None,
        )
    # When called directly by tests, request may be None but credentials are valid.
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = decode_access_token(credentials.credentials, settings)
        user_id = uuid.UUID(claims["sub"])
        session_id = uuid.UUID(claims["sid"])
    except (InvalidToken, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    user = session.scalar(
        select(User)
        .join(RefreshSession, RefreshSession.user_id == User.id)
        .where(
            User.id == user_id,
            User.status == "active",
            RefreshSession.id == session_id,
            RefreshSession.revoked_at.is_(None),
        )
    )
    if user is None or not has_verified_identity(user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if user.global_role is not None and user.global_role.key == "admin":
        mfa_verified = session.scalar(
            select(RefreshSession.mfa_verified).where(
                RefreshSession.id == session_id,
                RefreshSession.revoked_at.is_(None),
            )
        )
        if not mfa_verified:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Administrative MFA is required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        # Administrative MFA requires an enrolled credential. Even if the session
        # has mfa_verified=True, the admin must have an AdminMfaCredential record
        # to prove MFA was properly enrolled and verified through the official flow.
        # This prevents any bypass where a session could be marked MFA-verified
        # without a real MFA credential existing.
        mfa_credential_exists = session.scalar(
            select(AdminMfaCredential.user_id).where(
                AdminMfaCredential.user_id == user_id
            )
        )
        if mfa_credential_exists is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Administrative MFA is not enrolled. Please enroll MFA first.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    if user.password_change_required:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password change is required before using this account.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_session_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: AuthSettings = Depends(get_auth_settings),
) -> uuid.UUID:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    try:
        claims = decode_access_token(credentials.credentials, settings)
        return uuid.UUID(claims["sid"])
    except (InvalidToken, ValueError, KeyError) as exc:
        raise HTTPException(status_code=401, detail="Invalid access token.") from exc


def get_client_ip(
    request: Request,
    settings: AuthSettings = Depends(get_auth_settings),
) -> str:
    """Effective client IP for login throttling and audit (M2).

    Exceptionally large/multi-hop ``X-Forwarded-For`` values collapse to the
    immediate peer unless the peer itself is a configured trusted proxy.
    """
    peer_ip = request.client.host if request.client is not None else None
    return resolve_client_ip(
        peer_ip,
        request.headers.get("x-forwarded-for"),
        settings.trusted_proxy_ips,
    )


def get_optional_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> tuple[User, uuid.UUID] | None:
    """Same verification as ``get_current_user`` but returns ``None`` on failure.

    Used by ``/auth/logout`` so a caller holding only a refresh token (because
    the 120s access token already expired) can still revoke its own session.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        return None
    try:
        claims = decode_access_token(credentials.credentials, settings)
        user_id = uuid.UUID(claims["sub"])
        session_id = uuid.UUID(claims["sid"])
    except (InvalidToken, ValueError, KeyError):
        return None
    user = session.scalar(
        select(User)
        .join(RefreshSession, RefreshSession.user_id == User.id)
        .where(
            User.id == user_id,
            User.status == "active",
            RefreshSession.id == session_id,
            RefreshSession.revoked_at.is_(None),
        )
    )
    if user is None or not has_verified_identity(user):
        return None
    return user, session_id


def get_admin_user(user: User = Depends(get_current_user)) -> User:
    try:
        require_admin(user)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions."
        ) from exc
    return user


def get_current_user_for_password_change(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> User:
    """Same as get_current_user but does NOT block on password_change_required.

    Used by /auth/change-password so a user with password_change_required=True
    can still authenticate and change their password.
    """
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = decode_access_token(credentials.credentials, settings)
        user_id = uuid.UUID(claims["sub"])
        session_id = uuid.UUID(claims["sid"])
    except (InvalidToken, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    user = session.scalar(
        select(User)
        .join(RefreshSession, RefreshSession.user_id == User.id)
        .where(
            User.id == user_id,
            User.status == "active",
            RefreshSession.id == session_id,
            RefreshSession.revoked_at.is_(None),
        )
    )
    if user is None or not has_verified_identity(user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is unavailable.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if user.global_role is not None and user.global_role.key == "admin":
        mfa_verified = session.scalar(
            select(RefreshSession.mfa_verified).where(
                RefreshSession.id == session_id,
                RefreshSession.revoked_at.is_(None),
            )
        )
        if not mfa_verified:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Administrative MFA is required.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        mfa_credential_exists = session.scalar(
            select(AdminMfaCredential.user_id).where(
                AdminMfaCredential.user_id == user_id
            )
        )
        if mfa_credential_exists is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Administrative MFA is not enrolled. Please enroll MFA first.",
                headers={"WWW-Authenticate": "Bearer"},
            )
    return user


def get_staff_or_admin_user(user: User = Depends(get_current_user)) -> User:
    """Console user: staff or admin. Courier/customer are rejected."""
    try:
        require_staff_or_admin(user)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions."
        ) from exc
    return user
