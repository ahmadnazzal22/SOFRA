from __future__ import annotations

from decimal import Decimal

import pytest

from app.services.money import (
    MoneyError,
    clamp_money,
    from_minor_units,
    quantize_money,
    to_minor_units,
    zero_money,
)


def test_quantize_uses_iso_minor_units_and_half_up() -> None:
    assert quantize_money("1.2345") == Decimal("1.235")
    assert quantize_money("1.2344") == Decimal("1.234")
    assert quantize_money(Decimal("0.0005")) == Decimal("0.001")
    assert quantize_money(2) == Decimal("2.000")
    assert zero_money() == Decimal("0.000")


def test_floats_are_rejected_outright() -> None:
    with pytest.raises(MoneyError):
        quantize_money(0.1)  # type: ignore[arg-type]
    with pytest.raises(MoneyError):
        to_minor_units(1.5)  # type: ignore[arg-type]


def test_booleans_and_non_finite_values_are_rejected() -> None:
    with pytest.raises(MoneyError):
        quantize_money(True)  # type: ignore[arg-type]
    with pytest.raises(MoneyError):
        quantize_money("NaN")


def test_minor_unit_conversion_is_exact() -> None:
    assert to_minor_units(Decimal("12.345")) == 12345
    assert from_minor_units(12345) == Decimal("12.345")
    assert from_minor_units(0) == Decimal("0.000")
    with pytest.raises(MoneyError):
        to_minor_units(Decimal("0.0001"))


def test_unsupported_currency_is_rejected() -> None:
    with pytest.raises(MoneyError):
        quantize_money(Decimal("1"), "USD")


def test_clamp_returns_a_quantised_value() -> None:
    assert clamp_money(Decimal("0.4"), minimum=Decimal("1")) == Decimal("1.000")
    assert clamp_money(Decimal("9.9999"), maximum=Decimal("5")) == Decimal("5.000")
    assert clamp_money(Decimal("2.0004")) == Decimal("2.000")
