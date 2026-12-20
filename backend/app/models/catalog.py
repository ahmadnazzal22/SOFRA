from __future__ import annotations

import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import TYPE_CHECKING

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement, WKTElement
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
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

if TYPE_CHECKING:
    from app.models.stores import Store


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (
        CheckConstraint(
            "review_status IN ('draft', 'pending_review', 'approved', 'rejected')",
            name="ck_brands_review_status",
        ),
        UniqueConstraint("test_data_key", name="uq_brands_test_data_key"),
        UniqueConstraint("source_key", name="uq_brands_source_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(String(2048))
    review_status: Mapped[str] = mapped_column(
        String(24), default="draft", server_default="draft", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    is_test_data: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    test_data_key: Mapped[str | None] = mapped_column(String(128))
    source_restaurant_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_restaurants.id", ondelete="RESTRICT")
    )
    name_en: Mapped[str | None] = mapped_column(String(160))
    # Admin-dashboard catalog import tracking (migration s20261205_admin_catalog).
    source_key: Mapped[str | None] = mapped_column(String(128))
    source_payload: Mapped[dict | None] = mapped_column(JSONB)
    manually_edited_at: Mapped[datetime | None] = mapped_column(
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

    branches: Mapped[list[Branch]] = relationship(back_populates="brand")
    memberships: Mapped[list[BrandMembership]] = relationship(back_populates="brand")


class Branch(Base):
    __tablename__ = "branches"
    __table_args__ = (
        Index("ix_branches_store_id", "store_id"),
        UniqueConstraint("test_data_key", name="uq_branches_test_data_key"),
        UniqueConstraint("source_key", name="uq_branches_source_key"),
        CheckConstraint(
            "review_status IN ('draft', 'pending_review', 'approved', 'rejected')",
            name="ck_branches_review_status",
        ),
        CheckConstraint(
            "data_verification_status IN ('unverified', 'test_fixture', 'verified')",
            name="ck_branches_data_verification_status",
        ),
        CheckConstraint(
            "test_service_status IN ('unknown', 'open', 'closed', 'unavailable')",
            name="ck_branches_test_service_status",
        ),
        CheckConstraint(
            "NOT test_data_retired OR is_test_data",
            name="ck_branches_test_retirement_scope",
        ),
        CheckConstraint(
            "delivery_radius_m IS NULL OR delivery_radius_m > 0",
            name="ck_branches_delivery_radius_positive",
        ),
        CheckConstraint(
            "delivery_fee IS NULL OR delivery_fee >= 0",
            name="ck_branches_delivery_fee_nonnegative",
        ),
        CheckConstraint(
            "(temporarily_closed_until IS NULL AND temporary_closure_reason IS NULL) "
            "OR temporarily_closed_until IS NOT NULL",
            name="ck_branches_temporary_closure",
        ),
        UniqueConstraint("id", "brand_id", name="uq_branches_id_brand"),
        Index(
            "ix_branches_location_gist",
            "location",
            postgresql_using="gist",
        ),
        Index("ix_branches_brand_id", "brand_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    address: Mapped[str | None] = mapped_column(String(512))
    timezone_name: Mapped[str] = mapped_column(String(64), nullable=False)
    location: Mapped[WKBElement | WKTElement | None] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326, spatial_index=False)
    )
    city: Mapped[str | None] = mapped_column(String(120))
    district: Mapped[str | None] = mapped_column(String(120))
    contact_label: Mapped[str | None] = mapped_column(String(80))
    is_test_data: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    test_data_retired: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    test_data_key: Mapped[str | None] = mapped_column(String(128))
    # Admin-dashboard catalog import tracking (migration s20261205_admin_catalog).
    source_key: Mapped[str | None] = mapped_column(String(128))
    source_payload: Mapped[dict | None] = mapped_column(JSONB)
    manually_edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    data_verification_status: Mapped[str] = mapped_column(
        String(24), default="unverified", server_default="unverified", nullable=False
    )
    location_source: Mapped[str | None] = mapped_column(String(64))
    test_service_status: Mapped[str] = mapped_column(
        String(16), default="unknown", server_default="unknown", nullable=False
    )
    delivery_radius_m: Mapped[int | None] = mapped_column(Integer)
    delivery_fee: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    delivery_policy_source: Mapped[str | None] = mapped_column(String(64))
    delivery_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    temporarily_closed_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    temporary_closure_reason: Mapped[str | None] = mapped_column(String(280))
    review_status: Mapped[str] = mapped_column(
        String(24), default="draft", server_default="draft", nullable=False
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

    brand: Mapped[Brand] = relationship(back_populates="branches")
    store: Mapped[Store] = relationship(back_populates="branches")
    opening_hours: Mapped[list[BranchOpeningHour]] = relationship(
        back_populates="branch"
    )
    opening_hour_exceptions: Mapped[list[BranchOpeningHourException]] = relationship(
        back_populates="branch"
    )
    menus: Mapped[list[Menu]] = relationship(back_populates="branch")
    branch_items: Mapped[list[BranchItem]] = relationship(back_populates="branch")


class BranchOpeningHour(Base):
    __tablename__ = "branch_opening_hours"
    __table_args__ = (
        CheckConstraint(
            "day_of_week BETWEEN 0 AND 6", name="ck_branch_opening_hours_day"
        ),
        CheckConstraint(
            "opens_at <> closes_at", name="ck_branch_opening_hours_time_range"
        ),
        UniqueConstraint(
            "branch_id",
            "day_of_week",
            "opens_at",
            name="uq_branch_opening_hours_interval",
        ),
        CheckConstraint(
            "verification_status IN ('proposed', 'confirmed', 'rejected')",
            name="ck_branch_opening_hours_verification_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    opens_at: Mapped[time] = mapped_column(Time, nullable=False)
    closes_at: Mapped[time] = mapped_column(Time, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(64), default="operator", server_default="operator", nullable=False
    )
    verification_status: Mapped[str] = mapped_column(
        String(16), default="proposed", server_default="proposed", nullable=False
    )

    branch: Mapped[Branch] = relationship(back_populates="opening_hours")


class BranchOpeningHourException(Base):
    """Dated override of the weekly opening-hours schedule.

    A row either closes the branch for the whole local date (``is_closed``) or
    replaces the weekly intervals with a single interval, including overnight
    intervals where ``closes_at`` is earlier than ``opens_at``.
    """

    __tablename__ = "branch_opening_hour_exceptions"
    __table_args__ = (
        CheckConstraint(
            "(is_closed AND opens_at IS NULL AND closes_at IS NULL) "
            "OR (NOT is_closed AND opens_at IS NOT NULL AND closes_at IS NOT NULL "
            "AND opens_at <> closes_at)",
            name="ck_branch_opening_hour_exceptions_times",
        ),
        UniqueConstraint(
            "branch_id",
            "exception_date",
            name="uq_branch_opening_hour_exceptions_date",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False
    )
    exception_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_closed: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    opens_at: Mapped[time | None] = mapped_column(Time)
    closes_at: Mapped[time | None] = mapped_column(Time)
    reason: Mapped[str | None] = mapped_column(String(280))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    branch: Mapped[Branch] = relationship(back_populates="opening_hour_exceptions")


class BrandMembership(Base):
    """Explicit brand-scoped membership granted by SOFRA administration.

    Holding a store role never creates one of these rows. ``role_key`` reuses
    the approved store role catalogue (owner/manager); the permission matrix
    itself lives in ``app.services.store_permissions``.
    """

    __tablename__ = "brand_memberships"
    __table_args__ = (
        CheckConstraint(
            "role_key IN ('owner', 'manager')", name="ck_brand_memberships_role_key"
        ),
        CheckConstraint(
            "status IN ('active', 'suspended', 'revoked')",
            name="ck_brand_memberships_status",
        ),
        UniqueConstraint("brand_id", "user_id", name="uq_brand_memberships_brand_user"),
        UniqueConstraint("brand_id", "id", name="uq_brand_memberships_brand_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("brands.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role_key: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), default="active", server_default="active", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    brand: Mapped[Brand] = relationship(back_populates="memberships")
    branch_scopes: Mapped[list[BrandMembershipBranch]] = relationship(
        back_populates="membership",
        cascade="all, delete-orphan",
    )


class BrandMembershipBranch(Base):
    """Optional branch scope for a brand membership.

    No rows means the membership covers every branch of the brand. When rows
    exist, only those branches are in scope. The composite foreign keys tie the
    branch and the membership to the same brand at the database level.
    """

    __tablename__ = "brand_membership_branches"
    __table_args__ = (
        ForeignKeyConstraint(
            ["brand_membership_id", "brand_id"],
            ["brand_memberships.id", "brand_memberships.brand_id"],
            name="fk_brand_membership_branches_membership",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["branch_id", "brand_id"],
            ["branches.id", "branches.brand_id"],
            name="fk_brand_membership_branches_branch",
            ondelete="RESTRICT",
        ),
        PrimaryKeyConstraint("brand_membership_id", "branch_id"),
    )

    brand_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True))
    brand_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True))
    branch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True))

    membership: Mapped[BrandMembership] = relationship(
        back_populates="branch_scopes", overlaps="branch"
    )
    branch: Mapped[Branch] = relationship(
        viewonly=True, overlaps="branch_scopes,membership"
    )


class Menu(Base):
    __tablename__ = "menus"
    __table_args__ = (
        UniqueConstraint("branch_id", "name", name="uq_menus_branch_name"),
        UniqueConstraint("test_data_key", name="uq_menus_test_data_key"),
        UniqueConstraint("source_key", name="uq_menus_source_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(512))
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    test_data_key: Mapped[str | None] = mapped_column(String(128))
    # Admin-dashboard catalog import tracking (migration s20261205_admin_catalog).
    name_en: Mapped[str | None] = mapped_column(String(120))
    source_key: Mapped[str | None] = mapped_column(String(128))
    source_payload: Mapped[dict | None] = mapped_column(JSONB)
    manually_edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    source_menu_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_menus.id", ondelete="RESTRICT")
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

    branch: Mapped[Branch] = relationship(back_populates="menus")
    categories: Mapped[list[Category]] = relationship(back_populates="menu")


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("test_data_key", name="uq_categories_test_data_key"),
        UniqueConstraint("source_key", name="uq_categories_source_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    menu_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("menus.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(String(512))
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    test_data_key: Mapped[str | None] = mapped_column(String(128))
    # Admin-dashboard catalog import tracking (migration s20261205_admin_catalog).
    name_en: Mapped[str | None] = mapped_column(String(120))
    source_key: Mapped[str | None] = mapped_column(String(128))
    source_payload: Mapped[dict | None] = mapped_column(JSONB)
    manually_edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    classification_source: Mapped[str | None] = mapped_column(String(64))

    menu: Mapped[Menu] = relationship(back_populates="categories")
    items: Mapped[list[Item]] = relationship(back_populates="category")


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (
        UniqueConstraint("test_data_key", name="uq_items_test_data_key"),
        UniqueConstraint("source_key", name="uq_items_source_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(String(2048))
    sort_order: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    test_data_key: Mapped[str | None] = mapped_column(String(128))
    source_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_catalog_items.id", ondelete="RESTRICT")
    )
    # Admin-dashboard catalog import tracking (migration s20261205_admin_catalog).
    name_en: Mapped[str | None] = mapped_column(String(160))
    source_key: Mapped[str | None] = mapped_column(String(128))
    source_payload: Mapped[dict | None] = mapped_column(JSONB)
    manually_edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    category: Mapped[Category] = relationship(back_populates="items")
    branch_prices: Mapped[list[BranchItem]] = relationship(back_populates="item")


class BranchItem(Base):
    __tablename__ = "branch_items"
    __table_args__ = (
        CheckConstraint("price > 0", name="ck_branch_items_price_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_branch_items_currency"),
        UniqueConstraint("branch_id", "item_id", name="uq_branch_items_branch_item"),
        UniqueConstraint("test_data_key", name="uq_branch_items_test_data_key"),
        UniqueConstraint("source_key", name="uq_branch_items_source_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("branches.id", ondelete="RESTRICT"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("items.id", ondelete="RESTRICT"), nullable=False
    )
    price: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="JOD", server_default="JOD", nullable=False
    )
    is_available: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    test_data_key: Mapped[str | None] = mapped_column(String(128))
    source_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_catalog_items.id", ondelete="RESTRICT")
    )
    # Admin-dashboard catalog import tracking (migration s20261205_admin_catalog).
    source_key: Mapped[str | None] = mapped_column(String(128))
    source_payload: Mapped[dict | None] = mapped_column(JSONB)
    manually_edited_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    branch: Mapped[Branch] = relationship(back_populates="branch_items")
    item: Mapped[Item] = relationship(back_populates="branch_prices")
