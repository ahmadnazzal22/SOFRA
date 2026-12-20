from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.delivery_exceptions import (
    DeliveryFailureSummary,
    DeliveryGpsExceptionSummary,
    DeliveryLocationExceptionSummary,
    DeliveryProximitySummary,
)

DeliveryState = Literal[
    "assigned", "picked_up", "delivered", "cancelled", "delivery_failed"
]


class CourierAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    courier_id: uuid.UUID


class CourierLocationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0, le=100_000)
    recorded_at: datetime | None = None

    @model_validator(mode="after")
    def validate_coordinates(self) -> CourierLocationRequest:
        if self.latitude == 0 and self.longitude == 0:
            raise ValueError("A (0, 0) location is not a valid GPS fix.")
        return self


class DeliveryCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)
    # Optional link to an already recorded out-of-address exception. The server
    # validates ownership; completing is never blocked by a missing one.
    location_exception_id: uuid.UUID | None = None
    # Proof of delivery captured by the courier at hand-over. The server does
    # not store the raw artifact (photo/signature bytes) here; only the type
    # and an opaque reference (OTP code, image id, signature id) are recorded
    # so the audit trail can be reconciled later. ``none``/omitted means no
    # proof was captured (allowed for test orders).
    proof_type: Literal["none", "otp", "signature", "photo"] = "none"
    proof_reference: str | None = Field(default=None, max_length=200)


class CourierSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    phone_e164: str


class DeliveryLocation(BaseModel):
    latitude: Decimal
    longitude: Decimal
    accuracy_m: Decimal | None
    recorded_at: datetime


class DeliveryPing(BaseModel):
    latitude: Decimal
    longitude: Decimal
    accuracy_m: Decimal | None
    segment_distance_m: int
    cumulative_distance_m: int
    recorded_at: datetime


class DeliveryTrackingResponse(BaseModel):
    order_id: uuid.UUID
    order_status: str
    state: DeliveryState
    courier: CourierSummary
    assigned_at: datetime
    accepted_at: datetime | None = None
    picked_up_at: datetime | None = None
    delivered_at: datetime | None = None
    latest_location: DeliveryLocation | None = None
    cumulative_distance_m: int = 0
    ping_count: int = 0
    pings: list[DeliveryPing] = Field(default_factory=list)
    # Destination and collectable amount: without them the assigned courier
    # cannot complete the trip or collect cash. Only viewers already authorised
    # for this delivery receive these fields.
    delivery_address: str | None = None
    delivery_latitude: Decimal | None = None
    delivery_longitude: Decimal | None = None
    branch_latitude: Decimal | None = None
    branch_longitude: Decimal | None = None
    branch_name: str | None = None
    total: Decimal | None = None
    currency: str | None = None
    item_count: int | None = None
    # Server-computed live trip figures. `remaining_distance_m` is the
    # great-circle distance from the latest accepted courier fix to the delivery
    # address; `estimated_minutes_remaining` is extrapolated from the courier's
    # observed speed and is None until there is enough recorded movement.
    # `eta_basis` always states which case applied.
    remaining_distance_m: int | None = None
    estimated_minutes_remaining: int | None = None
    eta_basis: str | None = None
    # Delivery outcome and administrative state. All four are additive and
    # optional, so an existing client ignores them safely.
    failure: DeliveryFailureSummary | None = None
    proximity: DeliveryProximitySummary | None = None
    location_exception: DeliveryLocationExceptionSummary | None = None
    gps_exception: DeliveryGpsExceptionSummary | None = None
    # True only when the answer came from a recorded Idempotency-Key instead of
    # a new transition.
    idempotent_replay: bool = False
