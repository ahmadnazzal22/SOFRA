"""Request/response contracts for courier offers, availability and COD."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.finance import Money

AvailabilityStatus = Literal["online", "offline"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AvailabilityUpdateRequest(_Request):
    status: AvailabilityStatus


class WalletSnapshot(BaseModel):
    balance: Decimal
    currency: str = "JOD"
    # Owner-approved ceiling and release threshold are exposed so a client never
    # hard-codes them. The ceiling/release values use two decimals; the balance
    # itself follows JOD's three-decimal money scale.
    limit: Decimal
    release_threshold: Decimal


class AvailabilityResponse(BaseModel):
    status: AvailabilityStatus
    receiving_offers: bool
    wallet: WalletSnapshot
    wallet_blocked: bool
    blocked_reasons: list[str] = Field(default_factory=list)


class CourierOfferResponse(BaseModel):
    """What a courier may see before accepting.

    Deliberately excludes customer identity, phone, payment details and order
    history: an offer only needs enough data to decide whether to take the trip.
    """

    id: uuid.UUID
    order_id: uuid.UUID
    order_status: str
    status: str
    total: Decimal
    currency: str
    item_count: int
    delivery_address: str
    delivery_latitude: Decimal
    delivery_longitude: Decimal
    payment_method: str | None = None
    created_at: datetime
    expires_at: datetime | None = None


class CourierOfferRejectResponse(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    status: str
    responded_at: datetime | None = None
    redistributed: bool = False
    redistributed_courier_id: uuid.UUID | None = None


class CodCollectionRequest(_Request):
    order_id: uuid.UUID
    amount: Money
    collected_at: datetime | None = None


class CodCollectionResponse(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    courier_id: uuid.UUID
    expected_amount: Decimal
    collected_amount: Decimal
    currency: str
    status: str
    collected_at: datetime
    wallet_balance: Decimal
    wallet_blocked: bool
    idempotent_replay: bool = False


class WalletTransaction(BaseModel):
    kind: Literal["cod_collection", "cash_settlement"]
    id: uuid.UUID
    order_id: uuid.UUID | None = None
    # ``collected`` increases the cash the courier holds; ``settled`` reduces it
    # only after an authorized confirmation.
    direction: Literal["collected", "settled"]
    amount: Decimal
    currency: str
    status: str
    occurred_at: datetime
    reference: str | None = None


class WalletResponse(BaseModel):
    balance: Decimal
    currency: str = "JOD"
    limit: Decimal
    release_threshold: Decimal
    blocked: bool
    wallet_blocked_at: datetime | None = None
    transactions: list[WalletTransaction] = Field(default_factory=list)


class CashSettlementCreateRequest(_Request):
    amount: Money
    transfer_reference: str | None = Field(default=None, max_length=160)
    note: str | None = Field(default=None, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=200)


class CashSettlementDecisionRequest(_Request):
    reason: str | None = Field(default=None, max_length=500)


class CodDestinationCreateRequest(_Request):
    label: str = Field(min_length=1, max_length=120)
    # Opaque operator-supplied handle. The application never seeds or invents a
    # beneficiary account; private details stay in secure configuration.
    destination_ref: str = Field(min_length=1, max_length=200)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CodDestinationResponse(BaseModel):
    id: uuid.UUID
    version: int
    label: str
    destination_ref: str
    status: str
    created_by_user_id: uuid.UUID
    created_at: datetime
    activated_at: datetime | None = None
    retired_at: datetime | None = None


class CashSettlementResponse(BaseModel):
    id: uuid.UUID
    courier_id: uuid.UUID
    amount: Decimal
    currency: str
    status: str
    transfer_reference: str | None = None
    note: str | None = None
    created_at: datetime
    confirmed_at: datetime | None = None
    confirmed_by_user_id: uuid.UUID | None = None
    rejected_at: datetime | None = None
    rejection_reason: str | None = None
    destination_version_id: uuid.UUID | None = None
    destination_snapshot: dict[str, Any] | None = None
    wallet_balance: Decimal | None = None
    wallet_blocked: bool | None = None
    idempotent_replay: bool = False
