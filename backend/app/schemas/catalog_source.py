from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class SourceImportBatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_path: str
    source_sha256: str
    parser_version: str
    status: str
    restaurant_count: int
    menu_count: int
    item_count: int
    created_at: datetime


class SourceRestaurantReviewResponse(BaseModel):
    id: uuid.UUID
    batch_id: uuid.UUID
    source_line: int
    source_name: str
    review_flags: list[str]
    review_status: str
    hours_proposal_type: str | None
    hours_proposal_status: str
    hours_proposal_source: str | None
    hours_proposal: list[dict[str, object]] | None
    item_count: int
    items_missing_price_count: int


class SourceCatalogItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    batch_id: uuid.UUID
    restaurant_id: uuid.UUID
    menu_id: uuid.UUID | None
    source_line: int
    source_end_line: int
    source_label: str | None
    source_body: str
    source_raw: str
    source_record_sha256: str
    price_amount: Decimal | None
    currency: str | None
    price_source_text: str | None
    price_parse_status: str
    review_status: str
    review_flags: list[str]


class SourceMenuReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    batch_id: uuid.UUID
    restaurant_id: uuid.UUID
    source_line: int
    source_name: str
    review_status: str
