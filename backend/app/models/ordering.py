"""Order payment attempts, couriers, deliveries and delivery tracking.

These tables are additive to the phase-one order snapshot model. Order status,
payment status and delivery status are deliberately separate state machines:
an order may be ready while its delivery is still awaiting a courier, and a
paid order may still be rejected by the restaurant (which triggers a refund
workflow outside this phase).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

PAYMENT_STATUSES = (
    "created",
    "pending",
    "paid",
    "failed",
    "expired",
    "cancelled",
    "unknown",
)
DELIVERY_STATUSES = (
    "awaiting_courier",
    "assigned",
    "heading_to_restaurant",
    "picked_up",
    "heading_to_customer",
    "delivered",
    "failed",
    "cancelled",
)
ACTIVE_DELIVERY_STATUSES = (
    "assigned",
    "heading_to_restaurant",
    "picked_up",
    "heading_to_customer",
)
TERMINAL_DELIVERY_STATUSES = ("delivered", "failed", "cancelled")


class OrderPayment(Base):
    """A single provider payment attempt for exactly one order."""

    __tablename__ = "order_payments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('created', 'pending', 'paid', 'failed', 'expired', "
            "'cancelled', 'unknown')",
            name="ck_order_payments_status",
        ),
        CheckConstraint("amount > 0", name="ck_order_payments_amount_positive"),
        CheckConstraint("currency = 'JOD'", name="ck_order_payments_currency"),
        UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_order_payments_order_idempotency_key",
        ),
        Index("ix_order_payments_order_created", "order_id", "created_at"),
        Index("ix_order_payments_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    provider: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="paytabs"
    )
    provider_reference: Mapped[str | None] = mapped_column(String(64), unique=True)
    cart_reference: Mapped[str] = mapped_column(String(128), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), nullable=False, server_default="JOD"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="created"
    )
    checkout_url: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    order: Mapped[Any] = relationship("Order", back_populates="payments")


class Courier(Base):
    """A courier profile scoped to one Store.

    The global ``courier`` role grants the ability to be a courier at all; this
    row grants the ability to deliver for a specific Store. A user can therefore
    work for more than one restaurant without sharing delivery data between
    them.
    """

    __tablename__ = "couriers"
    __table_args__ = (
        UniqueConstraint("store_id", "user_id", name="uq_couriers_store_user"),
        Index("ix_couriers_store_active", "store_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(
        nullable=False, server_default="true", default=True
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


class Delivery(Base):
    """The delivery lifecycle for one order (at most one delivery per order)."""

    __tablename__ = "deliveries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('awaiting_courier', 'assigned', "
            "'heading_to_restaurant', 'picked_up', 'heading_to_customer', "
            "'delivered', 'failed', 'cancelled')",
            name="ck_deliveries_status",
        ),
        CheckConstraint("version >= 1", name="ck_deliveries_version_positive"),
        CheckConstraint(
            "(current_latitude IS NULL AND current_longitude IS NULL) OR "
            "(current_latitude BETWEEN -90 AND 90 AND current_longitude "
            "BETWEEN -180 AND 180)",
            name="ck_deliveries_current_coordinates",
        ),
        Index("ix_deliveries_status_created", "status", "created_at"),
        Index("ix_deliveries_courier_created", "courier_id", "created_at"),
        # A courier can own at most one live delivery at a time. Terminal
        # deliveries release the slot automatically.
        Index(
            "uq_deliveries_active_courier",
            "courier_id",
            unique=True,
            postgresql_where=text(
                "courier_id IS NOT NULL AND status IN "
                "('assigned', 'heading_to_restaurant', 'picked_up', "
                "'heading_to_customer')"
            ),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    courier_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("couriers.id", ondelete="RESTRICT")
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="awaiting_courier"
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1", default=1
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    current_latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    current_longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    current_accuracy_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    location_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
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

    courier: Mapped[Courier | None] = relationship()
    order: Mapped[Any] = relationship("Order", back_populates="delivery")
    events: Mapped[list[DeliveryEvent]] = relationship(
        primaryjoin="Delivery.id == DeliveryEvent.delivery_id"
    )


class DeliveryEvent(Base):
    __tablename__ = "delivery_events"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('customer', 'store', 'courier', 'admin', 'system')",
            name="ck_delivery_events_actor_type",
        ),
        Index("ix_delivery_events_delivery_created", "delivery_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    delivery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("deliveries.id", ondelete="RESTRICT"), nullable=False
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(32))
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    event_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CourierLocation(Base):
    """Append-only courier location pings for the active delivery.

    Retention is deliberately not implemented in this phase: pruning this table
    is an operational policy decision. Only the customer, the assigned courier
    and the owning Store can read the latest point; full history is not exposed
    through the customer API.
    """

    __tablename__ = "courier_locations"
    __table_args__ = (
        CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="ck_courier_locations_coordinates",
        ),
        CheckConstraint(
            "accuracy_m IS NULL OR accuracy_m >= 0",
            name="ck_courier_locations_accuracy",
        ),
        Index(
            "ix_courier_locations_delivery_recorded",
            "delivery_id",
            "recorded_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    delivery_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("deliveries.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("couriers.id", ondelete="RESTRICT"), nullable=False
    )
    latitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    accuracy_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
