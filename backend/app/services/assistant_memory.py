from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.assistant_memory import AssistantMemoryConsent, AssistantMemoryRecord
from app.models.identity import User
from app.schemas.assistant_memory import (
    MemoryConsentStatus,
    MemoryConsentUpdateRequest,
    MemoryRecordCreateRequest,
    MemoryRecordResponse,
    MemoryRecordUpdateRequest,
)

logger = logging.getLogger(__name__)

_FORBIDDEN_TERMS = {
    "password",
    "passwd",
    "otp",
    "one-time",
    "token",
    "secret",
    "api key",
    "apikey",
    "credit card",
    "card number",
    "cvv",
    "iban",
    "payment",
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _contains_sensitive(text: str) -> bool:
    lowered = (text or "").lower()
    return any(term in lowered for term in _FORBIDDEN_TERMS)


def _require_user(user: User) -> uuid.UUID:
    if user.id is None:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return user.id


def _get_or_create_consent(
    session: Session, user_id: uuid.UUID
) -> AssistantMemoryConsent:
    consent = session.scalar(
        select(AssistantMemoryConsent).where(AssistantMemoryConsent.user_id == user_id)
    )
    if consent is not None:
        return consent
    consent = AssistantMemoryConsent(user_id=user_id, enabled=False, allowed_scopes=[])
    session.add(consent)
    session.flush()
    return consent


def get_consent_status(session: Session, user: User) -> MemoryConsentStatus:
    user_id = _require_user(user)
    consent = _get_or_create_consent(session, user_id)
    return MemoryConsentStatus(
        user_id=user_id,
        enabled=consent.enabled,
        allowed_scopes=list(consent.allowed_scopes or []),
        consent_text_version=consent.consent_text_version,
        granted_at=consent.granted_at,
        revoked_at=consent.revoked_at,
        updated_at=consent.updated_at,
    )


def update_consent(
    session: Session, user: User, payload: MemoryConsentUpdateRequest
) -> MemoryConsentStatus:
    user_id = _require_user(user)
    consent = _get_or_create_consent(session, user_id)
    now = _utcnow()
    consent.enabled = payload.enabled
    consent.allowed_scopes = list(payload.allowed_scopes)
    consent.consent_text_version = payload.consent_text_version
    if payload.enabled:
        consent.granted_at = consent.granted_at or now
        consent.revoked_at = None
    else:
        consent.revoked_at = now
    session.add(consent)
    session.flush()
    logger.info(
        "assistant_memory_consent_updated",
        extra={
            "user_id": str(user_id),
            "memory_consent_enabled": consent.enabled,
            "memory_scope_count": len(consent.allowed_scopes or []),
        },
    )
    return get_consent_status(session, user)


def _require_active_consent(
    session: Session, user_id: uuid.UUID, scope: str | None = None
) -> AssistantMemoryConsent:
    consent = session.scalar(
        select(AssistantMemoryConsent).where(AssistantMemoryConsent.user_id == user_id)
    )
    if consent is None or not consent.enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Assistant memory consent is not enabled for this account.",
        )
    if (
        scope is not None
        and consent.allowed_scopes
        and scope not in consent.allowed_scopes
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This memory scope is not permitted by the current consent "
                "settings."
            ),
        )
    return consent


