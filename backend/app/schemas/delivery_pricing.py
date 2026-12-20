from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PolicyStatus = Literal["draft", "active", "paused", "archived"]
FuelType = Literal["diesel", "gasoline_95", "gasoline_90"]


class DeliveryPricingPolicyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    branch_id: uuid.UUID | None = None
    currency: str = Field(default="JOD", pattern=r"^[A-Z]{3}$")
    base_fee: Decimal = Field(ge=0, max_digits=10, decimal_places=3)
    included_distance_m: int = Field(default=0, ge=0, le=150_000)
    per_km_fee: Decimal = Field(ge=0, max_digits=10, decimal_places=3)
    min_fee: Decimal = Field(
        default=Decimal("0"), ge=0, max_digits=10, decimal_places=3
    )
    max_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=3)
    free_delivery_threshold: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    fuel_reference_price_per_litre: Decimal | None = Field(
        default=None, gt=0, max_digits=9, decimal_places=4
    )
    fuel_surcharge_per_km: Decimal | None = Field(
        default=None, ge=0, max_digits=9, decimal_places=4
    )
    fuel_surcharge_cap: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    activate: bool = True

    @model_validator(mode="after")
    def validate_policy(self) -> DeliveryPricingPolicyCreateRequest:
        if self.max_fee is not None and self.max_fee < self.min_fee:
            raise ValueError("max_fee must be at least min_fee.")
        if (
            self.fuel_surcharge_per_km is not None
            and self.fuel_reference_price_per_litre is None
        ):
            raise ValueError("A fuel surcharge requires a reference fuel price.")
        if self.effective_from and self.effective_to:
            if self.effective_to <= self.effective_from:
                raise ValueError("effective_to must be after effective_from.")
        return self


class DeliveryPricingPolicyUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    base_fee: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    included_distance_m: int | None = Field(default=None, ge=0, le=150_000)
    per_km_fee: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    min_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=3)
    max_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=3)
    free_delivery_threshold: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    fuel_reference_price_per_litre: Decimal | None = Field(
        default=None, gt=0, max_digits=9, decimal_places=4
    )
    fuel_surcharge_per_km: Decimal | None = Field(
        default=None, ge=0, max_digits=9, decimal_places=4
    )
    fuel_surcharge_cap: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=3
    )
    effective_from: datetime | None = None
    effective_to: datetime | None = None


class DeliveryPricingPolicyResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    name: str
    currency: str
    base_fee: Decimal
    included_distance_m: int
    per_km_fee: Decimal
    min_fee: Decimal
    max_fee: Decimal | None
    free_delivery_threshold: Decimal | None
    fuel_reference_price_per_litre: Decimal | None
    fuel_surcharge_per_km: Decimal | None
    fuel_surcharge_cap: Decimal | None
    status: PolicyStatus
    effective_from: datetime | None
    effective_to: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class DeliveryPricingPolicyStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["paused", "active", "archived"]
    reason: str | None = Field(default=None, max_length=300)


class DeliveryZoneCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    boundary: dict[str, Any]
    fee_multiplier: Decimal = Field(
        default=Decimal("1"), gt=0, max_digits=5, decimal_places=3
    )
    min_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=3)
    max_fee: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=3)
    is_active: bool = True

    @model_validator(mode="after")
    def validate_zone(self) -> DeliveryZoneCreateRequest:
        if self.boundary.get("type") not in {"Polygon", "MultiPolygon"}:
            raise ValueError("A zone boundary must be a GeoJSON Polygon.")
        if self.boundary.get("coordinates") is None:
            raise ValueError("A zone boundary requires coordinates.")
        if self.max_fee is not None and self.min_fee is not None:
            if self.max_fee < self.min_fee:
                raise ValueError("max_fee must be at least min_fee.")
        return self


class DeliveryZoneResponse(BaseModel):
    id: uuid.UUID
    branch_id: uuid.UUID
    name: str
    boundary: dict[str, Any]
    fee_multiplier: Decimal
    min_fee: Decimal | None
    max_fee: Decimal | None
    is_active: bool
    created_at: datetime


class FuelPriceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fuel_type: FuelType = "diesel"
    price_per_litre: Decimal = Field(gt=0, max_digits=9, decimal_places=4)
    effective_from: datetime | None = None
    reason: str = Field(min_length=3, max_length=300)


class FuelPriceResponse(BaseModel):
    id: uuid.UUID
    fuel_type: FuelType
    price_per_litre: Decimal
    previous_price_per_litre: Decimal | None
    effective_from: datetime
    reason: str
    created_at: datetime


class DeliveryQuoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    branch_id: uuid.UUID
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    subtotal: Decimal = Field(ge=0, max_digits=10, decimal_places=3)


class DeliveryQuoteResponse(BaseModel):
    branch_id: uuid.UUID
    currency: str
    distance_m: int
    delivery_fee: Decimal
    delivery_fee_before_promotions: Decimal
    free_delivery_applied: bool
    distance_basis: str
    zone_name: str | None
    breakdown: dict[str, Any]
