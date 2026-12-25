from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

OrderStatus = Literal[
    "pending",
    "accepted",
    "preparing",
    "ready",
    "out_for_delivery",
    "delivered",
    "rejected",
    "cancelled",
]


class OrderItemCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: uuid.UUID
    quantity: int = Field(strict=True, gt=0)


class OrderCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branch_id: uuid.UUID
    items: list[OrderItemCreateRequest] = Field(min_length=1, max_length=50)
    delivery_address: str = Field(min_length=1, max_length=512)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    payment_method: Literal["cash_on_delivery", "card"] = "cash_on_delivery"
    customer_phone_e164: str | None = Field(
        default=None, pattern=r"^\+[1-9][0-9]{7,14}$"
    )
    customer_note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_order(self) -> OrderCreateRequest:
        self.delivery_address = self.delivery_address.strip()
        if not self.delivery_address:
            raise ValueError("A delivery address is required.")
        if self.customer_note is not None:
            self.customer_note = self.customer_note.strip() or None
        item_ids = [line.item_id for line in self.items]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("Each item may appear only once in an order.")
        return self


class OrderStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: OrderStatus
    reason: str | None = Field(default=None, max_length=500)


class CancellationRequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def normalize_reason(self) -> CancellationRequestBody:
        self.reason = self.reason.strip()
        if not self.reason:
            raise ValueError("A cancellation reason is required.")
        return self


class CancellationDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=500)


class OrderItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    item_id: uuid.UUID
    item_name: str
    item_description: str | None
    quantity: int
    unit_price: Decimal
    currency: str
    line_total: Decimal


class OrderQuoteItemResponse(BaseModel):
    item_id: uuid.UUID
    item_name: str
    quantity: int
    unit_price: Decimal
    currency: str
    line_total: Decimal


class OrderQuoteResponse(BaseModel):
    branch_id: uuid.UUID
    store_id: uuid.UUID
    currency: str
    subtotal: Decimal
    delivery_fee: Decimal
    total: Decimal
    delivery_fee_source: str
    delivery_distance_m: float
    payment_method: str
    is_test_order: bool
    items: list[OrderQuoteItemResponse]


class OrderEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_type: str
    event_type: str
    previous_status: str | None
    new_status: str
    reason: str | None
    event_metadata: dict[str, object] | None = None
    created_at: datetime


class OrderResponse(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    branch_id: uuid.UUID
    store_id: uuid.UUID
    status: OrderStatus
    payment_status: str
    payment_method: str
    customer_phone_e164: str | None
    customer_note: str | None
    currency: str
    subtotal: Decimal
    delivery_fee: Decimal
    delivery_fee_source: str
    total: Decimal
    delivery_address: str
    latitude: Decimal
    longitude: Decimal
    delivery_status: str | None = None
    is_test_order: bool
    cancel_request_by: str | None
    cancel_request_status: str | None
    cancel_request_reason: str | None
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemResponse]
    events: list[OrderEventResponse]
