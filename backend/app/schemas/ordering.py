"""API contracts for payments, couriers, deliveries and tracking."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DeliveryStatus = Literal[
    "awaiting_courier",
    "assigned",
    "heading_to_restaurant",
    "picked_up",
    "heading_to_customer",
    "delivered",
    "failed",
    "cancelled",
]


class PaymentAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    order_id: uuid.UUID
    provider: str
    provider_reference: str | None
    status: str
    amount: Decimal
    currency: str
    checkout_url: str | None
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime
    paid_at: datetime | None


class CourierResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    store_id: uuid.UUID
    display_name: str
    phone_e164: str | None
    is_active: bool


class CourierCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone_e164: str = Field(pattern=r"^\+[1-9][0-9]{7,14}$")
    display_name: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def normalize(self) -> CourierCreateRequest:
        self.display_name = self.display_name.strip()
        if not self.display_name:
            raise ValueError("A courier display name is required.")
        return self


class DeliveryAssignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    courier_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=300)


class DeliveryReasonRequest(BaseModel):
    """An optional free-text reason, used by dispatch and offer decisions."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


class DeliveryStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: DeliveryStatus
    version: int | None = Field(default=None, ge=1)
    reason: str | None = Field(default=None, max_length=300)


class CourierLocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_id: uuid.UUID
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100000)
    recorded_at: datetime | None = None


class DeliveryLocationResponse(BaseModel):
    latitude: Decimal
    longitude: Decimal
    recorded_at: datetime
    accuracy_m: Decimal | None = None


class DeliveryResponse(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    status: DeliveryStatus
    version: int
    courier: CourierResponse | None
    location: DeliveryLocationResponse | None
    location_is_stale: bool
    assigned_at: datetime | None
    picked_up_at: datetime | None
    delivered_at: datetime | None
    failed_at: datetime | None
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime


class CourierDeliveryResponse(DeliveryResponse):
    order_status: str
    store_id: uuid.UUID
    branch_id: uuid.UUID
    total: Decimal
    currency: str
    delivery_address: str
    customer_note: str | None


class TrackingCourierResponse(BaseModel):
    """The deliberately minimal courier view exposed to a customer."""

    display_name: str
    phone_e164: str | None


class DeliveryProofRequest(BaseModel):
    """Proof of delivery, captured by the assigned courier.

    The photo and signature travel as base64 in JSON so the endpoint needs no
    multipart parser and no extra dependency. Storage stays private: the bytes
    are written under a server-side directory and only metadata is returned.
    """

    model_config = ConfigDict(extra="forbid")

    recipient_name: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=300)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    photo_base64: str | None = Field(default=None, max_length=7_000_000)
    photo_media_type: Literal["image/jpeg", "image/png", "image/webp"] | None = (
        None
    )
    signature_base64: str | None = Field(default=None, max_length=1_000_000)

    @model_validator(mode="after")
    def normalize(self) -> DeliveryProofRequest:
        if self.recipient_name is not None:
            self.recipient_name = self.recipient_name.strip() or None
        if self.note is not None:
            self.note = self.note.strip() or None
        if self.photo_base64 is not None and self.photo_media_type is None:
            raise ValueError(
                "photo_media_type is required when a photo is attached."
            )
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError(
                "latitude and longitude must be provided together."
            )
        return self


class DeliveryProofResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery_id: uuid.UUID
    courier_id: uuid.UUID
    recipient_name: str | None
    note: str | None
    has_photo: bool
    photo_sha256: str | None
    signature_sha256: str | None
    latitude: float | None
    longitude: float | None
    captured_at: datetime


class TrackingResponse(BaseModel):
    order_id: uuid.UUID
    order_status: str
    delivery_status: DeliveryStatus | None
    courier: TrackingCourierResponse | None
    location: DeliveryLocationResponse | None
    location_is_stale: bool
    updated_at: datetime | None
