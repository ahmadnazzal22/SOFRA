from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.authentication import AuthAuditLog

_FORBIDDEN_KEYS = {
    "password",
    "password_hash",
    "otp",
    "code",
    "code_hmac",
    "token",
    "token_hash",
    "access_token",
    "refresh_token",
    "secret",
    "authorization",
}


def record_event(
    session: Session,
    event_type: str,
    *,
    actor_user_id: uuid.UUID | None = None,
    subject_user_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    safe_details = details or {}
    if any(key.lower() in _FORBIDDEN_KEYS for key in safe_details):
        raise ValueError("Audit details cannot contain credentials or tokens.")
    session.add(
        AuthAuditLog(
            actor_user_id=actor_user_id,
            subject_user_id=subject_user_id,
            event_type=event_type,
            details=safe_details,
        )
    )
