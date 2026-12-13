"""Configurable delivery pricing: policies, zones, fuel history and fee quotes.

Each policy is versioned configuration. An order snapshots the policy id, the
distance, the fuel price used and the full fee breakdown, so later edits cannot
change what a customer was charged.

``delivery_fuel_prices`` is an append-only history: a new row is added when an
authorised operator records a fuel price, and the previous/new values stay
auditable. Nothing here fetches a fuel price from an external source.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement, WKTElement
from sqlalchemy import (
    Boolean,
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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

POLICY_STATUSES = ("draft", "active", "paused", "archived")
QUOTE_STATUSES = ("quoted", "ordered", "failed")


class DeliveryPricingPolicy(Base):
    __tablename__ = "delivery_pricing_policies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'active', 'paused', 'archived')",
            name="ck_delivery_pricing_policies_status",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'", name="ck_delivery_pricing_policies_currency"
        ),
        CheckConstraint(
            "base_fee >= 0 AND per_km_fee >= 0 AND min_fee >= 0",
            name="ck_delivery_pricing_policies_fees_nonnegative",
        ),
        CheckConstraint(
            "included_distance_m >= 0",
            name="ck_delivery_pricing_policies_included_nonnegative",
        ),
        CheckConstraint(
            "max_fee IS NULL OR max_fee >= min_fee",
            name="ck_delivery_pricing_policies_max_gte_min",
        ),
        CheckConstraint(
            "free_delivery_threshold IS NULL OR free_delivery_threshold >= 0",
            name="ck_delivery_pricing_policies_free_threshold",
        ),
        CheckConstraint(
            "fuel_reference_price_per_litre IS NULL "
            "OR fuel_reference_price_per_litre > 0",
            name="ck_delivery_pricing_policies_fuel_reference_positive",
        ),
        CheckConstraint(
            "fuel_surcharge_per_km IS NULL OR fuel_surcharge_per_km >= 0",
            name="ck_delivery_pricing_policies_fuel_surcharge_nonnegative",
        ),
        CheckConstraint(
            "fuel_surcharge_per_km IS NULL "
            "OR fuel_reference_price_per_litre IS NOT NULL",
            name="ck_delivery_pricing_policies_fuel_reference_required",
        ),
        CheckConstraint(
            "fuel_surcharge_cap IS NULL OR fuel_surcharge_cap >= 0",
            name="ck_delivery_pricing_policies_fuel_cap_nonnegative",
        ),
        CheckConstraint(
            "version >= 1", name="ck_delivery_pricing_policies_version_positive"
        ),
        CheckConstraint(
            "branch_id IS NULL OR store_id IS NOT NULL",
            name="ck_delivery_pricing_policies_branch_requires_store",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL "
            "OR effective_to > effective_from",
            name="ck_delivery_pricing_policies_effective_window",
        ),
        # Exactly one live policy per branch and one per store (and one global).
        Index(
            "uq_delivery_pricing_active_branch",
            "branch_id",
            unique=True,
            postgresql_where=text("status = 'active' AND branch_id IS NOT NULL"),
        ),
        Index(
            "uq_delivery_pricing_active_store",
            "store_id",
            unique=True,
            postgresql_where=text(
                "status = 'active' AND branch_id IS NULL AND store_id IS NOT NULL"
            ),
        ),
        Index(
            "uq_delivery_pricing_active_global",
            "scope_key",
            unique=True,
            postgresql_where=text(
                "status = 'active' AND branch_id IS NULL AND store_id IS NULL"
            ),
        ),
        Index("ix_delivery_pricing_store_status", "store_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT")
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT")
    )
    scope_key: Mapped[str] = mapped_column(
        String(16), default="global", server_default="global", nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="JOD", server_default="JOD", nullable=False
    )
    base_fee: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    included_distance_m: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    per_km_fee: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    min_fee: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    max_fee: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    free_delivery_threshold: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    fuel_reference_price_per_litre: Mapped[Decimal | None] = mapped_column(
        Numeric(9, 4)
    )
    fuel_surcharge_per_km: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    fuel_surcharge_cap: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    status: Mapped[str] = mapped_column(
        String(16), default="draft", server_default="draft", nullable=False
    )
    effective_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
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


class DeliveryZone(Base):
    """A geographic fee area for one branch.

    Zones are additive modifiers on the branch policy. The boundary is a
    PostGIS polygon; membership is decided by ``ST_Contains`` on the server.
    """

    __tablename__ = "delivery_zones"
    __table_args__ = (
        CheckConstraint("fee_multiplier > 0", name="ck_delivery_zones_multiplier"),
        CheckConstraint(
            "min_fee IS NULL OR min_fee >= 0",
            name="ck_delivery_zones_min_fee_nonnegative",
        ),
        CheckConstraint(
            "max_fee IS NULL OR min_fee IS NULL OR max_fee >= min_fee",
            name="ck_delivery_zones_max_gte_min",
        ),
        UniqueConstraint("branch_id", "name", name="uq_delivery_zones_branch_name"),
        Index(
            "ix_delivery_zones_boundary_gist",
            "boundary",
            postgresql_using="gist",
        ),
        Index("ix_delivery_zones_branch_active", "branch_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    boundary: Mapped[WKBElement | WKTElement] = mapped_column(
        Geometry(geometry_type="POLYGON", srid=4326, spatial_index=False),
        nullable=False,
    )
    fee_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(5, 3), default=Decimal("1"), server_default="1", nullable=False
    )
    min_fee: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    max_fee: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DeliveryFuelPrice(Base):
    """Append-only record of an authorised fuel price update."""

    __tablename__ = "delivery_fuel_prices"
    __table_args__ = (
        CheckConstraint("price_per_litre > 0", name="ck_fuel_price_positive"),
        CheckConstraint(
            "fuel_type IN ('diesel', 'gasoline_95', 'gasoline_90')",
            name="ck_fuel_price_type",
        ),
        Index("ix_fuel_prices_type_effective", "fuel_type", "effective_from"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    fuel_type: Mapped[str] = mapped_column(
        String(24), default="diesel", server_default="diesel", nullable=False
    )
    price_per_litre: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    previous_price_per_litre: Mapped[Decimal | None] = mapped_column(Numeric(9, 4))
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(300), nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DeliveryFeeQuote(Base):
    """Audit/monitoring record for every server-side fee calculation."""

    __tablename__ = "delivery_fee_quotes"
    __table_args__ = (
        CheckConstraint(
            "status IN ('quoted', 'ordered', 'failed')",
            name="ck_delivery_fee_quotes_status",
        ),
        CheckConstraint(
            "distance_m IS NULL OR distance_m >= 0",
            name="ck_delivery_fee_quotes_distance_nonnegative",
        ),
        CheckConstraint(
            "fee_total IS NULL OR fee_total >= 0",
            name="ck_delivery_fee_quotes_fee_nonnegative",
        ),
        Index("ix_delivery_fee_quotes_branch_created", "branch_id", "created_at"),
        Index("ix_delivery_fee_quotes_status_created", "status", "created_at"),
        Index("ix_delivery_fee_quotes_order", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT")
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT")
    )
    customer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    policy_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("delivery_pricing_policies.id", ondelete="RESTRICT")
    )
    zone_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("delivery_zones.id", ondelete="RESTRICT")
    )
    fuel_price_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("delivery_fuel_prices.id", ondelete="RESTRICT")
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    distance_m: Mapped[int | None] = mapped_column(Integer)
    fee_total: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    status: Mapped[str] = mapped_column(
        String(16), default="quoted", server_default="quoted", nullable=False
    )
    failure_reason: Mapped[str | None] = mapped_column(String(300))
    breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
