"""Courier availability, delivery offers and COD cash settlements.

The delivery stage itself stays in ``app/models/delivery.py``. These tables add
the three concepts that were previously implicit:

* ``courier_profiles`` - an explicit online/offline state and the latched COD
  wallet block (a courier at/over the cash ceiling stops receiving offers until
  a confirmed settlement brings the balance below the release threshold);
* ``courier_offers`` - one explicit offer per store assignment, separate from
  the accepted task, so "waiting for the courier" is a real row with its own
  lifecycle instead of being inferred from ``accepted_at IS NULL``;
* ``courier_cash_settlements`` - the courier's transfer declaration and the
  authorized confirmation that releases wallet balance. A declaration alone
  never clears the block.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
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
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

_AVAILABILITY = "'online', 'offline'"
_OFFER_STATUSES = "'pending', 'accepted', 'rejected', 'cancelled', 'expired'"
_SETTLEMENT_STATUSES = "'pending', 'confirmed', 'rejected'"
_DESTINATION_STATUSES = "'active', 'retired'"


class CourierProfile(Base):
    __tablename__ = "courier_profiles"
    __table_args__ = (
        CheckConstraint(
            f"availability IN ({_AVAILABILITY})",
            name="ck_courier_profiles_availability",
        ),
        CheckConstraint(
            "wallet_blocked_at IS NOT NULL OR wallet_blocked IS FALSE",
            name="ck_courier_profiles_block_timestamp",
        ),
        Index("ix_courier_profiles_user_id", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
    )
    availability: Mapped[str] = mapped_column(
        String(8), default="offline", server_default="offline", nullable=False
    )
    wallet_blocked: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    wallet_blocked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CourierOffer(Base):
    __tablename__ = "courier_offers"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_OFFER_STATUSES})", name="ck_courier_offers_status"
        ),
        # At most one live offer per order. A partial unique index is what makes
        # "two stores/users offer the same order" impossible at the database
        # level, not just in service code.
        Index(
            "uq_courier_offers_live_order",
            "order_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_courier_offers_courier_status", "courier_id", "status", "created_at"),
        Index("ix_courier_offers_order", "order_id", "created_at"),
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
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(12), default="pending", server_default="pending", nullable=False
    )
    # Always NULL today: offer expiry is an owner policy that has not been
    # approved. The column exists so a TTL can be enabled without a rewrite.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_delivery_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("order_deliveries.id", ondelete="RESTRICT")
    )


class CourierCodDestination(Base):
    """An owner-approved, versioned COD transfer destination.

    No beneficiary account is seeded. ``destination_ref`` is an opaque handle
    selected by an authorized operator; sensitive details, if any, are supplied
    through secure configuration and are never invented by application code.
    """

    __tablename__ = "courier_cod_destinations"
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_courier_cod_destination_version"),
        CheckConstraint(
            f"status IN ({_DESTINATION_STATUSES})",
            name="ck_courier_cod_destination_status",
        ),
        UniqueConstraint("version", name="uq_courier_cod_destination_version"),
        Index(
            "ix_courier_cod_destinations_status",
            "status",
            "created_at",
        ),
        Index(
            "uq_courier_cod_destination_active",
            "status",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    destination_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(12), default="retired", server_default="retired", nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CourierCashSettlement(Base):
    """A declared cash transfer, confirmed by an authorized finance actor.

    Reconciled shape: preserves historical DB columns (store_id, period_start/end,
    recorded_by_user_id, notes) while keeping ORM/app fields used by current code.
    Additive fields are nullable to avoid inventing historical data.
    """

    __tablename__ = "courier_cash_settlements"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_courier_settlements_amount"),
        CheckConstraint(
            f"status IN ({_SETTLEMENT_STATUSES})",
            name="ck_courier_settlements_status",
        ),
        CheckConstraint(
            "confirmed_at IS NULL OR confirmed_by_user_id IS NOT NULL",
            name="ck_courier_settlements_confirmer",
        ),
        Index(
            "ix_courier_cash_settlements_courier",
            "courier_id",
            "status",
            "created_at",
        ),
        UniqueConstraint("idempotency_key", name="uq_courier_settlements_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Historical/preserved fields (source of truth for existing records)
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="JOD", server_default="JOD", nullable=False
    )
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(
        String(12), default="pending", server_default="pending", nullable=False
    )
    # Courier-supplied evidence reference (bank transfer id, receipt, ...).
    transfer_reference: Mapped[str | None] = mapped_column(String(160))
    note: Mapped[str | None] = mapped_column(String(500))
    destination_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courier_cod_destinations.id", ondelete="RESTRICT")
    )
    destination_snapshot: Mapped[dict | None] = mapped_column(JSON)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    confirmed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(String(500))
