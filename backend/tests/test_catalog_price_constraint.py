from __future__ import annotations

from decimal import Decimal

from app.api.routes.catalog import _parse_price_constraint


def test_less_than_constraint() -> None:
    assert _parse_price_constraint("الخبز أقل من 1") == ("<", Decimal("1"))


def test_greater_than_constraint() -> None:
    assert _parse_price_constraint("الكوكيز أكثر من 5") == (">", Decimal("5"))


def test_between_constraint() -> None:
    assert _parse_price_constraint("بين 1 و 3") == (
        "between",
        Decimal("1"),
        Decimal("3"),
    )


def test_between_constraint_reversed_bounds() -> None:
    assert _parse_price_constraint("بين 3 و 1") == (
        "between",
        Decimal("1"),
        Decimal("3"),
    )


def test_no_constraint() -> None:
    assert _parse_price_constraint("شاورما") is None
