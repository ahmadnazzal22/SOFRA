"""Group 1 regressions: financial integrity fixes.

Covers H-02 (overlapping settlements), H-03 (platform-funded discounts),
M-04 (courier-earnings payout), M-05 (refund maker-checker) and M-06 (COD
collection). The isolated SQLite fixture is used: no shared database, no
network and no external provider is touched.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.models.orders import Order
from app.services.finance.policy import (
    AuthorizationError,
    Conflict,
    CourierSplit,
    InvalidState,
    PolicyRequired,
)
from app.services.finance.service import FinanceService
from tests.finance.conftest import FinanceFixture

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def _captured_intent(
    fixture: FinanceFixture, *, total: str = "20.000"
):
    order_id = fixture.order(total=total)
    intent = fixture.service.create_payment_intent(
        order_id=order_id,
        idempotency_key=f"pay-{order_id}",
        provider_code="paytabs",
    )
    fixture.service.mark_payment_captured(intent.id, f"capture-{order_id}")
    return order_id, intent


# --------------------------------------------------------------------- H-02
def test_overlapping_settlement_windows_are_rejected(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    store_id, _ = finance_db.store_and_branch()
    first = service.create_settlement(
        store_id=store_id,
        starts_at=NOW - timedelta(hours=2),
        ends_at=NOW,
        idempotency_key="settle-1",
    )
    with pytest.raises(Conflict):
        service.create_settlement(
            store_id=store_id,
            starts_at=NOW - timedelta(hours=1),
            ends_at=NOW + timedelta(hours=1),
            idempotency_key="settle-2",
        )
    # An adjacent (non-overlapping) window remains legitimate.
    adjacent = service.create_settlement(
        store_id=store_id,
        starts_at=NOW,
        ends_at=NOW + timedelta(hours=2),
        idempotency_key="settle-3",
    )
    assert first.id != adjacent.id


def test_settlement_replay_with_same_key_stays_idempotent(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    store_id, _ = finance_db.store_and_branch()
    first = service.create_settlement(
        store_id=store_id,
        starts_at=NOW - timedelta(hours=1),
        ends_at=NOW,
        idempotency_key="settle-replay",
    )
    replay = service.create_settlement(
        store_id=store_id,
        starts_at=NOW - timedelta(hours=1),
        ends_at=NOW,
        idempotency_key="settle-replay",
    )
    assert replay.id == first.id


# --------------------------------------------------------------------- H-03
def test_platform_discount_requires_platform_authorization(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    order_id = finance_db.order(total="10.000")

    with pytest.raises(AuthorizationError):
        service.allocate_discount(
            order_id=order_id,
            source_type="coupon",
            source_id="coupon.platform",
            amount=Decimal("1.000"),
            borne_by="platform",
        )

    row = service.allocate_discount(
        order_id=order_id,
        source_type="coupon",
        source_id="coupon.platform",
        amount=Decimal("1.000"),
        borne_by="platform",
        platform_authorized=True,
    )
    assert row.borne_by == "platform"


def test_restaurant_discount_stays_available_without_platform_approval(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    order_id = finance_db.order(total="10.000")
    row = service.allocate_discount(
        order_id=order_id,
        source_type="coupon",
        source_id="coupon.restaurant",
        amount=Decimal("1.000"),
        borne_by="restaurant",
    )
    assert row.borne_by == "restaurant"


def test_discount_amount_is_bounded_by_the_order(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    order_id = finance_db.order(total="10.000")
    with pytest.raises(InvalidState):
        service.allocate_discount(
            order_id=order_id,
            source_type="coupon",
            source_id="coupon.too-big",
            amount=Decimal("10.001"),
            borne_by="restaurant",
        )
    with pytest.raises(PolicyRequired):
        service.allocate_discount(
            order_id=order_id,
            source_type="coupon",
            source_id="coupon.zero",
            amount=Decimal("0.000"),
            borne_by="restaurant",
        )


# --------------------------------------------------------------------- M-04
def test_courier_payout_cannot_pay_an_earning_twice(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    courier = finance_db.user()
    split = CourierSplit(courier_share=Decimal("1.000"))

    first = service.record_courier_earning(
        courier_id=courier,
        delivery_ref="delivery-1",
        fee_total=Decimal("2.000"),
        split=split,
        occurred_at=NOW,
    )
    second = service.record_courier_earning(
        courier_id=courier,
        delivery_ref="delivery-2",
        fee_total=Decimal("2.000"),
        split=split,
        occurred_at=NOW,
    )

    service.pay_courier_earnings(courier_id=courier, earning_ids=[first.id])
    # Overlapping batch: the already-paid earning must not be paid again.
    service.pay_courier_earnings(
        courier_id=courier, earning_ids=[first.id, second.id]
    )

    assert service._ledger().balance("liability.courier_payable") == Decimal(
        "0.000"
    )


# --------------------------------------------------------------------- M-05
def test_refund_creator_cannot_approve_own_refund(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    _, intent = _captured_intent(finance_db)
    refund = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("5.000"),
        reason="customer request",
        commission_policy="reverse",
        idempotency_key=f"refund-{intent.id}",
    )

    with pytest.raises(AuthorizationError):
        service.approve_refund(refund.id)

    approved = FinanceService(
        finance_db.session, actor="test.approver"
    ).approve_refund(refund.id)
    assert approved.status == "approved"


# --------------------------------------------------------------------- M-06
def test_cod_collection_requires_a_delivered_order(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    courier = finance_db.user()
    order_id = finance_db.order(total="10.000")
    finance_db.session.execute(
        text("UPDATE orders SET status = 'pending' WHERE id = :id"),
        {"id": order_id.hex},
    )

    with pytest.raises(InvalidState):
        service.record_cod_collection(
            order_id=order_id,
            courier_id=courier,
            collected_amount=Decimal("10.000"),
            collected_at=NOW,
        )


def test_cod_collection_bounds_amount_and_is_idempotent(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    courier = finance_db.user()
    order_id = finance_db.order(total="10.000")

    with pytest.raises(InvalidState):
        service.record_cod_collection(
            order_id=order_id,
            courier_id=courier,
            collected_amount=Decimal("10.001"),
            collected_at=NOW,
        )
    with pytest.raises(PolicyRequired):
        service.record_cod_collection(
            order_id=order_id,
            courier_id=courier,
            collected_amount=Decimal("0.000"),
            collected_at=NOW,
        )

    partial = service.record_cod_collection(
        order_id=order_id,
        courier_id=courier,
        collected_amount=Decimal("4.000"),
        collected_at=NOW,
    )
    replay = service.record_cod_collection(
        order_id=order_id,
        courier_id=courier,
        collected_amount=Decimal("4.000"),
        collected_at=NOW,
    )
    assert replay.id == partial.id
    order = finance_db.session.get(Order, order_id)
    assert order is not None and order.payment_status != "paid"


def test_full_cod_collection_captures_the_order(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    courier = finance_db.user()
    order_id = finance_db.order(total="5.000")

    service.record_cod_collection(
        order_id=order_id,
        courier_id=courier,
        collected_amount=Decimal("5.000"),
        collected_at=NOW,
    )
    order = finance_db.session.get(Order, order_id)
    assert order is not None and order.payment_status == "paid"
