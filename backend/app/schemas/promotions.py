from __future__ import annotations

import uuid
from datetime import datetime, time
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PromotionType = Literal[
    "percent", "fixed", "free_delivery", "delivery_percent", "delivery_fixed"
]
PromotionScope = Literal["order", "item", "category", "delivery"]
PromotionStatus = Literal["draft", "scheduled", "active", "paused", "ended"]
FundingSource = Literal["SOFRA", "Restaurant", "Shared"]

DELIVERY_TYPES = frozenset({"free_delivery", "delivery_percent", "delivery_fixed"})
FUNDING_FIELDS = (
    "funding_source",
    "sofra_funding_percent",
    "restaurant_funding_percent",
)


def _validate_funding_values(
    *,
    promotion_type: str,
    funding_source: FundingSource | None,
    sofra_percent: Decimal | None,
    restaurant_percent: Decimal | None,
) -> None:
    if promotion_type not in DELIVERY_TYPES:
        if any(value is not None for value in (
            funding_source,
            sofra_percent,
            restaurant_percent,
        )):
            raise ValueError(
                "Only delivery discount promotions may carry funding metadata."
            )
        return
    if funding_source is None or sofra_percent is None or restaurant_percent is None:
        raise ValueError(
            "A delivery discount requires an explicit funder and both percentages."
        )
    if not (
        Decimal("0") <= sofra_percent <= Decimal("100")
        and Decimal("0") <= restaurant_percent <= Decimal("100")
    ):
        raise ValueError("Funding percentages must be between 0 and 100.")
    if sofra_percent + restaurant_percent != Decimal("100"):
        raise ValueError("Funding percentages must sum to exactly 100.")
    if funding_source == "SOFRA" and (
        sofra_percent != Decimal("100") or restaurant_percent != Decimal("0")
    ):
        raise ValueError("SOFRA-funded delivery discounts use 100/0.")
    if funding_source == "Restaurant" and (
        sofra_percent != Decimal("0") or restaurant_percent != Decimal("100")
    ):
        raise ValueError("Restaurant-funded delivery discounts use 0/100.")
    if funding_source == "Shared" and (
        sofra_percent <= Decimal("0") or restaurant_percent <= Decimal("0")
    ):
        raise ValueError("Shared delivery discounts require two positive percentages.")


class PromotionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    promotion_type: PromotionType
    applies_to: PromotionScope = "order"
    code: str | None = Field(default=None, min_length=3, max_length=40)
    percent_off: Decimal | None = Field(
        default=None, gt=0, le=100, max_digits=5, decimal_places=2
    )
    amount_off: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=3
    )
    funding_source: FundingSource | None = None
    sofra_funding_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    restaurant_funding_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    max_discount_amount: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=3
    )
    min_order_subtotal: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=10, decimal_places=3
    )
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    weekday_mask: int = Field(default=127, ge=0, le=127)
    daily_start_time: time | None = None
    daily_end_time: time | None = None
    total_redemption_limit: int | None = Field(default=None, ge=0)
    per_customer_limit: int | None = Field(default=None, ge=0)
    first_order_only: bool = False
    new_customer_only: bool = False
    min_loyalty_tier_rank: int | None = Field(default=None, ge=0, le=100)
    priority: int = Field(default=100, ge=0, le=10_000)
    stackable: bool = True
    exclusion_group: str | None = Field(default=None, max_length=64)
    auto_apply: bool = True
    status: Literal["draft", "scheduled"] = "draft"
    branch_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    item_ids: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    category_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def validate_rules(self) -> PromotionCreateRequest:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("A promotion name is required.")
        if self.code is not None:
            self.code = self.code.strip().upper()
            if not self.code or not all(
                character.isalnum() or character in "_-" for character in self.code
            ):
                raise ValueError(
                    "A coupon code may contain only letters, digits, hyphen and "
                    "underscore."
                )
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("A promotion must end after it starts.")
        if (self.daily_start_time is None) != (self.daily_end_time is None):
            raise ValueError(
                "A daily window requires both a start time and an end time."
            )
        if self.daily_start_time is not None and self.daily_end_time is not None:
            if self.daily_start_time == self.daily_end_time:
                raise ValueError("The daily window must be longer than zero minutes.")
        delivery_scope = self.applies_to == "delivery"
        if delivery_scope != (self.promotion_type in DELIVERY_TYPES):
            raise ValueError(
                "Delivery promotion types must target delivery, and only those types "
                "may."
            )
        if self.promotion_type in {"percent", "delivery_percent"}:
            if self.percent_off is None:
                raise ValueError("A percentage promotion requires percent_off.")
            if self.amount_off is not None:
                raise ValueError("A percentage promotion must not set amount_off.")
        elif self.promotion_type in {"fixed", "delivery_fixed"}:
            if self.amount_off is None:
                raise ValueError("A fixed promotion requires amount_off.")
            if self.percent_off is not None:
                raise ValueError("A fixed promotion must not set percent_off.")
        else:
            if self.percent_off is not None or self.amount_off is not None:
                raise ValueError("A free-delivery promotion sets no discount value.")
        _validate_funding_values(
            promotion_type=self.promotion_type,
            funding_source=self.funding_source,
            sofra_percent=self.sofra_funding_percent,
            restaurant_percent=self.restaurant_funding_percent,
        )
        if self.applies_to in {"item", "category"} and not (
            self.item_ids or self.category_ids
        ):
            raise ValueError(
                "An item or category promotion must target at least one item or "
                "category."
            )
        if self.applies_to == "order" and (self.item_ids or self.category_ids):
            raise ValueError(
                "An order promotion must not target individual items or categories."
            )
        self.branch_ids = list(dict.fromkeys(self.branch_ids))
        self.item_ids = list(dict.fromkeys(self.item_ids))
        self.category_ids = list(dict.fromkeys(self.category_ids))
        return self


class PromotionUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    code: str | None = Field(default=None, max_length=40)
    percent_off: Decimal | None = Field(
        default=None, gt=0, le=100, max_digits=5, decimal_places=2
    )
    amount_off: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=3
    )
    funding_source: FundingSource | None = None
    sofra_funding_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    restaurant_funding_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    max_discount_amount: Decimal | None = Field(
        default=None, gt=0, max_digits=10, decimal_places=3
    )
    min_order_subtotal: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    weekday_mask: int | None = Field(default=None, ge=0, le=127)
    daily_start_time: time | None = None
    daily_end_time: time | None = None
    total_redemption_limit: int | None = Field(default=None, ge=0)
    per_customer_limit: int | None = Field(default=None, ge=0)
    first_order_only: bool | None = None
    new_customer_only: bool | None = None
    min_loyalty_tier_rank: int | None = Field(default=None, ge=0, le=100)
    priority: int | None = Field(default=None, ge=0, le=10_000)
    stackable: bool | None = None
    exclusion_group: str | None = Field(default=None, max_length=64)
    auto_apply: bool | None = None
    branch_ids: list[uuid.UUID] | None = Field(default=None, max_length=100)
    item_ids: list[uuid.UUID] | None = Field(default=None, max_length=500)
    category_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_funding_update(self) -> PromotionUpdateRequest:
        provided = [
            value
            for value in (
                self.funding_source,
                self.sofra_funding_percent,
                self.restaurant_funding_percent,
            )
            if value is not None
        ]
        if provided and len(provided) != len(FUNDING_FIELDS):
            raise ValueError(
                "A funding update must include the source and both percentages."
            )
        if provided:
            _validate_funding_values(
                promotion_type="free_delivery",
                funding_source=self.funding_source,
                sofra_percent=self.sofra_funding_percent,
                restaurant_percent=self.restaurant_funding_percent,
            )
        return self


class PromotionStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["draft", "active", "paused", "ended"]
    reason: str | None = Field(default=None, max_length=300)


class PromotionResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID | None
    name: str
    description: str | None
    promotion_type: PromotionType
    applies_to: PromotionScope
    status: PromotionStatus
    currency: str
    code: str | None
    percent_off: Decimal | None
    amount_off: Decimal | None
    funding_source: FundingSource | None
    sofra_funding_percent: Decimal | None
    restaurant_funding_percent: Decimal | None
    max_discount_amount: Decimal | None
    min_order_subtotal: Decimal
    starts_at: datetime | None
    ends_at: datetime | None
    weekday_mask: int
    daily_start_time: time | None
    daily_end_time: time | None
    total_redemption_limit: int | None
    per_customer_limit: int | None
    first_order_only: bool
    new_customer_only: bool
    min_loyalty_tier_rank: int | None
    priority: int
    stackable: bool
    exclusion_group: str | None
    auto_apply: bool
    version: int
    created_at: datetime
    updated_at: datetime
    branch_ids: list[uuid.UUID]
    item_ids: list[uuid.UUID]
    category_ids: list[uuid.UUID]
    redemption_count: int = 0
    total_discount_amount: Decimal = Decimal("0")
    unique_customers: int = 0


class CustomerPromotionResponse(BaseModel):
    """The customer-facing view of a live campaign (no internal limits leaked)."""

    id: uuid.UUID
    store_id: uuid.UUID | None
    name: str
    description: str | None
    promotion_type: PromotionType
    applies_to: PromotionScope
    percent_off: Decimal | None
    amount_off: Decimal | None
    min_order_subtotal: Decimal
    ends_at: datetime | None
    auto_apply: bool
    requires_code: bool
    branch_ids: list[uuid.UUID]
    item_ids: list[uuid.UUID]
    category_ids: list[uuid.UUID]
