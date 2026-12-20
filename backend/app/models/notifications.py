"""Durable notification outbox.

A row is written inside the same database transaction as the business change,
which is what makes the notification survive exactly when the change survives:
a rollback removes both, and a crash after commit leaves the row for the
worker. This is the PostgreSQL store; the old SQLite queue is no longer used by
the order flow.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

_CHANNELS = "'whatsapp', 'push'"
_STATUSES = "'pending', 'processing', 'sent', 'failed'"


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_notification_outbox_dedupe"),
        CheckConstraint(
            f"channel IN ({_CHANNELS})", name="ck_notification_outbox_channel"
        ),
        CheckConstraint(
            f"status IN ({_STATUSES})", name="ck_notification_outbox_status"
        ),
        CheckConstraint("attempts >= 0", name="ck_notification_outbox_attempts"),
        Index("ix_notification_outbox_ready", "status", "next_attempt_at"),
        Index("ix_notification_outbox_order", "order_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT")
    )
    destination: Mapped[str] = mapped_column(String(320), nullable=False)
    payload: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default="{}", nullable=False
    )
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending", nullable=False
    )
    attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(64))
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CustomerNotification(Base):
    """One row in a customer's in-app inbox.

    This is deliberately *not* the WhatsApp/push outbox: the outbox describes a
    delivery attempt to an external channel, while this table is the durable,
    owner-scoped record the mobile app reads. The producer writes both inside
    the same business transaction, but neither one is derived from the other.

    ``dedupe_key`` makes the producer idempotent: a retried business event (or
    the same event reported through a second code path) hits the unique
    ``(user_id, dedupe_key)`` constraint and inserts nothing.
    """

    __tablename__ = "customer_notifications"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "dedupe_key", name="uq_customer_notifications_dedupe"
        ),
        CheckConstraint(
            "entity_type IS NULL OR entity_type IN ('order')",
            name="ck_customer_notifications_entity_type",
        ),
        CheckConstraint(
            "(entity_type IS NULL) = (entity_id IS NULL)",
            name="ck_customer_notifications_entity_pair",
        ),
        Index("ix_customer_notifications_inbox", "user_id", "created_at"),
        Index("ix_customer_notifications_unread", "user_id", "read_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    entity_type: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


__all__ = ["CustomerNotification", "NotificationOutbox"]
