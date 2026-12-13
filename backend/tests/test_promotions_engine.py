from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.promotions.engine import (
    CartLine,
    PromotionContext,
    PromotionDefinition,
    PromotionEngineError,
    evaluate_promotions,
    split_delivery_funding,
    validate_funding,
)

NOW = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)  # a Thursday
STORE_ID = uuid.uuid4()
BRANCH_ID = uuid.uuid4()
CUSTOMER_ID = uuid.uuid4()
ITEM_A = uuid.uuid4()
ITEM_B = uuid.uuid4()
CATEGORY_A = uuid.uuid4()


def _line(
    item_id: uuid.UUID = ITEM_A, price: str = "5", qty: int = 1, category_id=CATEGORY_A
):
    return CartLine(
        item_id=item_id,
        category_id=category_id,
        quantity=qty,
        unit_price=Decimal(price),
        line_total=Decimal(price) * qty,
    )


def _context(lines=None, **overrides) -> PromotionContext:
    lines = tuple(lines or (_line(),))
    subtotal = sum((line.line_total for line in lines), Decimal("0"))
    values = {
        "now": NOW,
        "store_id": STORE_ID,
        "branch_id": BRANCH_ID,
        "customer_id": CUSTOMER_ID,
        "currency": "JOD",
        "subtotal": subtotal,
        "delivery_fee": Decimal("2"),
        "lines": lines,
    }
    values.update(overrides)
    return PromotionContext(**values)


def _promo(**overrides) -> PromotionDefinition:
    values = {
        "id": uuid.uuid4(),
        "name": "Promo",
        "promotion_type": "percent",
        "applies_to": "order",
        "percent_off": Decimal("10"),
    }
    values.update(overrides)
    return PromotionDefinition(**values)


def test_percentage_order_discount_is_exact() -> None:
    result = evaluate_promotions([_promo()], _context())
    assert result.order_discount == Decimal("0.500")
    assert result.delivery_discount == Decimal("0.000")
    assert result.subtotal_after_discount == Decimal("4.500")
    assert result.applied[0].line_allocations[ITEM_A] == Decimal("0.500")


def test_fixed_discount_is_capped_by_the_base_and_maximum() -> None:
    capped = evaluate_promotions(
        [_promo(promotion_type="fixed", percent_off=None, amount_off=Decimal("100"))],
        _context(),
    )
    assert capped.order_discount == Decimal("5.000")
    assert capped.subtotal_after_discount == Decimal("0.000")

    limited = evaluate_promotions(
        [
            _promo(
                promotion_type="fixed",
                percent_off=None,
                amount_off=Decimal("4"),
                max_discount_amount=Decimal("2"),
            )
        ],
        _context(),
    )
    assert limited.order_discount == Decimal("2.000")


def test_item_and_category_scoped_discounts_only_touch_their_lines() -> None:
    lines = (
        _line(ITEM_A, "4", category_id=CATEGORY_A),
        _line(ITEM_B, "6", category_id=uuid.uuid4()),
    )
    item_result = evaluate_promotions(
        [
            _promo(
                applies_to="item",
                percent_off=Decimal("50"),
                item_ids=frozenset({ITEM_A}),
            )
        ],
        _context(lines),
    )
    assert item_result.order_discount == Decimal("2.000")
    assert item_result.line_discounts[ITEM_A] == Decimal("2.000")
    assert item_result.line_discounts[ITEM_B] == Decimal("0.000")

    category_result = evaluate_promotions(
        [
            _promo(
                applies_to="category",
                percent_off=Decimal("50"),
                category_ids=frozenset({CATEGORY_A}),
            )
        ],
        _context(lines),
    )
    assert category_result.order_discount == Decimal("2.000")
    assert category_result.line_discounts[ITEM_A] == Decimal("2.000")


def test_item_promotion_without_eligible_lines_is_rejected() -> None:
    result = evaluate_promotions(
        [
            _promo(
                applies_to="item",
                item_ids=frozenset({uuid.uuid4()}),
            )
        ],
        _context(),
    )
    assert result.order_discount == Decimal("0.000")
    assert result.rejected[0].reason == "no eligible items"


def test_coupon_code_must_be_submitted() -> None:
    promo = _promo(code="sofra10")
    without = evaluate_promotions([promo], _context())
    assert without.order_discount == Decimal("0.000")
    assert without.rejected[0].reason == "coupon code required"

    with_code = evaluate_promotions(
        [promo], _context(submitted_codes=frozenset({" sofra10 "}))
    )
    assert with_code.order_discount == Decimal("0.500")
    assert with_code.applied[0].code == "SOFRA10"


