"""Test-only durable tables for the Phase 1 outbox and inbox.

These models use a separate metadata namespace and a separate ``integration``
schema. They are deliberately NOT imported by ``app.models`` and are not part
of any Alembic revision. Production tables, Alembic heads and the schema-drift
guard are therefore untouched. Future migrations are designed, not applied;
see docs/phase1_future_migrations.md.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "integration"


class IntegrationBase(DeclarativeBase):
    """Isolated metadata; never registered with Alembic or app.models."""


class IntegrationOutbox(IntegrationBase):
    __tablename__ = "integration_outbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','processing','sent','dead_letter')",
            name="ck_integration_outbox_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_integration_outbox_attempts"),
        UniqueConstraint("event_id", name="uq_integration_outbox_event_id"),
        UniqueConstraint(
            "idempotency_key", name="uq_integration_outbox_idempotency_key"
        ),
        Index(
            "ix_integration_outbox_ready", "owner", "status", "next_attempt_at"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    owner: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    target: Mapped[str] = mapped_column(String(16), nullable=False)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    kid: Mapped[str] = mapped_column(String(64), nullable=False)
    timestamp: Mapped[int] = mapped_column(Integer, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    signature: Mapped[str] = mapped_column(String(128), nullable=False)
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_result: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class IntegrationInbox(IntegrationBase):
    __tablename__ = "integration_inbox"
    __table_args__ = (
        CheckConstraint(
            "status IN ('received','processing','applied','deferred','ignored',"
            "'conflict','incompatible','failed','dead_letter')",
            name="ck_integration_inbox_status",
        ),
        CheckConstraint("attempts >= 0", name="ck_integration_inbox_attempts"),
        CheckConstraint("conflict_count >= 0", name="ck_integration_inbox_conflicts"),
        UniqueConstraint(
            "owner", "source", "event_id", name="uq_integration_inbox_event"
        ),
        Index(
            "ix_integration_inbox_ready", "owner", "status", "next_attempt_at"
        ),
        Index(
            "ix_integration_inbox_sequence",
            "owner",
            "source",
            "aggregate_id",
            "sequence",
        ),
        Index(
            "uq_integration_inbox_active_sequence",
            "owner",
            "source",
            "aggregate_id",
            "sequence",
            unique=True,
            postgresql_where=text(
                "status IN ('received','processing','applied','deferred','failed')"
            ),
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    owner: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    kid: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[str] = mapped_column(String(40), nullable=False)
    raw_body: Mapped[str] = mapped_column(Text, nullable=False)
    signature_header: Mapped[str | None] = mapped_column(String(500), nullable=True)
    body_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="received"
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    conflict_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class IntegrationInboxCursor(IntegrationBase):
    __tablename__ = "integration_inbox_cursor"
    __table_args__ = (
        CheckConstraint(
            "highest_seen_sequence >= last_sequence",
            name="ck_integration_inbox_cursor_order",
        ),
        UniqueConstraint(
            "owner", "source", "aggregate_id", name="uq_integration_inbox_cursor"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    owner: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    last_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    highest_seen_sequence: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    gap_detected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


integration_tables = (
    IntegrationOutbox.__table__,
    IntegrationInbox.__table__,
    IntegrationInboxCursor.__table__,
)
