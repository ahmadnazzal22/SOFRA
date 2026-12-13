from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SourceImportBatch(Base):
    __tablename__ = "source_import_batches"
    __table_args__ = (
        UniqueConstraint(
            "source_id",
            "source_sha256",
            "parser_version",
            name="uq_source_import_batch_version",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_path: Mapped[str] = mapped_column(String(512), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    source_content: Mapped[str] = mapped_column(Text, nullable=False)
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    restaurant_count: Mapped[int] = mapped_column(Integer, nullable=False)
    menu_count: Mapped[int] = mapped_column(Integer, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SourceRestaurant(Base):
    __tablename__ = "source_restaurants"
    __table_args__ = (
        UniqueConstraint(
            "batch_id", "source_line", name="uq_source_restaurant_batch_line"
        ),
        UniqueConstraint("batch_id", "id", name="uq_source_restaurant_batch_id"),
        ForeignKeyConstraint(
            ["batch_id"],
            ["source_import_batches.id"],
            name="fk_source_restaurants_batch",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "hours_proposal_status IN ('not_proposed', 'proposed')",
            name="ck_source_restaurants_hours_proposal_status",
        ),
        CheckConstraint(
            "review_status = 'needs_review'",
            name="ck_source_restaurants_review_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_line: Mapped[int] = mapped_column(Integer, nullable=False)
    source_name: Mapped[str] = mapped_column(String(512), nullable=False)
    review_flags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    review_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="needs_review"
    )
    hours_proposal_type: Mapped[str | None] = mapped_column(String(32))
    hours_proposal_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="not_proposed"
    )
    hours_proposal_source: Mapped[str | None] = mapped_column(String(64))
    hours_proposal: Mapped[list[dict[str, object]] | None] = mapped_column(JSON)


class SourceMenu(Base):
    __tablename__ = "source_menus"
    __table_args__ = (
        UniqueConstraint("batch_id", "source_line", name="uq_source_menu_batch_line"),
        UniqueConstraint("batch_id", "id", name="uq_source_menu_batch_id"),
        ForeignKeyConstraint(
            ["batch_id"],
            ["source_import_batches.id"],
            name="fk_source_menus_batch",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["batch_id", "restaurant_id"],
            ["source_restaurants.batch_id", "source_restaurants.id"],
            name="fk_source_menus_restaurant",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    restaurant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_line: Mapped[int] = mapped_column(Integer, nullable=False)
    source_name: Mapped[str] = mapped_column(String(512), nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="needs_review"
    )


class SourceCatalogItem(Base):
    __tablename__ = "source_catalog_items"
    __table_args__ = (
        UniqueConstraint("batch_id", "source_line", name="uq_source_item_batch_line"),
        ForeignKeyConstraint(
            ["batch_id"],
            ["source_import_batches.id"],
            name="fk_source_items_batch",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["batch_id", "restaurant_id"],
            ["source_restaurants.batch_id", "source_restaurants.id"],
            name="fk_source_items_restaurant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["batch_id", "menu_id"],
            ["source_menus.batch_id", "source_menus.id"],
            name="fk_source_items_menu",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "price_parse_status IN ('parsed', 'missing', 'invalid')",
            name="ck_source_items_price_parse_status",
        ),
        CheckConstraint(
            "(price_parse_status = 'parsed' AND price_amount > 0 AND currency = 'JOD') "
            "OR (price_parse_status <> 'parsed' AND price_amount IS NULL "
            "AND currency IS NULL)",
            name="ck_source_items_price_value_consistency",
        ),
        CheckConstraint(
            "review_status IN ('needs_review', 'incomplete')",
            name="ck_source_items_review_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    batch_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    restaurant_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    menu_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    source_line: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    source_label: Mapped[str | None] = mapped_column(String(512))
    source_body: Mapped[str] = mapped_column(Text, nullable=False)
    source_raw: Mapped[str] = mapped_column(Text, nullable=False)
    source_record_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    price_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    currency: Mapped[str | None] = mapped_column(String(3))
    price_source_text: Mapped[str | None] = mapped_column(String(512))
    price_parse_status: Mapped[str] = mapped_column(String(16), nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="needs_review"
    )
    review_flags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
