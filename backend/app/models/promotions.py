"""Promotion campaigns, targeting and redemption records.

A promotion is configuration; the authoritative calculation lives in
:mod:`app.services.promotions.engine` and the applied result is snapshotted onto
the order (`orders.promotion_snapshot`) so later rule changes never rewrite
history.

Redemptions are unique per ``(promotion_id, order_id)``, which is what makes a
double redemption impossible even under concurrency.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

PROMOTION_TYPES = (
    "percent",
    "fixed",
    "free_delivery",
    "delivery_percent",
    "delivery_fixed",
)
PROMOTION_SCOPES = ("order", "item", "category", "delivery")
PROMOTION_STATUSES = ("draft", "scheduled", "active", "paused", "ended")
REDEMPTION_STATUSES = ("applied", "reversed")
FUNDING_SOURCES = ("SOFRA", "Restaurant", "Shared")
DELIVERY_TYPES = ("free_delivery", "delivery_percent", "delivery_fixed")


class Promotion(Base):
    __tablename__ = "promotions"
    __table_args__ = (
        CheckConstraint(
            "promotion_type IN ('percent', 'fixed', 'free_delivery', "
            "'delivery_percent', 'delivery_fixed')",
            name="ck_promotions_type",
        ),
        CheckConstraint(
            "applies_to IN ('order', 'item', 'category', 'delivery')",
            name="ck_promotions_scope",
        ),
        CheckConstraint(
            "status IN ('draft', 'scheduled', 'active', 'paused', 'ended')",
            name="ck_promotions_status",
        ),
        CheckConstraint(
            "(applies_to = 'delivery') = "
            "(promotion_type IN ('free_delivery', 'delivery_percent', "
            "'delivery_fixed'))",
            name="ck_promotions_scope_type_consistency",
        ),
        CheckConstraint(
            "(promotion_type IN ('percent', 'delivery_percent') "
            "AND percent_off IS NOT NULL AND percent_off > 0 "
            "AND percent_off <= 100) "
            "OR (promotion_type IN ('fixed', 'delivery_fixed') "
            "AND amount_off IS NOT NULL AND amount_off > 0) "
            "OR (promotion_type = 'free_delivery' AND percent_off IS NULL "
            "AND amount_off IS NULL)",
            name="ck_promotions_discount_shape",
        ),
        CheckConstraint(
            "funding_source IS NULL OR "
            "funding_source IN ('SOFRA', 'Restaurant', 'Shared')",
            name="ck_promotions_funding_source",
        ),
        CheckConstraint(
            "funding_source IS NULL OR promotion_type IN "
            "('free_delivery', 'delivery_percent', 'delivery_fixed')",
            name="ck_promotions_funding_shape",
        ),
        CheckConstraint(
            "(funding_source IS NULL) = (sofra_funding_percent IS NULL) "
            "AND (sofra_funding_percent IS NULL) = "
            "(restaurant_funding_percent IS NULL)",
            name="ck_promotions_funding_percent_pair",
        ),
        CheckConstraint(
            "sofra_funding_percent IS NULL OR "
            "(sofra_funding_percent >= 0 AND sofra_funding_percent <= 100 "
            "AND restaurant_funding_percent >= 0 "
            "AND restaurant_funding_percent <= 100 "
            "AND sofra_funding_percent + restaurant_funding_percent = 100)",
            name="ck_promotions_funding_totals",
        ),
        CheckConstraint(
            "funding_source IS DISTINCT FROM 'SOFRA' OR "
            "(sofra_funding_percent = 100 AND restaurant_funding_percent = 0)",
            name="ck_promotions_funding_sofra_shape",
        ),
        CheckConstraint(
            "funding_source IS DISTINCT FROM 'Restaurant' OR "
            "(sofra_funding_percent = 0 AND restaurant_funding_percent = 100)",
            name="ck_promotions_funding_restaurant_shape",
        ),
        CheckConstraint(
            "funding_source IS DISTINCT FROM 'Shared' OR "
            "(sofra_funding_percent > 0 AND restaurant_funding_percent > 0)",
            name="ck_promotions_funding_shared_positive",
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_promotions_currency"),
        CheckConstraint(
            "min_order_subtotal >= 0", name="ck_promotions_min_order_nonnegative"
        ),
        CheckConstraint(
            "max_discount_amount IS NULL OR max_discount_amount > 0",
            name="ck_promotions_max_discount_positive",
        ),
        CheckConstraint(
            "total_redemption_limit IS NULL OR total_redemption_limit >= 0",
            name="ck_promotions_total_limit_nonnegative",
        ),
        CheckConstraint(
            "per_customer_limit IS NULL OR per_customer_limit >= 0",
            name="ck_promotions_customer_limit_nonnegative",
        ),
        CheckConstraint(
            "weekday_mask BETWEEN 0 AND 127", name="ck_promotions_weekday_mask"
        ),
        CheckConstraint(
            "(daily_start_time IS NULL) = (daily_end_time IS NULL)",
            name="ck_promotions_daily_window_pair",
        ),
        CheckConstraint(
            "starts_at IS NULL OR ends_at IS NULL OR ends_at > starts_at",
            name="ck_promotions_dates_ordered",
        ),
        CheckConstraint(
            "code IS NULL OR code ~ '^[A-Z0-9][A-Z0-9_-]{2,39}$'",
            name="ck_promotions_code_format",
        ),
        CheckConstraint("version >= 1", name="ck_promotions_version_positive"),
        UniqueConstraint("code", name="uq_promotions_code"),
        Index("ix_promotions_store_status", "store_id", "status"),
        Index("ix_promotions_window", "status", "starts_at", "ends_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    promotion_type: Mapped[str] = mapped_column(String(24), nullable=False)
    applies_to: Mapped[str] = mapped_column(
        String(16), default="order", server_default="order", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="draft", server_default="draft", nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(3), default="JOD", server_default="JOD", nullable=False
    )
    code: Mapped[str | None] = mapped_column(String(40))
    percent_off: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    amount_off: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    funding_source: Mapped[str | None] = mapped_column(String(16))
    sofra_funding_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    restaurant_funding_percent: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    max_discount_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    min_order_subtotal: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    weekday_mask: Mapped[int] = mapped_column(
        Integer, default=127, server_default="127", nullable=False
    )
    daily_start_time: Mapped[time | None] = mapped_column(Time)
    daily_end_time: Mapped[time | None] = mapped_column(Time)
    total_redemption_limit: Mapped[int | None] = mapped_column(Integer)
    per_customer_limit: Mapped[int | None] = mapped_column(Integer)
    first_order_only: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    new_customer_only: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    min_loyalty_tier_rank: Mapped[int | None] = mapped_column(Integer)
    priority: Mapped[int] = mapped_column(
        Integer, default=100, server_default="100", nullable=False
    )
    stackable: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    exclusion_group: Mapped[str | None] = mapped_column(String(64))
    auto_apply: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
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

    branches: Mapped[list[PromotionBranch]] = relationship(
        back_populates="promotion", cascade="all, delete-orphan"
    )
    items: Mapped[list[PromotionItem]] = relationship(
        back_populates="promotion", cascade="all, delete-orphan"
    )
    categories: Mapped[list[PromotionCategory]] = relationship(
        back_populates="promotion", cascade="all, delete-orphan"
    )


class PromotionBranch(Base):
    __tablename__ = "promotion_branches"
    __table_args__ = ()

    promotion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotions.id", ondelete="CASCADE"), primary_key=True
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("branches.id", ondelete="CASCADE"), primary_key=True
    )

    promotion: Mapped[Promotion] = relationship(back_populates="branches")


class PromotionItem(Base):
    __tablename__ = "promotion_items"
    __table_args__ = (Index("ix_promotion_items_item", "item_id"),)

    promotion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotions.id", ondelete="CASCADE"), primary_key=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )

    promotion: Mapped[Promotion] = relationship(back_populates="items")


class PromotionCategory(Base):
    __tablename__ = "promotion_categories"
    __table_args__ = (Index("ix_promotion_categories_category", "category_id"),)

    promotion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotions.id", ondelete="CASCADE"), primary_key=True
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True
    )

    promotion: Mapped[Promotion] = relationship(back_populates="categories")


class PromotionRedemption(Base):
    """The immutable record that a promotion was applied to an order.

    ``(promotion_id, order_id)`` is unique: a second application for the same
    order is rejected by the database, not only by application logic.
    """

    __tablename__ = "promotion_redemptions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('applied', 'reversed')", name="ck_promotion_redemptions_status"
        ),
        CheckConstraint(
            "discount_amount >= 0", name="ck_promotion_redemptions_amount_nonnegative"
        ),
        CheckConstraint(
            "delivery_discount >= 0",
            name="ck_promotion_redemptions_delivery_nonnegative",
        ),
        CheckConstraint(
            "reversed_at IS NULL OR status = 'reversed'",
            name="ck_promotion_redemptions_reversal_state",
        ),
        UniqueConstraint(
            "promotion_id", "order_id", name="uq_promotion_redemptions_order"
        ),
        Index("ix_promotion_redemptions_customer", "customer_id", "created_at"),
        Index("ix_promotion_redemptions_promotion", "promotion_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    promotion_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("promotions.id", ondelete="RESTRICT"), nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    code_used: Mapped[str | None] = mapped_column(String(40))
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    delivery_discount: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="applied", server_default="applied", nullable=False
    )
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversal_reason: Mapped[str | None] = mapped_column(Text)

    promotion: Mapped[Promotion] = relationship()
