"""Request schemas for the financial API.

All monetary inputs are Decimals with JOD's three minor-unit digits. Floats are
rejected before validation so a binary approximation can never enter the
ledger. Business-policy fields are required: the server never invents a
commission rate, refund treatment, discount bearer or COD variance policy.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.services.money import decimal_value


def _money(value: object) -> Decimal:
    return decimal_value(value, label="amount")


Money = Annotated[
    Decimal,
    BeforeValidator(_money),
    Field(gt=0, max_digits=18, decimal_places=3),
]
NonNegativeMoney = Annotated[
    Decimal,
    BeforeValidator(_money),
    Field(ge=0, max_digits=18, decimal_places=3),
]
Rate = Annotated[
    Decimal,
    BeforeValidator(_money),
    Field(ge=0, le=1, max_digits=9, decimal_places=6),
]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PostingRequest(_Request):
    account: str = Field(min_length=2, max_length=64)
    side: Literal["debit", "credit"]
    amount: Money
    memo: str | None = Field(default=None, max_length=200)


class JournalPostRequest(_Request):
    reference: str = Field(min_length=1, max_length=128)
    postings: list[PostingRequest] = Field(min_length=2, max_length=50)
    idempotency_key: str = Field(min_length=1, max_length=200)
    source_type: str = Field(min_length=1, max_length=40)
    source_id: str | None = Field(default=None, max_length=80)
    occurred_at: datetime | None = None
    reason: str | None = Field(default=None, max_length=512)


class JournalReverseRequest(_Request):
    idempotency_key: str = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=512)
    postings: list[PostingRequest] | None = Field(default=None, max_length=50)


class ChartAccountRequest(_Request):
    code: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    account_type: Literal["asset", "liability", "equity", "revenue", "expense"]
    currency: str = Field(default="JOD", pattern=r"^JOD$")


class PeriodCreateRequest(_Request):
    name: str = Field(min_length=1, max_length=64)
    starts_at: datetime
    ends_at: datetime


class PaymentIntentRequest(_Request):
    order_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=200)
    amount: Money | None = None
    method: Literal["online", "cod"] = "online"
    provider_code: str | None = Field(default=None, max_length=40)
    metadata: dict[str, str] = Field(default_factory=dict)


class CustomerPaymentStartRequest(_Request):
    """Customer-facing request to start a Visa or COD payment for their order."""

    order_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=200)
    method: Literal["visa", "cod"] = "visa"


class ProviderReferenceRequest(_Request):
    provider_reference: str = Field(min_length=1, max_length=160)


class FailureRequest(_Request):
    failure_code: str = Field(min_length=1, max_length=80)


class ReconcilePaymentRequest(_Request):
    provider_status: str = Field(min_length=1, max_length=40)
    provider_reference: str = Field(min_length=1, max_length=160)


class RefundRequest(_Request):
    payment_intent_id: uuid.UUID
    amount: Money
    reason: str = Field(min_length=1, max_length=512)
    commission_policy: Literal["reverse", "keep"]
    idempotency_key: str = Field(min_length=1, max_length=200)


class RefundProcessRequest(_Request):
    provider_reference: str | None = Field(default=None, max_length=160)
    failure_code: str | None = Field(default=None, max_length=80)


class RefundResolutionRequest(_Request):
    """Operator-supplied PayTabs transaction reference used only for querying."""

    provider_reference: str = Field(min_length=1, max_length=160)


class ChargebackRequest(_Request):
    payment_intent_id: uuid.UUID
    provider_case_id: str = Field(min_length=1, max_length=160)
    amount: Money
    reason: str = Field(min_length=1, max_length=512)


class CommissionRuleRequest(_Request):
    basis: Literal["order_total", "item_subtotal"]
    rate: Rate
    note: str = Field(min_length=1, max_length=512)
    store_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    effective_from: datetime | None = None
    effective_to: datetime | None = None


class CommissionAccrualRequest(_Request):
    gross_amount: Money | None = None
    occurred_at: datetime | None = None
    rule_id: uuid.UUID | None = None


class SettlementRequest(_Request):
    store_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    idempotency_key: str = Field(min_length=1, max_length=200)


class SettlementPayoutRequest(_Request):
    payout_reference: str = Field(min_length=1, max_length=160)


class SettlementFailureRequest(_Request):
    failure_reason: str = Field(min_length=1, max_length=512)


class CodCollectionRequest(_Request):
    order_id: uuid.UUID
    courier_id: uuid.UUID
    collected_amount: NonNegativeMoney
    collected_at: datetime


class CashHandoverRequest(_Request):
    courier_id: uuid.UUID
    collection_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    handed_amount: NonNegativeMoney
    handed_at: datetime
    idempotency_key: str = Field(min_length=1, max_length=200)


class CodReconciliationRequest(_Request):
    courier_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    variance_policy: Literal["post_on_approval", "investigate_only"]
    notes: str | None = Field(default=None, max_length=512)
    idempotency_key: str = Field(min_length=1, max_length=200)


class CodDecisionRequest(_Request):
    reason: str = Field(min_length=1, max_length=512)


class CourierEarningRequest(_Request):
    courier_id: uuid.UUID
    delivery_ref: str = Field(min_length=1, max_length=120)
    fee_total: Money
    courier_share: NonNegativeMoney
    incentive: NonNegativeMoney = Decimal("0")
    deduction: NonNegativeMoney = Decimal("0")
    order_id: uuid.UUID | None = None
    occurred_at: datetime | None = None


class CourierPayoutRequest(_Request):
    courier_id: uuid.UUID
    earning_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class DiscountAllocationRequest(_Request):
    order_id: uuid.UUID
    source_type: str = Field(min_length=1, max_length=24)
    source_id: str = Field(min_length=1, max_length=120)
    amount: Money
    borne_by: Literal["customer", "restaurant", "platform"]


class IncomeExpenseRequest(_Request):
    kind: Literal["revenue", "expense"]
    category: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=512)
    amount: Money
    funding: Literal["cash", "payable", "receivable"]
    occurred_at: datetime
    account_code: str = Field(min_length=2, max_length=64)
    reference: str | None = Field(default=None, max_length=160)
    attachment_ref: str | None = Field(default=None, max_length=512)
    idempotency_key: str = Field(min_length=1, max_length=200)


class ReverseRequest(_Request):
    reason: str = Field(min_length=1, max_length=512)


class ReportQueryFilters(_Request):
    start: datetime | None = None
    end: datetime | None = None
