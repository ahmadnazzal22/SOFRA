from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.catalog import BranchResponse
from app.schemas.orders import OrderCreateRequest, OrderQuoteResponse


class AssistantConversationMessage(BaseModel):
    """Internal bounded transcript entry; not accepted from a client request."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def normalize_content(self) -> AssistantConversationMessage:
        self.content = self.content.strip()
        if not self.content:
            raise ValueError("Conversation history messages cannot be empty.")
        return self


class AssistantConversationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    locale: str = Field(
        default="ar-JO",
        min_length=2,
        max_length=16,
        pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$",
    )


class AssistantChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    conversation_id: uuid.UUID | None = None
    locale: str = Field(
        default="ar-JO",
        min_length=2,
        max_length=16,
        pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?$",
    )

    @model_validator(mode="after")
    def normalize_message(self) -> AssistantChatRequest:
        self.message = self.message.strip()
        if not self.message:
            raise ValueError("A message is required.")
        return self


class AssistantChatResponse(BaseModel):
    answer: str
    tools_used: list[str]
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    conversation_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    trace_id: str | None = None


class AssistantMessageResponse(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant", "tool", "system"]
    text: str
    blocks: list[dict[str, Any]] | None = None
    tool_name: str | None = None
    tool_status: str | None = None
    trace_id: str | None = None
    created_at: datetime
    redacted_at: datetime | None = None


class AssistantConversationResponse(BaseModel):
    id: uuid.UUID
    status: str
    locale: str
    summary: str | None = None
    state: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    last_message_at: datetime
    retention_expires_at: datetime


class AssistantConversationDetailResponse(AssistantConversationResponse):
    messages: list[AssistantMessageResponse]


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
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def validate_search(self) -> SearchCatalogToolInput:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be provided together.")
        if (
            not (self.query or "").strip()
            and self.latitude is None
            and not self.browse
        ):
            raise ValueError(
                "A query, location, or explicit catalog browse is required."
            )
        return self


class SearchRestaurantsToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    city: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    open_now: bool = False
    limit: int = Field(default=50, ge=1, le=100)


class SearchRestaurantsToolOutput(BaseModel):
    results: list[BranchResponse]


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


class TrackOrderToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: uuid.UUID


class AssistantOrderQuoteRequest(OrderCreateRequest):
    conversation_id: uuid.UUID | None = None


class AssistantOrderQuoteResponse(BaseModel):
    quote: OrderQuoteResponse
    confirmation_token: str
    expires_at: datetime
    conversation_id: uuid.UUID | None = None


class AssistantOrderConfirmRequest(OrderCreateRequest):
    confirmation_token: str = Field(min_length=32, max_length=256)
    conversation_id: uuid.UUID | None = None