def test_automatic_and_manual_promotions() -> None:
    manual = _promo(auto_apply=False)
    result = evaluate_promotions([manual], _context())
    assert result.rejected[0].reason == "requires manual application"


def test_minimum_order_first_order_new_customer_and_tier_eligibility() -> None:
    minimum = evaluate_promotions(
        [_promo(min_order_subtotal=Decimal("10"))], _context()
    )
    assert minimum.rejected[0].reason == "minimum order not met"

    first = evaluate_promotions([_promo(first_order_only=True)], _context())
    assert first.rejected[0].reason == "first order only"

    new_customer = evaluate_promotions([_promo(new_customer_only=True)], _context())
    assert new_customer.rejected[0].reason == "new customers only"

    tier = evaluate_promotions(
        [_promo(min_loyalty_tier_rank=2)], _context(loyalty_tier_rank=1)
    )
    assert tier.rejected[0].reason == "loyalty tier too low"

    eligible = evaluate_promotions(
        [
            _promo(
                first_order_only=True, new_customer_only=True, min_loyalty_tier_rank=2
            )
        ],
        _context(first_order=True, new_customer=True, loyalty_tier_rank=2),
    )
    assert eligible.order_discount == Decimal("0.500")


def test_promotion_schedule_boundaries_are_half_open() -> None:
    starts = NOW
    not_started = evaluate_promotions(
        [_promo(starts_at=starts + timedelta(seconds=1))], _context()
    )
    assert not_started.rejected[0].reason == "not started"

    at_start = evaluate_promotions([_promo(starts_at=starts)], _context())
    assert at_start.order_discount == Decimal("0.500")

    at_end = evaluate_promotions([_promo(ends_at=starts)], _context())
    assert at_end.rejected[0].reason == "expired"


def test_weekday_and_daily_windows() -> None:
    # NOW is Thursday (weekday 3).
    wrong_day = evaluate_promotions([_promo(weekday_mask=1 << 0)], _context())
    assert wrong_day.rejected[0].reason == "not valid today"

    lunch = evaluate_promotions(
        [
            _promo(
                daily_start_time=time(11, 0),
                daily_end_time=time(13, 0),
            )
        ],
        _context(),
    )
    assert lunch.order_discount == Decimal("0.500")

    outside = evaluate_promotions(
        [
            _promo(
                daily_start_time=time(18, 0),
                daily_end_time=time(20, 0),
            )
        ],
        _context(),
    )
    assert outside.rejected[0].reason == "outside the daily window"

    overnight = evaluate_promotions(
        [
            _promo(
                daily_start_time=time(22, 0),
                daily_end_time=time(2, 0),
            )
        ],
        _context(now=NOW.replace(hour=1)),
    )
    assert overnight.order_discount == Decimal("0.500")


def test_store_branch_and_currency_targeting() -> None:
    other_store = evaluate_promotions([_promo(store_id=uuid.uuid4())], _context())
    assert other_store.rejected[0].reason == "different store"

    other_branch = evaluate_promotions(
        [_promo(branch_ids=frozenset({uuid.uuid4()}))], _context()
    )
    assert other_branch.rejected[0].reason == "branch not eligible"

    eligible_branch = evaluate_promotions(
        [_promo(branch_ids=frozenset({BRANCH_ID}))], _context()
    )
    assert eligible_branch.order_discount == Decimal("0.500")

    wrong_currency = evaluate_promotions([_promo(currency="USD")], _context())
    assert wrong_currency.rejected[0].reason == "currency mismatch"


def test_total_and_per_customer_usage_limits() -> None:
    promo = _promo(total_redemption_limit=2, per_customer_limit=1)
    exhausted_total = evaluate_promotions(
        [promo], _context(total_redemptions={promo.id: 2})
    )
    assert exhausted_total.rejected[0].reason == "campaign usage limit reached"

    exhausted_customer = evaluate_promotions(
        [promo], _context(customer_redemptions={promo.id: 1})
    )
    assert exhausted_customer.rejected[0].reason == "per-customer usage limit reached"

    allowed = evaluate_promotions(
        [promo], _context(total_redemptions={promo.id: 1}, customer_redemptions={})
    )
    assert allowed.order_discount == Decimal("0.500")


