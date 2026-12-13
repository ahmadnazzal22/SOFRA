from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.catalog import BranchResponse
from app.schemas.orders import OrderCreateRequest, OrderResponse
from app.schemas.promotions import CustomerPromotionResponse


class AssistantConversationMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def normalize_content(self) -> AssistantConversationMessage:
        self.content = self.content.strip()
        if not self.content:
            raise ValueError("Conversation history messages cannot be empty.")
        return self


class AssistantChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    history: list[AssistantConversationMessage] = Field(
        default_factory=list,
        max_length=8,
    )

    @model_validator(mode="after")
    def normalize_message(self) -> AssistantChatRequest:
        self.message = self.message.strip()
        if not self.message:
            raise ValueError("A message is required.")
        if self.history:
            if len(self.history) % 2:
                raise ValueError(
                    "Conversation history must end with an assistant message."
                )
            for index, entry in enumerate(self.history):
                expected_role = "user" if index % 2 == 0 else "assistant"
                if entry.role != expected_role:
                    raise ValueError("Conversation history roles must alternate.")
            if sum(len(entry.content) for entry in self.history) > 8000:
                raise ValueError("Conversation history exceeds the size limit.")
        return self


class AssistantChatResponse(BaseModel):
    answer: str
    tools_used: list[str]
    provider: str | None = None
    model: str | None = None
    # "model" means the words came from the local model. "policy" means the
    # runtime wrote or replaced them from catalog data, a clarification or a
    # safety rule. The UI must not label policy text as model output.
    answer_source: Literal["model", "policy"] = "model"


class SearchCatalogToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, max_length=160)
    city: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    browse: bool = False
    max_price: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=3,
    )
    price_currency: str = Field(default="JOD", pattern=r"^[A-Z]{3}$")
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    radius_m: int = Field(default=10000, ge=100, le=50000)
    # The customer conversation asks for up to 12 dishes per search; capping the
    # tool at 5 rejected every real UI request with a 422.
    limit: int = Field(default=5, ge=1, le=12)

    @model_validator(mode="after")
    def validate_search(self) -> SearchCatalogToolInput:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be provided together.")
        if not (self.query or "").strip() and self.latitude is None and not self.browse:
            raise ValueError(
                "A query, location, or explicit catalog browse is required."
            )
        return self


class SearchRestaurantsToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=50, ge=1, le=100)


class SearchRestaurantsToolOutput(BaseModel):
    results: list[BranchResponse]


class ListBranchPromotionsToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branch_id: uuid.UUID


class ListBranchPromotionsToolOutput(BaseModel):
    promotions: list[CustomerPromotionResponse]


class GetLoyaltyAccountToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckDeliveryToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branch_id: uuid.UUID
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class CheckDeliveryToolOutput(BaseModel):
    branch_id: uuid.UUID
    distance_m: float
    delivery_fee: Decimal
    currency: str
    is_test_data: bool
    fee_source: str


class CreateOrderToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: OrderCreateRequest
    idempotency_key: str = Field(min_length=1, max_length=128)


class TrackOrderToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: uuid.UUID


class StartVisaPaymentToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=128)


class ListCustomerOrdersToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offset: int = Field(default=0, ge=0, le=10000)
    limit: int = Field(default=20, ge=1, le=50)


class ListCustomerOrdersToolOutput(BaseModel):
    orders: list[OrderResponse]


class CheckPaymentStatusToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_intent_id: uuid.UUID


class VisaPaymentStartResult(BaseModel):
    payment_intent_id: str
    order_id: str
    amount: str
    currency: str
    status: str
    checkout_url: str | None = None
    provider_reference: str | None = None


class PaymentStatusResult(BaseModel):
    payment_intent_id: str
    order_id: str
    amount: str
    currency: str
    method: str
    status: str
    provider_code: str | None = None
    order_payment_status: str
    checkout_url: str | None = None
