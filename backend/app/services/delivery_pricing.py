"""Pure distance-based delivery fee calculation.

The formula is configuration, never code: a policy row supplies the base fee,
included distance, per-kilometre fee, clamps and optional fuel reference. This
module only turns those numbers into an auditable breakdown.

Distance basis
--------------
The fee is computed from a distance supplied by the *server-side* geographic
layer. SOFRA currently has no approved routing provider, so the distance is the
PostGIS great-circle distance ("straight line"), not a road route. The breakdown
records ``distance_basis`` so an order can always be explained.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.services.money import (
    MoneyError,
    clamp_money,
    decimal_value,
    quantize_money,
    zero_money,
)

#: Refuse absurd inputs rather than producing an absurd fee.
MAX_DELIVERY_DISTANCE_M = 150_000
DISTANCE_BASIS_STRAIGHT_LINE = "straight_line"


class DeliveryPricingError(ValueError):
    """Raised when delivery pricing cannot be computed safely."""


@dataclass(frozen=True)
class DeliveryPricingPolicy:
    """A versioned pricing configuration (snapshotted onto each order)."""

    id: uuid.UUID
    name: str
    currency: str
    base_fee: Decimal
    included_distance_m: int
    per_km_fee: Decimal
    min_fee: Decimal
    max_fee: Decimal | None = None
    free_delivery_threshold: Decimal | None = None
    fuel_reference_price_per_litre: Decimal | None = None
    fuel_surcharge_per_km: Decimal | None = None
    fuel_surcharge_cap: Decimal | None = None
    store_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        if self.base_fee < 0 or self.per_km_fee < 0 or self.min_fee < 0:
            raise DeliveryPricingError("Delivery fees must not be negative.")
        if self.included_distance_m < 0:
            raise DeliveryPricingError("included_distance_m must not be negative.")
        if self.max_fee is not None and self.max_fee < self.min_fee:
            raise DeliveryPricingError("max_fee must be at least min_fee.")
        if (
            self.free_delivery_threshold is not None
            and self.free_delivery_threshold < 0
        ):
            raise DeliveryPricingError("free_delivery_threshold must not be negative.")
        if self.fuel_surcharge_per_km is not None and self.fuel_surcharge_per_km < 0:
            raise DeliveryPricingError("fuel_surcharge_per_km must not be negative.")
        if (
            self.fuel_surcharge_per_km is not None
            and self.fuel_reference_price_per_litre is None
        ):
            raise DeliveryPricingError(
                "A fuel surcharge requires a reference fuel price."
            )


@dataclass(frozen=True)
class DeliveryZoneTerms:
    id: uuid.UUID
    name: str
    fee_multiplier: Decimal = Decimal("1")
    min_fee: Decimal | None = None
    max_fee: Decimal | None = None

    def __post_init__(self) -> None:
        if self.fee_multiplier <= 0:
            raise DeliveryPricingError("A zone fee multiplier must be positive.")
        if self.max_fee is not None and self.min_fee is not None:
            if self.max_fee < self.min_fee:
                raise DeliveryPricingError("Zone max_fee must be at least min_fee.")


@dataclass(frozen=True)
class FuelPriceState:
    record_id: uuid.UUID | None
    price_per_litre: Decimal
    effective_from: datetime | None = None

    def __post_init__(self) -> None:
        if self.price_per_litre <= 0:
            raise DeliveryPricingError("A fuel price must be positive.")


@dataclass(frozen=True)
class DeliveryFeeBreakdown:
    currency: str
    policy_id: uuid.UUID
    policy_name: str
    distance_m: int
    distance_km: Decimal
    distance_basis: str
    base_fee: Decimal
    included_distance_m: int
    chargeable_distance_m: int
    per_km_fee: Decimal
    distance_charge: Decimal
    fuel_adjustment: Decimal
    zone_id: uuid.UUID | None
    zone_multiplier: Decimal
    zone_adjustment: Decimal
    subtotal_before_clamp: Decimal
    min_fee: Decimal
    max_fee: Decimal | None
    total_fee: Decimal
    free_delivery_applied: bool
    clamped: bool
    applied_rule: str
    notes: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        """A JSON-safe snapshot for the order and the pricing audit log."""
        return {
            "currency": self.currency,
            "policy_id": str(self.policy_id),
            "policy_name": self.policy_name,
            "distance_m": self.distance_m,
            "distance_km": str(self.distance_km),
            "distance_basis": self.distance_basis,
            "base_fee": str(self.base_fee),
            "included_distance_m": self.included_distance_m,
            "chargeable_distance_m": self.chargeable_distance_m,
            "per_km_fee": str(self.per_km_fee),
            "distance_charge": str(self.distance_charge),
            "fuel_adjustment": str(self.fuel_adjustment),
            "zone_id": str(self.zone_id) if self.zone_id else None,
            "zone_multiplier": str(self.zone_multiplier),
            "zone_adjustment": str(self.zone_adjustment),
            "subtotal_before_clamp": str(self.subtotal_before_clamp),
            "min_fee": str(self.min_fee),
            "max_fee": str(self.max_fee) if self.max_fee is not None else None,
            "total_fee": str(self.total_fee),
            "free_delivery_applied": self.free_delivery_applied,
            "clamped": self.clamped,
            "applied_rule": self.applied_rule,
            "notes": list(self.notes),
        }


def _distance_km(distance_m: int) -> Decimal:
    if isinstance(distance_m, bool) or not isinstance(distance_m, int):
        raise DeliveryPricingError("distance_m must be an integer number of metres.")
    if distance_m < 0:
        raise DeliveryPricingError("distance_m must not be negative.")
    if distance_m > MAX_DELIVERY_DISTANCE_M:
        raise DeliveryPricingError(
            f"distance_m exceeds the supported maximum ({MAX_DELIVERY_DISTANCE_M} m)."
        )
    return Decimal(distance_m) / Decimal(1000)


def calculate_delivery_fee(
    *,
    policy: DeliveryPricingPolicy,
    distance_m: int,
    subtotal: Decimal | int | str,
    fuel: FuelPriceState | None = None,
    zone: DeliveryZoneTerms | None = None,
) -> DeliveryFeeBreakdown:
    """Compute the delivery fee and its full explanation.

    Steps, in order:

    1. charge for every metre beyond ``included_distance_m`` at ``per_km_fee``;
    2. add a fuel adjustment when a surcharge and a current fuel price above the
       policy reference are configured (proportional, capped);
    3. apply the delivery zone multiplier, if the address is inside a zone;
    4. apply the policy's free-delivery threshold;
    5. clamp to the effective minimum/maximum fee.
    """
    currency = policy.currency
    try:
        order_subtotal = quantize_money(subtotal, currency, label="subtotal")
    except MoneyError as exc:
        raise DeliveryPricingError(str(exc)) from exc
    if order_subtotal < 0:
        raise DeliveryPricingError("subtotal must not be negative.")

    distance_km = _distance_km(distance_m)
    included_m = policy.included_distance_m
    chargeable_m = max(0, distance_m - included_m)
    chargeable_km = Decimal(chargeable_m) / Decimal(1000)

    base_fee = quantize_money(policy.base_fee, currency)
    per_km_fee = quantize_money(policy.per_km_fee, currency)
    distance_charge = quantize_money(chargeable_km * per_km_fee, currency)

    notes: list[str] = []
    fuel_adjustment = zero_money(currency)
    if (
        policy.fuel_surcharge_per_km is not None
        and policy.fuel_reference_price_per_litre is not None
        and fuel is not None
    ):
        reference = decimal_value(
            policy.fuel_reference_price_per_litre, label="fuel reference"
        )
        current = decimal_value(fuel.price_per_litre, label="fuel price")
        if reference <= 0:
            raise DeliveryPricingError("The fuel reference price must be positive.")
        if current > reference:
            surcharge = decimal_value(
                policy.fuel_surcharge_per_km, label="fuel surcharge"
            )
            delta_ratio = (current - reference) / reference
            fuel_adjustment = quantize_money(
                chargeable_km * surcharge * delta_ratio, currency
            )
            if policy.fuel_surcharge_cap is not None:
                cap = quantize_money(policy.fuel_surcharge_cap, currency)
                if fuel_adjustment > cap:
                    fuel_adjustment = cap
                    notes.append("Fuel adjustment capped by policy.")
        elif current < reference:
            notes.append(
                "Fuel price is below the policy reference; no fuel adjustment."
            )
        else:
            notes.append("Fuel price is at the policy reference; no adjustment.")
    elif policy.fuel_surcharge_per_km is not None:
        notes.append("No current fuel price is configured; no fuel adjustment.")

    zone_multiplier = Decimal("1")
    zone_adjustment = zero_money(currency)
    if zone is not None:
        zone_multiplier = decimal_value(zone.fee_multiplier, label="zone multiplier")
        untaxed_zone_total = quantize_money(
            base_fee + distance_charge + fuel_adjustment, currency
        )
        zone_multiplier = zone_multiplier.quantize(Decimal("0.001"))
        zone_adjustment = quantize_money(
            untaxed_zone_total * (zone_multiplier - Decimal("1")), currency
        )

    before_free_delivery = quantize_money(
        base_fee + distance_charge + fuel_adjustment + zone_adjustment, currency
    )
    free_applied = False
    if policy.free_delivery_threshold is not None and order_subtotal >= quantize_money(
        policy.free_delivery_threshold, currency
    ):
        free_applied = True
        notes.append("Free delivery applied by the policy threshold.")
        subtotal_before_clamp = zero_money(currency)
        applied_rule = "free_delivery_threshold"
    else:
        subtotal_before_clamp = before_free_delivery
        applied_rule = "distance"

    min_fee = quantize_money(policy.min_fee, currency)
    max_fee = (
        quantize_money(policy.max_fee, currency) if policy.max_fee is not None else None
    )
    if zone is not None:
        if zone.min_fee is not None:
            min_fee = quantize_money(zone.min_fee, currency)
        if zone.max_fee is not None:
            max_fee = quantize_money(zone.max_fee, currency)
        if zone.min_fee is not None or zone.max_fee is not None:
            notes.append(f"Zone '{zone.name}' minimum/maximum fee applied.")

    total_fee = (
        zero_money(currency)
        if free_applied
        else clamp_money(
            subtotal_before_clamp, minimum=min_fee, maximum=max_fee, currency=currency
        )
    )
    clamped = (not free_applied) and total_fee != subtotal_before_clamp
    if clamped:
        if max_fee is not None and subtotal_before_clamp > max_fee:
            notes.append("Fee capped at the configured maximum.")
        elif subtotal_before_clamp < min_fee:
            notes.append("Fee raised to the configured minimum.")

    return DeliveryFeeBreakdown(
        currency=currency,
        policy_id=policy.id,
        policy_name=policy.name,
        distance_m=distance_m,
        distance_km=distance_km.quantize(Decimal("0.001")),
        distance_basis=DISTANCE_BASIS_STRAIGHT_LINE,
        base_fee=base_fee,
        included_distance_m=included_m,
        chargeable_distance_m=chargeable_m,
        per_km_fee=per_km_fee,
        distance_charge=distance_charge,
        fuel_adjustment=fuel_adjustment,
        zone_id=zone.id if zone is not None else None,
        zone_multiplier=zone_multiplier,
        zone_adjustment=zone_adjustment,
        subtotal_before_clamp=subtotal_before_clamp,
        min_fee=min_fee,
        max_fee=max_fee,
        total_fee=total_fee,
        free_delivery_applied=free_applied,
        clamped=clamped,
        applied_rule=applied_rule,
        notes=tuple(notes),
    )