def test_stackable_promotions_accumulate() -> None:
    percent = _promo(percent_off=Decimal("10"), priority=10)
    fixed = _promo(
        promotion_type="fixed",
        percent_off=None,
        amount_off=Decimal("1"),
        priority=20,
    )
    result = evaluate_promotions([percent, fixed], _context())
    assert [entry.promotion_id for entry in result.applied] == [percent.id, fixed.id]
    # 10% of 5 = 0.5, then 1.00 from the remaining 4.50.
    assert result.order_discount == Decimal("1.500")
    assert result.line_discounts[ITEM_A] == Decimal("1.500")


def test_exclusion_group_applies_only_the_first_winner() -> None:
    first = _promo(percent_off=Decimal("10"), exclusion_group="welcome", priority=10)
    second = _promo(percent_off=Decimal("20"), exclusion_group="welcome", priority=20)
    result = evaluate_promotions([first, second], _context())
    assert [entry.promotion_id for entry in result.applied] == [first.id]
    assert result.order_discount == Decimal("0.500")
    assert result.rejected[0].reason == "excluded by another applied promotion"


def test_non_stackable_best_value_wins() -> None:
    small = _promo(percent_off=Decimal("10"), stackable=False, priority=10)
    big = _promo(
        promotion_type="fixed",
        percent_off=None,
        amount_off=Decimal("2"),
        stackable=False,
        priority=10,
    )
    result = evaluate_promotions([small, big], _context())
    assert [entry.promotion_id for entry in result.applied] == [big.id]
    assert result.order_discount == Decimal("2.000")
    assert result.rejected[0].reason == "cannot be combined with applied promotions"


def test_non_stackable_blocks_a_later_stackable_promotion() -> None:
    exclusive = _promo(percent_off=Decimal("10"), stackable=False, priority=10)
    extra = _promo(
        promotion_type="fixed",
        percent_off=None,
        amount_off=Decimal("1"),
        priority=20,
    )
    result = evaluate_promotions([exclusive, extra], _context())
    assert [entry.promotion_id for entry in result.applied] == [exclusive.id]
    assert result.rejected[0].reason == "a non-stackable promotion is already applied"


def test_discount_never_exceeds_the_subtotal_or_delivery_fee() -> None:
    huge = _promo(promotion_type="fixed", percent_off=None, amount_off=Decimal("999"))
    result = evaluate_promotions([huge], _context())
    assert result.order_discount == Decimal("5.000")
    assert result.subtotal_after_discount == Decimal("0.000")

    free = _promo(
        promotion_type="free_delivery",
        applies_to="delivery",
        percent_off=None,
        funding_source="SOFRA",
        sofra_funding_percent=Decimal("100"),
        restaurant_funding_percent=Decimal("0"),
    )
    delivery = evaluate_promotions([free, free], _context())
    assert delivery.delivery_discount == Decimal("2.000")
    assert delivery.delivery_fee_after_discount == Decimal("0.000")


def test_delivery_percentage_and_mixed_promotions() -> None:
    lines = (_line(ITEM_A, "20"),)
    delivery_percent = _promo(
        promotion_type="delivery_percent",
        applies_to="delivery",
        percent_off=Decimal("50"),
        funding_source="Restaurant",
        sofra_funding_percent=Decimal("0"),
        restaurant_funding_percent=Decimal("100"),
    )
    order_percent = _promo(percent_off=Decimal("10"))
    result = evaluate_promotions([order_percent, delivery_percent], _context(lines))
    assert result.order_discount == Decimal("2.000")
    assert result.delivery_discount == Decimal("1.000")
    assert result.total_discount == Decimal("3.000")


def test_allocations_sum_exactly_to_the_discount_with_awkward_amounts() -> None:
    lines = (
        _line(ITEM_A, "3.333"),
        _line(ITEM_B, "6.667"),
    )
    result = evaluate_promotions(
        [_promo(percent_off=Decimal("33.33"))], _context(lines)
    )
    allocated = sum(result.line_discounts.values(), Decimal("0"))
    assert allocated == result.order_discount
    assert sum(result.applied[0].line_allocations.values(), Decimal("0")) == (
        result.order_discount
    )


def test_evaluation_is_deterministic() -> None:
    left = _promo(percent_off=Decimal("10"), priority=5)
    right = _promo(percent_off=Decimal("15"), priority=5)
    first = evaluate_promotions([left, right], _context())
    second = evaluate_promotions([right, left], _context())
    assert [entry.promotion_id for entry in first.applied] == [
        entry.promotion_id for entry in second.applied
    ]
    assert first.order_discount == second.order_discount


