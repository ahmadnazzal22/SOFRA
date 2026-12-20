from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement, WKTElement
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
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'accepted', 'preparing', 'ready', "
            "'out_for_delivery', 'delivered', 'delivery_failed', 'rejected', "
            "'cancelled')",
            name="ck_orders_status",
        ),
        CheckConstraint(
            "payment_status IN ('unpaid', 'pending', 'paid', 'failed', 'refunded')",
            name="ck_orders_payment_status",
        ),
        CheckConstraint(
            "cancel_request_by IS NULL OR cancel_request_by IN ('customer', 'store')",
            name="ck_orders_cancel_request_by",
        ),
        CheckConstraint(
            "cancel_request_status IS NULL OR cancel_request_status "
            "IN ('pending', 'approved', 'rejected')",
            name="ck_orders_cancel_request_status",
        ),
        CheckConstraint("subtotal >= 0", name="ck_orders_subtotal_nonnegative"),
        CheckConstraint(
            "delivery_fee >= 0", name="ck_orders_delivery_fee_nonnegative"
        ),
        CheckConstraint("total >= 0", name="ck_orders_total_nonnegative"),
        CheckConstraint(
            "discount_total = promotion_discount + loyalty_discount",
            name="ck_orders_discount_total_consistent",
        ),
        CheckConstraint(
            "promotion_discount >= 0 AND loyalty_discount >= 0 "
            "AND delivery_discount >= 0 AND discount_total >= 0",
            name="ck_orders_discounts_nonnegative",
        ),
        CheckConstraint(
            "discount_total <= subtotal", name="ck_orders_discount_within_subtotal"
        ),
        CheckConstraint(
            "total = subtotal - discount_total + delivery_fee",
            name="ck_orders_total_consistent",
        ),
        CheckConstraint(
            "loyalty_points_redeemed >= 0",
            name="ck_orders_loyalty_points_nonnegative",
        ),
        CheckConstraint(
            "delivery_distance_m IS NULL OR delivery_distance_m >= 0",
            name="ck_orders_delivery_distance_nonnegative",
        ),
        UniqueConstraint(
            "customer_id",
            "idempotency_key",
            name="uq_orders_customer_idempotency_key",
        ),
        CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="ck_orders_delivery_coordinates",
        ),
        CheckConstraint("is_test_order IS TRUE", name="ck_orders_test_only"),
        Index("ix_orders_customer_created", "customer_id", "created_at"),
        Index("ix_orders_store_created", "store_id", "created_at"),
        Index("ix_orders_status_created", "status", "created_at"),
        Index(
            "ix_orders_delivery_location_gist",
            "delivery_location",
            postgresql_using="gist",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), default="pending", server_default="pending", nullable=False
    )
    payment_status: Mapped[str] = mapped_column(
        String(16), default="unpaid", server_default="unpaid", nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    promotion_discount: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    delivery_discount: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    loyalty_discount: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    discount_total: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    loyalty_points_redeemed: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    coupon_code: Mapped[str | None] = mapped_column(String(40))
    delivery_distance_m: Mapped[int | None] = mapped_column(Integer)
    delivery_pricing_policy_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("delivery_pricing_policies.id", ondelete="RESTRICT")
    )
    delivery_fee_breakdown: Mapped[dict | None] = mapped_column(JSONB)
    promotion_snapshot: Mapped[dict | None] = mapped_column(JSONB)
    delivery_address: Mapped[str] = mapped_column(String(512), nullable=False)
    latitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    longitude: Mapped[Decimal] = mapped_column(Numeric(10, 7), nullable=False)
    delivery_location: Mapped[WKBElement | WKTElement] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326, spatial_index=False),
        nullable=False,
    )
    delivery_fee_source: Mapped[str] = mapped_column(String(64), nullable=False)
    is_test_order: Mapped[bool] = mapped_column(
        default=True, server_default="true", nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    cancel_request_by: Mapped[str | None] = mapped_column(String(16))
    cancel_request_status: Mapped[str | None] = mapped_column(String(16))
    cancel_request_reason: Mapped[str | None] = mapped_column(Text)
    cancel_request_created_at: Mapped[datetime | None] = mapped_column(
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

    items: Mapped[list[OrderItem]] = relationship(back_populates="order")
    events: Mapped[list[OrderEvent]] = relationship(back_populates="order")


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity_positive"),
        CheckConstraint(
            "unit_price > 0", name="ck_order_items_unit_price_positive"
        ),
        CheckConstraint("line_total > 0", name="ck_order_items_line_total_positive"),
        CheckConstraint(
            "discount_amount >= 0 AND discount_amount <= line_total",
            name="ck_order_items_discount_within_line",
        ),
        Index("ix_order_items_order_id", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    item_name: Mapped[str] = mapped_column(String(160), nullable=False)
    item_description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )

    order: Mapped[Order] = relationship(back_populates="items")


class OrderEvent(Base):
    __tablename__ = "order_events"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('customer', 'store', 'admin', 'courier')",
            name="ck_order_events_actor_type",
        ),
        CheckConstraint(
            "event_type IN ('status_transition', 'cancellation_requested', "
            "'cancellation_decision', 'courier_assigned', 'courier_accepted', "
            "'courier_picked_up', 'courier_location', 'delivery_completed', "
            "'delivery_failed', 'delivery_failure_reviewed', "
            "'delivery_location_exception', 'delivery_gps_exception_requested', "
            "'delivery_gps_exception_decided')",
            name="ck_order_events_event_type",
        ),
        Index("ix_order_events_order_created", "order_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_status: Mapped[str | None] = mapped_column(String(24))
    new_status: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    order: Mapped[Order] = relationship(back_populates="events")
