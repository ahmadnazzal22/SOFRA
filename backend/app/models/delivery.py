from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

_DELIVERY_STATES = (
    "'assigned', 'picked_up', 'delivered', 'cancelled', 'delivery_failed'"
)


class OrderDelivery(Base):
    """Courier assignment for an order.

    One row per order. The state column tracks the courier stage only; the
    authoritative order status stays on ``orders.status`` and both are updated
    together inside the same transaction.
    """

    __tablename__ = "order_deliveries"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_order_deliveries_order"),
        CheckConstraint(
            f"state IN ({_DELIVERY_STATES})",
            name="ck_order_deliveries_state",
        ),
        CheckConstraint(
            "last_latitude IS NULL OR (last_latitude BETWEEN -90 AND 90)",
            name="ck_order_deliveries_latitude",
        ),
        CheckConstraint(
            "last_longitude IS NULL OR (last_longitude BETWEEN -180 AND 180)",
            name="ck_order_deliveries_longitude",
        ),
        CheckConstraint(
            "cumulative_distance_m >= 0",
            name="ck_order_deliveries_distance_nonnegative",
        ),
        Index("ix_order_deliveries_courier_assigned", "courier_id", "assigned_at"),
        Index("ix_order_deliveries_state_assigned", "state", "assigned_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    assigned_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    state: Mapped[str] = mapped_column(
        String(16), default="assigned", server_default="assigned", nullable=False
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # The assigned courier's explicit acknowledgement of the task. Cleared when
    # the task is reassigned, so a stale acceptance can never be inherited.
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    picked_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    last_longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    last_location_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cumulative_distance_m: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    ping_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )


class OrderLocationPing(Base):
    """Append-only GPS breadcrumb reported by the assigned courier."""

    __tablename__ = "order_location_pings"
    __table_args__ = (
        CheckConstraint(
            "latitude BETWEEN -90 AND 90", name="ck_order_location_pings_latitude"
        ),
        CheckConstraint(
            "longitude BETWEEN -180 AND 180", name="ck_order_location_pings_longitude"
        ),
        CheckConstraint(
            "accuracy_m IS NULL OR accuracy_m >= 0",
            name="ck_order_location_pings_accuracy",
        ),
        CheckConstraint(
            "segment_distance_m >= 0 AND cumulative_distance_m >= 0",
            name="ck_order_location_pings_distances",
        ),
        Index(
            "ix_order_location_pings_order_recorded", "order_id", "recorded_at"
        ),
        # Serves the per-courier rate-limit counter (courier + rolling window).
        Index(
            "ix_order_location_pings_courier_received",
            "courier_id",
            "received_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    latitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    accuracy_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    segment_distance_m: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    cumulative_distance_m: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