def test_invalid_definitions_are_rejected() -> None:
    with pytest.raises(PromotionEngineError):
        _promo(promotion_type="mystery")
    with pytest.raises(PromotionEngineError):
        _promo(percent_off=Decimal("0"))
    with pytest.raises(PromotionEngineError):
        _promo(percent_off=Decimal("120"))
    with pytest.raises(PromotionEngineError):
        _promo(promotion_type="fixed", percent_off=None, amount_off=Decimal("0"))
    with pytest.raises(PromotionEngineError):
        _promo(promotion_type="free_delivery", applies_to="order", percent_off=None)
    with pytest.raises(PromotionEngineError):
        _promo(starts_at=NOW, ends_at=NOW)
    with pytest.raises(PromotionEngineError):
        _promo(weekday_mask=1 << 9)


def test_delivery_funding_validation_fails_closed() -> None:
    with pytest.raises(PromotionEngineError, match="explicit SOFRA"):
        validate_funding(
            promotion_type="free_delivery",
            funding_source=None,
            sofra_percent=Decimal("100"),
            restaurant_percent=Decimal("0"),
        )
    with pytest.raises(PromotionEngineError, match="both explicit"):
        validate_funding(
            promotion_type="delivery_fixed",
            funding_source="SOFRA",
            sofra_percent=None,
            restaurant_percent=Decimal("0"),
        )
    with pytest.raises(PromotionEngineError, match="sum to exactly 100"):
        validate_funding(
            promotion_type="free_delivery",
            funding_source="Shared",
            sofra_percent=Decimal("40"),
            restaurant_percent=Decimal("59"),
        )
    with pytest.raises(PromotionEngineError, match="100/0"):
        validate_funding(
            promotion_type="free_delivery",
            funding_source="SOFRA",
            sofra_percent=Decimal("60"),
            restaurant_percent=Decimal("40"),
        )
    with pytest.raises(PromotionEngineError, match="0/100"):
        validate_funding(
            promotion_type="free_delivery",
            funding_source="Restaurant",
            sofra_percent=Decimal("10"),
            restaurant_percent=Decimal("90"),
        )
    with pytest.raises(PromotionEngineError, match="two positive"):
        validate_funding(
            promotion_type="free_delivery",
            funding_source="Shared",
            sofra_percent=Decimal("0"),
            restaurant_percent=Decimal("100"),
        )
    with pytest.raises(PromotionEngineError, match="Only delivery promotions"):
        validate_funding(
            promotion_type="percent",
            funding_source="SOFRA",
            sofra_percent=Decimal("100"),
            restaurant_percent=Decimal("0"),
        )


def test_funding_split_uses_integer_fils_with_residual_to_sofra() -> None:
    odd = split_delivery_funding(
        Decimal("0.001"),
        source="Shared",
        sofra_percent=Decimal("50"),
        restaurant_percent=Decimal("50"),
    )
    assert odd.total_fils == 1
    assert odd.restaurant_fils == 0
    assert odd.sofra_fils == 1
    assert odd.restaurant_amount == Decimal("0.000")
    assert odd.sofra_amount == Decimal("0.001")

    mixed = split_delivery_funding(
        Decimal("1.000"),
        source="Shared",
        sofra_percent=Decimal("33"),
        restaurant_percent=Decimal("67"),
    )
    assert mixed.restaurant_fils == 670
    assert mixed.sofra_fils == 330
    assert mixed.sofra_amount + mixed.restaurant_amount == mixed.total_amount


def test_applied_delivery_promotion_carries_funding_snapshot() -> None:
    funded = _promo(
        promotion_type="free_delivery",
        applies_to="delivery",
        percent_off=None,
        funding_source="SOFRA",
        sofra_funding_percent=Decimal("100"),
        restaurant_funding_percent=Decimal("0"),
    )
    result = evaluate_promotions([funded], _context())
    assert result.applied[0].funding is not None
    assert result.applied[0].funding.source == "SOFRA"
    assert result.applied[0].funding.total_fils == 2000
    assert result.applied[0].funding.sofra_fils == 2000
    assert result.applied[0].funding.restaurant_fils == 0

    order_result = evaluate_promotions([_promo()], _context())
    assert order_result.applied[0].funding is None
