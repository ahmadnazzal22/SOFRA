from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AssistantMemoryConsent(Base):
    """Explicit, per-user consent gate for assistant memory.

    No memory may be persisted unless consent is active for the user.
    """

    __tablename__ = "assistant_memory_consents"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_assistant_memory_consents_user_id"),
        Index("ix_assistant_memory_consents_user_enabled", "user_id", "enabled"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # What kinds of memory are allowed (e.g. ["preferences", "dietary", "locale"]).
    allowed_scopes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="'[]'::jsonb"
    )
    consent_text_version: Mapped[str | None] = mapped_column(String(64))
    granted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AssistantMemoryRecord(Base):
    """User-owned, consent-scoped memory items.

    Stores only permitted preferences/context. Sensitive data (payment, secrets,
    addresses/credentials beyond explicitly allowed preference context) must not
    be stored by callers or services.
    """

    __tablename__ = "assistant_memory_records"
    __table_args__ = (
        CheckConstraint(
            "source IN ('user', 'system', 'assistant_confirmed')",
            name="ck_assistant_memory_records_source",
        ),
        CheckConstraint(
            "char_length(value_text) > 0",
            name="ck_assistant_memory_records_value_not_empty",
        ),
        Index("ix_assistant_memory_records_user_id", "user_id"),
        Index(
            "ix_assistant_memory_records_user_scope",
            "user_id",
            "scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    scope: Mapped[str] = mapped_column(
        String(32), nullable=False, default="preferences"
    )
    key: Mapped[str | None] = mapped_column(String(120))
    value_text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="user", server_default="user"
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    metadata_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="'{}'::jsonb"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
