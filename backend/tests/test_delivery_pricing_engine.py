from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.delivery_pricing import (
    DeliveryFeeBreakdown,
    DeliveryPricingError,
    DeliveryPricingPolicy,
    DeliveryZoneTerms,
    FuelPriceState,
    calculate_delivery_fee,
)

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)


def _policy(**overrides: object) -> DeliveryPricingPolicy:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "name": "Zarqa default",
        "currency": "JOD",
        "base_fee": Decimal("0.75"),
        "included_distance_m": 2000,
        "per_km_fee": Decimal("0.25"),
        "min_fee": Decimal("0.5"),
        "max_fee": Decimal("5"),
    }
    values.update(overrides)
    return DeliveryPricingPolicy(**values)  # type: ignore[arg-type]


def test_short_distance_is_charged_the_base_fee_only() -> None:
    breakdown = calculate_delivery_fee(
        policy=_policy(), distance_m=1500, subtotal=Decimal("10")
    )
    assert isinstance(breakdown, DeliveryFeeBreakdown)
    assert breakdown.distance_charge == Decimal("0.000")
    assert breakdown.chargeable_distance_m == 0
    assert breakdown.total_fee == Decimal("0.750")
    assert breakdown.clamped is False
    assert breakdown.distance_basis == "straight_line"


def test_requested_candidate_formula_matches_configuration() -> None:
    # 0.75 + (5km - 2km) * 0.25 = 1.50
    breakdown = calculate_delivery_fee(
        policy=_policy(), distance_m=5000, subtotal=Decimal("12")
    )
    assert breakdown.chargeable_distance_m == 3000
    assert breakdown.distance_charge == Decimal("0.750")
    assert breakdown.total_fee == Decimal("1.500")


def test_distance_beyond_included_rounds_to_the_minor_unit() -> None:
    # 1.2345 km chargeable * 0.25 = 0.308625 -> 0.309 (half-up, JOD 3dp)
    breakdown = calculate_delivery_fee(
        policy=_policy(included_distance_m=0, per_km_fee=Decimal("0.25")),
        distance_m=1234,
        subtotal=Decimal("10"),
    )
    assert breakdown.distance_charge == Decimal("0.309")
    assert breakdown.total_fee == Decimal("1.059")


def test_minimum_and_maximum_fees_are_enforced() -> None:
    low = calculate_delivery_fee(
        policy=_policy(base_fee=Decimal("0.1"), min_fee=Decimal("0.9")),
        distance_m=500,
        subtotal=Decimal("10"),
    )
    assert low.total_fee == Decimal("0.900")
    assert low.clamped is True

    high = calculate_delivery_fee(
        policy=_policy(max_fee=Decimal("2")), distance_m=40000, subtotal=Decimal("10")
    )
    assert high.total_fee == Decimal("2.000")
    assert high.clamped is True
    assert "Fee capped at the configured maximum." in high.notes


def test_free_delivery_threshold_waives_the_fee() -> None:
    breakdown = calculate_delivery_fee(
        policy=_policy(free_delivery_threshold=Decimal("20")),
        distance_m=8000,
        subtotal=Decimal("20"),
    )
    assert breakdown.free_delivery_applied is True
    assert breakdown.total_fee == Decimal("0.000")
    assert breakdown.applied_rule == "free_delivery_threshold"


def test_free_delivery_threshold_not_met_is_ignored() -> None:
    breakdown = calculate_delivery_fee(
        policy=_policy(free_delivery_threshold=Decimal("20")),
        distance_m=8000,
        subtotal=Decimal("19.999"),
    )
    assert breakdown.free_delivery_applied is False
    assert breakdown.total_fee > 0


