from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

LedgerEntryType = Literal["earn", "redeem", "expire", "reverse", "adjust"]
RewardType = Literal["fixed_discount", "free_delivery"]
ReferralStatus = Literal["pending", "qualified", "rewarded", "reversed", "rejected"]
LoyaltyReviewDecisionType = Literal["KEEP_POINTS", "REVERSE_POINTS"]
LoyaltyReviewCaseStatus = Literal["pending", "keep_points", "reversed_points"]


class TierResponse(BaseModel):
    id: uuid.UUID
    key: str
    name: str
    rank: int
    min_lifetime_points: int
    earn_multiplier: Decimal
    discount_percent: Decimal
    free_delivery_threshold: Decimal | None
    is_active: bool


class TierUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_lifetime_points: int | None = Field(default=None, ge=0)
    earn_multiplier: Decimal | None = Field(
        default=None, ge=1, le=10, max_digits=5, decimal_places=3
    )
    discount_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    free_delivery_threshold: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    is_active: bool | None = None


class ProgramSettingsResponse(BaseModel):
    points_per_currency_unit: Decimal
    redemption_value_per_point: Decimal
    max_redeem_percent: Decimal
    min_redeem_points: int
    points_expiry_days: int
    referral_reward_points: int
    referred_bonus_points: int
    is_active: bool
    updated_at: datetime


class ProgramSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points_per_currency_unit: Decimal | None = Field(
        default=None, ge=0, max_digits=9, decimal_places=3
    )
    redemption_value_per_point: Decimal | None = Field(
        default=None, ge=0, max_digits=9, decimal_places=6
    )
    max_redeem_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    min_redeem_points: int | None = Field(default=None, ge=0)
    points_expiry_days: int | None = Field(default=None, ge=0, le=3650)
    referral_reward_points: int | None = Field(default=None, ge=0)
    referred_bonus_points: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class LoyaltyLedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_type: LedgerEntryType
    points: int
    balance_after: int
    order_id: uuid.UUID | None
    reward_id: uuid.UUID | None
    reason: str | None
    expires_at: datetime | None
    created_at: datetime


class LoyaltyAccountResponse(BaseModel):
    customer_id: uuid.UUID
    points_balance: int
    lifetime_points: int
    expiring_soon_points: int
    tier: TierResponse | None
    next_tier: TierResponse | None
    points_to_next_tier: int | None
    min_redeem_points: int
    max_redeem_percent: Decimal
    redemption_value_per_point: Decimal
    points_expiry_days: int
    recent_entries: list[LoyaltyLedgerEntryResponse]


class AdminAdjustmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: uuid.UUID
    points: int = Field(ge=-1_000_000, le=1_000_000)
    reason: str = Field(min_length=3, max_length=300)
    idempotency_key: str = Field(min_length=8, max_length=128)


class RewardCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    reward_type: RewardType
    value: Decimal = Field(default=Decimal("0"), ge=0, max_digits=10, decimal_places=3)
    points_cost: int = Field(gt=0, le=10_000_000)
    min_order_subtotal: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=10, decimal_places=3
    )
    is_active: bool = True


class RewardResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID | None
    name: str
    description: str | None
    reward_type: RewardType
    value: Decimal
    points_cost: int
    min_order_subtotal: Decimal
    is_active: bool


class ReferralCodeResponse(BaseModel):
    code: str
    is_active: bool
    invited_count: int
    rewarded_count: int


class ReferralResponse(BaseModel):
    id: uuid.UUID
    status: ReferralStatus
    referred_customer_label: str
    referrer_reward_points: int
    referred_reward_points: int
    created_at: datetime
    qualified_at: datetime | None
    rewarded_at: datetime | None


class ReferralAttributeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=6, max_length=16)


class LoyaltyReviewCaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    order_id: uuid.UUID
    customer_id: uuid.UUID
    status: LoyaltyReviewCaseStatus
    original_reason: str
    evidence: dict[str, Any]
    opened_by_user_id: uuid.UUID | None
    created_at: datetime


class LoyaltyReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: LoyaltyReviewDecisionType
    reason: str = Field(min_length=3, max_length=500)
    evidence: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=8, max_length=160)


class LoyaltyReviewDecisionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    case_id: uuid.UUID
    order_id: uuid.UUID
    customer_id: uuid.UUID
    decision: LoyaltyReviewDecisionType
    reason: str
    evidence: dict[str, Any]
    actor_user_id: uuid.UUID
    event_id: uuid.UUID | None
    reversal_entry_id: uuid.UUID | None
    created_at: datetime