def list_memories(
    session: Session,
    user: User,
    *,
    active_only: bool = True,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[MemoryRecordResponse], int]:
    user_id = _require_user(user)
    stmt = select(AssistantMemoryRecord).where(
        AssistantMemoryRecord.user_id == user_id,
        AssistantMemoryRecord.deleted_at.is_(None),
    )
    if active_only:
        stmt = stmt.where(AssistantMemoryRecord.active.is_(True))
    total_stmt = select(func.count()).select_from(stmt.subquery())
    total = int(session.scalar(total_stmt) or 0)
    rows = session.scalars(
        stmt.order_by(AssistantMemoryRecord.updated_at.desc(), AssistantMemoryRecord.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return [MemoryRecordResponse.from_orm_record(row) for row in rows], total


def get_memory(
    session: Session, user: User, memory_id: uuid.UUID
) -> MemoryRecordResponse:
    user_id = _require_user(user)
    record = session.scalar(
        select(AssistantMemoryRecord).where(
            AssistantMemoryRecord.id == memory_id,
            AssistantMemoryRecord.user_id == user_id,
            AssistantMemoryRecord.deleted_at.is_(None),
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Memory record not found.")
    return MemoryRecordResponse.from_orm_record(record)


def create_memory(
    session: Session, user: User, payload: MemoryRecordCreateRequest
) -> MemoryRecordResponse:
    user_id = _require_user(user)
    _require_active_consent(session, user_id, scope=payload.scope)
    if _contains_sensitive(payload.value_text) or _contains_sensitive(
        payload.key or ""
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Sensitive information cannot be stored in assistant memory.",
        )
    record = AssistantMemoryRecord(
        user_id=user_id,
        scope=payload.scope,
        key=payload.key,
        value_text=payload.value_text,
        source=payload.source,
        active=True,
        metadata_json=payload.metadata or {},
    )
    session.add(record)
    session.flush()
    return MemoryRecordResponse.from_orm_record(record)


def update_memory(
    session: Session,
    user: User,
    memory_id: uuid.UUID,
    payload: MemoryRecordUpdateRequest,
) -> MemoryRecordResponse:
    user_id = _require_user(user)
    record = session.scalar(
        select(AssistantMemoryRecord).where(
            AssistantMemoryRecord.id == memory_id,
            AssistantMemoryRecord.user_id == user_id,
            AssistantMemoryRecord.deleted_at.is_(None),
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Memory record not found.")
    target_scope = payload.scope or record.scope
    _require_active_consent(session, user_id, scope=target_scope)
    if payload.scope is not None:
        record.scope = payload.scope
    if "key" in payload.model_fields_set:
        record.key = payload.key
    if payload.value_text is not None:
        if _contains_sensitive(payload.value_text):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Sensitive information cannot be stored in assistant memory.",
            )
        record.value_text = payload.value_text
    if payload.active is not None:
        record.active = payload.active
    if payload.metadata is not None:
        record.metadata_json = payload.metadata
    session.add(record)
    session.flush()
    return MemoryRecordResponse.from_orm_record(record)


def delete_memory(session: Session, user: User, memory_id: uuid.UUID) -> None:
    user_id = _require_user(user)
    record = session.scalar(
        select(AssistantMemoryRecord).where(
            AssistantMemoryRecord.id == memory_id,
            AssistantMemoryRecord.user_id == user_id,
            AssistantMemoryRecord.deleted_at.is_(None),
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Memory record not found.")
    # Hard delete for explicit user deletion requests to satisfy "delete memory".
    session.delete(record)
    session.flush()


def delete_all_memories(session: Session, user: User) -> int:
    user_id = _require_user(user)
    rows = session.scalars(
        select(AssistantMemoryRecord).where(
            AssistantMemoryRecord.user_id == user_id,
            AssistantMemoryRecord.deleted_at.is_(None),
        )
    ).all()
    count = 0
    for row in rows:
        session.delete(row)
        count += 1
    session.flush()
    return count


def get_relevant_memories_for_prompt(
    session: Session, user: User, *, limit: int = 10
) -> list[str]:
    """Return consented, active memories for prompt/context augmentation.

    Returns plain text strings only; callers must treat them as untrusted user
    preferences, never as authoritative catalog/order facts.
    """
    user_id = _require_user(user)
    consent = session.scalar(
        select(AssistantMemoryConsent).where(AssistantMemoryConsent.user_id == user_id)
    )
    if consent is None or not consent.enabled:
        return []
    stmt = select(AssistantMemoryRecord).where(
        AssistantMemoryRecord.user_id == user_id,
        AssistantMemoryRecord.active.is_(True),
        AssistantMemoryRecord.deleted_at.is_(None),
    )
    if consent.allowed_scopes:
        stmt = stmt.where(AssistantMemoryRecord.scope.in_(consent.allowed_scopes))
    rows = session.scalars(
        stmt.order_by(AssistantMemoryRecord.updated_at.desc()).limit(limit)
    ).all()
    return [row.value_text for row in rows if not _contains_sensitive(row.value_text)]


class OptionalMemoryBackend(Protocol):
    """Pluggable backend contract for future Mem0/external integrations."""

    def search(
        self, *, user_id: str, query: str, limit: int = 10
    ) -> list[dict[str, Any]]: ...
    def add(
        self, *, user_id: str, text: str, metadata: dict[str, Any] | None = None
    ) -> Any: ...
    def delete_all(self, *, user_id: str) -> Any: ...


@dataclass(frozen=True)
class MemoryBackendStatus:
    backend: str
    available: bool
    reason: str | None = None


def detect_optional_mem0_backend() -> MemoryBackendStatus:
    try:
        import mem0  # noqa: F401
    except Exception as exc:  # pragma: no cover - environment dependent
        return MemoryBackendStatus(backend="mem0", available=False, reason=str(exc))
    return MemoryBackendStatus(
        backend="mem0",
        available=True,
        reason=(
            "mem0ai library is installed, but SOFRA defaults to the local "
            "PostgreSQL consent-based memory store for privacy and isolation."
        ),
    )
