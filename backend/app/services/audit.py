from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func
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
    "totp",
    "totp_code",
    "mfa_secret",
    "mfa_encryption_key",
    "encrypted_secret",
    "provisioning_uri",
    "challenge_token",
    "authorization",
}


def _contains_forbidden_key(value: Any) -> bool:
    """Recursively detect credential-bearing keys anywhere in details."""
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() in _FORBIDDEN_KEYS:
                return True
            if _contains_forbidden_key(item):
                return True
        return False
    if isinstance(value, (list, tuple)):
        return any(_contains_forbidden_key(item) for item in value)
    return False


def record_event(
    session: Session,
    event_type: str,
    *,
    actor_user_id: uuid.UUID | None = None,
    subject_user_id: uuid.UUID | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    safe_details = details or {}
    if _contains_forbidden_key(safe_details):
        raise ValueError("Audit details cannot contain credentials or tokens.")
    session.add(
        AuthAuditLog(
            actor_user_id=actor_user_id,
            subject_user_id=subject_user_id,
            event_type=event_type,
            created_at=func.clock_timestamp(),
            details=safe_details,
        )
    )
