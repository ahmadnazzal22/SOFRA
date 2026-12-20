"""Phase 4: coupons and loyalty cannot be bypassed from the client.

The conversational client shows prices and savings, but SOFRA decides them.  Two
properties make that true and are checked here:

1. ``OrderCreateRequest`` refuses client-supplied money fields outright;
2. the quote fingerprint covers coupon codes and redeemed points, so a quote
   obtained for one combination cannot be reused to confirm another.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.orders import OrderCreateRequest
from app.services.orders import _quote_fingerprint

BRANCH_ID = uuid.uuid4()
STORE_ID = uuid.uuid4()
ITEM_ID = uuid.uuid4()


def _payload(**overrides) -> dict:
    payload = {
        "branch_id": str(BRANCH_ID),
        "items": [{"item_id": str(ITEM_ID), "quantity": 2}],
        "delivery_address": "الزرقاء - الجديدة",
        "latitude": 32.07,
        "longitude": 36.09,
    }
    payload.update(overrides)
    return payload


def _calculation():
    delivery = SimpleNamespace(fee_source="distance", distance_m=1200)
    evaluation = SimpleNamespace(applied=[], line_discounts={})
    line = SimpleNamespace(
        item=SimpleNamespace(id=ITEM_ID),
        branch_item=SimpleNamespace(price=Decimal("4.500"), currency="JOD"),
        quantity=2,
        line_total=Decimal("9.000"),
    )
    return SimpleNamespace(
        branch=SimpleNamespace(id=BRANCH_ID, store_id=STORE_ID),
        currency="JOD",
        subtotal=Decimal("9.000"),
        delivery_fee=Decimal("1.000"),
        delivery=delivery,
        promotion_discount=Decimal("0.000"),
        delivery_discount=Decimal("0.000"),
        loyalty_discount=Decimal("0.000"),
        loyalty_points=0,
        total=Decimal("10.000"),
        evaluation=evaluation,
        lines=[line],
    )


def test_order_request_refuses_client_supplied_money_fields() -> None:
    for field in (
        "total",
        "subtotal",
        "discount",
        "promotion_discount",
        "loyalty_discount",
        "delivery_fee",
        "price",
    ):
        with pytest.raises(ValidationError):
            OrderCreateRequest(**_payload(**{field: "0.010"}))

    # The schema owns every money decision through server calculation only.
    assert "total" not in OrderCreateRequest.model_fields


def test_coupon_codes_are_normalised_before_pricing() -> None:
    request = OrderCreateRequest(
        **_payload(coupon_codes=[" welcome10 ", "WELCOME10", ""])
    )
    assert request.coupon_codes == ["WELCOME10"]


def test_coupon_codes_are_limited() -> None:
    with pytest.raises(ValidationError):
        OrderCreateRequest(
            **_payload(coupon_codes=[f"CODE{index}" for index in range(6)])
        )


def test_quote_fingerprint_changes_with_a_coupon_code() -> None:
    calculation = _calculation()
    plain = OrderCreateRequest(**_payload())
    couponed = OrderCreateRequest(**_payload(coupon_codes=["WELCOME10"]))
    assert _quote_fingerprint(calculation, plain) != _quote_fingerprint(
        calculation, couponed
    )


def test_quote_fingerprint_changes_with_redeemed_points() -> None:
    calculation = _calculation()
    plain = OrderCreateRequest(**_payload())
    with_points = OrderCreateRequest(**_payload(loyalty_points=60))
    assert _quote_fingerprint(calculation, plain) != _quote_fingerprint(
        calculation, with_points
    )


def test_quote_fingerprint_is_stable_for_the_same_request() -> None:
    calculation = _calculation()
    first = OrderCreateRequest(**_payload(coupon_codes=["WELCOME10"]))
    second = OrderCreateRequest(**_payload(coupon_codes=["WELCOME10"]))
    assert _quote_fingerprint(calculation, first) == _quote_fingerprint(
        calculation, second
    )


def test_quote_fingerprint_changes_when_the_server_total_changes() -> None:
    request = OrderCreateRequest(**_payload())
    cheaper = _calculation()
    cheaper.total = Decimal("8.000")
    assert _quote_fingerprint(_calculation(), request) != _quote_fingerprint(
        cheaper, request
    )
