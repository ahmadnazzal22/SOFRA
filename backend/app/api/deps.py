from __future__ import annotations

import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.db.session import get_db
from app.models.authentication import RefreshSession
from app.models.identity import User
from app.services.authorization import AuthorizationDenied, require_admin
from app.services.tokens import InvalidToken, decode_access_token

_bearer = HTTPBearer(auto_error=False)


def get_auth_settings() -> AuthSettings:
    try:
        return AuthSettings.from_environment()
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication is not configured.",
        ) from exc


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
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
            User.phone_verified_at.is_not(None),
            RefreshSession.id == session_id,
            RefreshSession.revoked_at.is_(None),
        )
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session is unavailable.",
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


def get_admin_user(user: User = Depends(get_current_user)) -> User:
    try:
        require_admin(user)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions."
        ) from exc
    return user