def test_fuel_adjustment_is_proportional_and_capped() -> None:
    policy = _policy(
        included_distance_m=0,
        per_km_fee=Decimal("0.25"),
        fuel_reference_price_per_litre=Decimal("0.800"),
        fuel_surcharge_per_km=Decimal("0.100"),
        fuel_surcharge_cap=Decimal("0.250"),
    )
    fuel = FuelPriceState(
        record_id=uuid.uuid4(),
        price_per_litre=Decimal("1.000"),
        effective_from=NOW,
    )
    breakdown = calculate_delivery_fee(
        policy=policy, distance_m=5000, subtotal=Decimal("10"), fuel=fuel
    )
    # 5 km * 0.10 * ((1.000 - 0.800) / 0.800) = 0.125
    assert breakdown.fuel_adjustment == Decimal("0.125")
    assert breakdown.total_fee == Decimal("2.125")

    capped = calculate_delivery_fee(
        policy=policy,
        distance_m=50000,
        subtotal=Decimal("10"),
        fuel=FuelPriceState(record_id=None, price_per_litre=Decimal("1.600")),
    )
    assert capped.fuel_adjustment == Decimal("0.250")
    assert "Fuel adjustment capped by policy." in capped.notes


def test_fuel_below_reference_adds_nothing() -> None:
    policy = _policy(
        fuel_reference_price_per_litre=Decimal("1.000"),
        fuel_surcharge_per_km=Decimal("0.100"),
    )
    breakdown = calculate_delivery_fee(
        policy=policy,
        distance_m=9000,
        subtotal=Decimal("10"),
        fuel=FuelPriceState(record_id=None, price_per_litre=Decimal("0.900")),
    )
    assert breakdown.fuel_adjustment == Decimal("0.000")
    assert (
        "Fuel price is below the policy reference; no fuel adjustment."
        in breakdown.notes
    )


def test_zone_multiplier_and_zone_clamps() -> None:
    zone = DeliveryZoneTerms(
        id=uuid.uuid4(),
        name="Inner Zarqa",
        fee_multiplier=Decimal("1.5"),
        min_fee=Decimal("1.2"),
        max_fee=Decimal("4"),
    )
    breakdown = calculate_delivery_fee(
        policy=_policy(free_delivery_threshold=None),
        distance_m=5000,
        subtotal=Decimal("10"),
        zone=zone,
    )
    # base 0.75 + distance 0.75 = 1.5 -> x1.5 = 2.25
    assert breakdown.zone_multiplier == Decimal("1.500")
    assert breakdown.total_fee == Decimal("2.250")
    assert breakdown.min_fee == Decimal("1.200")
    assert breakdown.max_fee == Decimal("4.000")
    assert str(breakdown.zone_id) == str(zone.id)


def test_invalid_distance_and_subtotal_are_rejected() -> None:
    with pytest.raises(DeliveryPricingError):
        calculate_delivery_fee(policy=_policy(), distance_m=-1, subtotal=Decimal("1"))
    with pytest.raises(DeliveryPricingError):
        calculate_delivery_fee(
            policy=_policy(), distance_m=10_000_000, subtotal=Decimal("1")
        )
    with pytest.raises(DeliveryPricingError):
        calculate_delivery_fee(policy=_policy(), distance_m=10, subtotal=Decimal("-1"))
    with pytest.raises(DeliveryPricingError):
        calculate_delivery_fee(policy=_policy(), distance_m=10, subtotal=1.5)  # type: ignore[arg-type]


def test_policy_validation_rejects_incoherent_configuration() -> None:
    with pytest.raises(DeliveryPricingError):
        _policy(max_fee=Decimal("0.1"), min_fee=Decimal("0.5"))
    with pytest.raises(DeliveryPricingError):
        _policy(fuel_surcharge_per_km=Decimal("0.1"))
    with pytest.raises(DeliveryPricingError):
        DeliveryZoneTerms(id=uuid.uuid4(), name="bad", fee_multiplier=Decimal("0"))


def test_breakdown_snapshot_is_json_safe() -> None:
    breakdown = calculate_delivery_fee(
        policy=_policy(), distance_m=5000, subtotal=Decimal("10")
    )
    snapshot = breakdown.as_dict()
    assert snapshot["total_fee"] == "1.500"
    assert snapshot["distance_basis"] == "straight_line"
    assert isinstance(snapshot["notes"], list)
    assert all(not isinstance(value, Decimal) for value in snapshot.values())
