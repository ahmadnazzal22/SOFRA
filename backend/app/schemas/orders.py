from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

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
    coupon_codes: list[str] = Field(default_factory=list, max_length=5)
    loyalty_points: int = Field(default=0, ge=0, le=1_000_000)
    loyalty_reward_id: uuid.UUID | None = None
    referral_code: str | None = Field(default=None, min_length=6, max_length=16)

    @model_validator(mode="after")
    def validate_order(self) -> OrderCreateRequest:
        self.delivery_address = self.delivery_address.strip()
        if not self.delivery_address:
            raise ValueError("A delivery address is required.")
        item_ids = [line.item_id for line in self.items]
        if len(set(item_ids)) != len(item_ids):
            raise ValueError("Each item may appear only once in an order.")
        normalized = []
        for code in self.coupon_codes:
            cleaned = code.strip().upper()
            if not cleaned:
                continue
            if len(cleaned) > 40:
                raise ValueError("A coupon code is too long.")
            normalized.append(cleaned)
        self.coupon_codes = list(dict.fromkeys(normalized))
        if self.loyalty_points and self.loyalty_reward_id is not None:
            raise ValueError(
                "Redeem either loyalty points or a reward, not both, in one order."
            )
        if self.referral_code is not None:
            self.referral_code = self.referral_code.strip().upper()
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
    discount_amount: Decimal = Decimal("0")


class OrderQuoteItemResponse(BaseModel):
    item_id: uuid.UUID
    item_name: str
    quantity: int
    unit_price: Decimal
    currency: str
    line_total: Decimal
    discount_amount: Decimal = Decimal("0")


class AppliedPromotionResponse(BaseModel):
    promotion_id: uuid.UUID
    name: str
    code: str | None
    discount_amount: Decimal
    delivery_discount: Decimal


class DeliveryBreakdownResponse(BaseModel):
    currency: str
    distance_m: int
    distance_km: Decimal
    distance_basis: str
    base_fee: Decimal
    included_distance_m: int
    chargeable_distance_m: int
    per_km_fee: Decimal
    distance_charge: Decimal
    fuel_adjustment: Decimal
    zone_name: str | None = None
    zone_multiplier: Decimal = Decimal("1")
    zone_adjustment: Decimal = Decimal("0")
    subtotal_before_clamp: Decimal
    min_fee: Decimal
    max_fee: Decimal | None = None
    total_fee: Decimal
    free_delivery_applied: bool
    clamped: bool
    notes: list[str] = Field(default_factory=list)


class OrderQuoteResponse(BaseModel):
    branch_id: uuid.UUID
    currency: str
    subtotal: Decimal
    delivery_fee: Decimal
    total: Decimal
    delivery_fee_source: str
    is_test_order: bool
    items: list[OrderQuoteItemResponse]
    promotion_discount: Decimal = Decimal("0")
    delivery_discount: Decimal = Decimal("0")
    loyalty_discount: Decimal = Decimal("0")
    discount_total: Decimal = Decimal("0")
    loyalty_points_redeemed: int = 0
    delivery_distance_m: int | None = None
    delivery_breakdown: DeliveryBreakdownResponse | None = None
    applied_promotions: list[AppliedPromotionResponse] = Field(default_factory=list)
    loyalty_points_balance: int | None = None
    max_redeemable_points: int | None = None
    # Additive fields for explicit quote confirmation; existing clients may ignore them.
    quote_fingerprint: str | None = None
    issued_at: datetime | None = None
    expires_at: datetime | None = None


class OrderEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_user_id: uuid.UUID
    actor_type: str
    event_type: str
    previous_status: str | None
    new_status: str
    reason: str | None
    created_at: datetime


class OrderResponse(BaseModel):
    id: uuid.UUID
    customer_id: uuid.UUID
    branch_id: uuid.UUID
    store_id: uuid.UUID
    status: OrderStatus
    payment_status: str
    currency: str
    subtotal: Decimal
    delivery_fee: Decimal
    delivery_fee_source: str
    promotion_discount: Decimal = Decimal("0")
    delivery_discount: Decimal = Decimal("0")
    loyalty_discount: Decimal = Decimal("0")
    discount_total: Decimal = Decimal("0")
    loyalty_points_redeemed: int = 0
    coupon_code: str | None = None
    delivery_distance_m: int | None = None
    delivery_fee_breakdown: dict[str, Any] | None = None
    promotion_snapshot: dict[str, Any] | None = None
    total: Decimal
    delivery_address: str
    latitude: Decimal
    longitude: Decimal
    is_test_order: bool
    cancel_request_by: str | None
    cancel_request_status: str | None
    cancel_request_reason: str | None
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemResponse]
    events: list[OrderEventResponse]
