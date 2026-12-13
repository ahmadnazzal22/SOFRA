"""Deterministic promotion evaluation.

The engine is deliberately pure: it receives plain, immutable definitions of
promotions and a cart context, and returns the applied discounts. It performs no
database access and never trusts a client-supplied amount, which makes it safe
to run inside the authoritative order quote and directly testable.

Money is exact ``Decimal`` throughout (see :mod:`app.services.money`).

Stacking policy
---------------
Promotions are considered in deterministic order (priority ascending, then
larger value first, then id). A promotion is skipped when:

* it is marked non-stackable and anything has already been applied;
* a non-stackable promotion has already been applied;
* another applied promotion shares its exclusion group.

This is a conservative policy: it can only ever *reduce* the total discount, so
a configuration mistake cannot over-discount an order.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import ROUND_FLOOR, Decimal
from typing import Any, Mapping

from app.services.money import (
    CURRENCY_EXPONENTS,
    MoneyError,
    clamp_money,
    quantize_money,
    require_currency,
    zero_money,
)

PROMOTION_TYPES = (
    "percent",
    "fixed",
    "free_delivery",
    "delivery_percent",
    "delivery_fixed",
)
PROMOTION_SCOPES = ("order", "item", "category", "delivery")
DELIVERY_TYPES = frozenset({"free_delivery", "delivery_percent", "delivery_fixed"})
PROMOTION_STATUSES = ("draft", "scheduled", "active", "paused", "ended")
FUNDING_SOURCES = ("SOFRA", "Restaurant", "Shared")

_WEEKDAY_BITS = 7

_PERCENT_ZERO = Decimal("0")
_PERCENT_HUNDRED = Decimal("100")


class PromotionEngineError(ValueError):
    """Raised when a promotion definition is internally inconsistent."""


def validate_funding(
    *,
    promotion_type: str,
    funding_source: str | None,
    sofra_percent: Decimal | None,
    restaurant_percent: Decimal | None,
) -> None:
    """Fail closed on missing, ambiguous or unapproved delivery funding.

    Non-delivery promotions carry no funding metadata. Every delivery promotion
    carries a source and two explicit percentages that sum to exactly 100. No
    funder is inferred from the creator and no default is supplied here.
    """
    if promotion_type not in DELIVERY_TYPES:
        if (
            funding_source is not None
            or sofra_percent is not None
            or restaurant_percent is not None
        ):
            raise PromotionEngineError(
                "Only delivery promotions may carry funding metadata."
            )
        return
    if funding_source not in FUNDING_SOURCES:
        raise PromotionEngineError(
            "A delivery discount requires an explicit SOFRA, Restaurant or "
            "Shared funding source."
        )
    if sofra_percent is None or restaurant_percent is None:
        raise PromotionEngineError(
            "A delivery discount requires both explicit funding percentages."
        )
    if not (
        _PERCENT_ZERO <= sofra_percent <= _PERCENT_HUNDRED
        and _PERCENT_ZERO <= restaurant_percent <= _PERCENT_HUNDRED
    ):
        raise PromotionEngineError("Funding percentages must be between 0 and 100.")
    if sofra_percent + restaurant_percent != _PERCENT_HUNDRED:
        raise PromotionEngineError("Funding percentages must sum to exactly 100.")
    if funding_source == "SOFRA" and (
        sofra_percent != _PERCENT_HUNDRED or restaurant_percent != _PERCENT_ZERO
    ):
        raise PromotionEngineError("SOFRA-funded delivery discounts use 100/0.")
    if funding_source == "Restaurant" and (
        sofra_percent != _PERCENT_ZERO or restaurant_percent != _PERCENT_HUNDRED
    ):
        raise PromotionEngineError("Restaurant-funded delivery discounts use 0/100.")
    if funding_source == "Shared" and (
        sofra_percent <= _PERCENT_ZERO or restaurant_percent <= _PERCENT_ZERO
    ):
        raise PromotionEngineError(
            "Shared delivery discounts require two positive percentages."
        )


@dataclass(frozen=True)
class FundingSplit:
    """Deterministic, integer-fils split of one delivery discount."""

    source: str
    currency: str
    total_amount: Decimal
    total_fils: int
    sofra_percent: Decimal
    restaurant_percent: Decimal
    sofra_amount: Decimal
    restaurant_amount: Decimal
    sofra_fils: int
    restaurant_fils: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "currency": self.currency,
            "total_amount": str(self.total_amount),
            "total_fils": self.total_fils,
            "sofra_percent": str(self.sofra_percent),
            "restaurant_percent": str(self.restaurant_percent),
            "sofra_amount": str(self.sofra_amount),
            "restaurant_amount": str(self.restaurant_amount),
            "sofra_fils": self.sofra_fils,
            "restaurant_fils": self.restaurant_fils,
        }


def split_delivery_funding(
    amount: Decimal,
    *,
    source: str,
    sofra_percent: Decimal,
    restaurant_percent: Decimal,
    currency: str = "JOD",
) -> FundingSplit:
    """Split an exact delivery discount with the restaurant share floored first.

    JOD has three decimals, so one fil is the smallest indivisible unit. The
    restaurant percentage is multiplied first and floored to whole fils; SOFRA
    receives the residual. For a 50/50 split of one fil, SOFRA receives the fil.
    """
    code = require_currency(currency)
    validate_funding(
        promotion_type="free_delivery",
        funding_source=source,
        sofra_percent=sofra_percent,
        restaurant_percent=restaurant_percent,
    )
    exact = quantize_money(amount, code)
    if exact < 0:
        raise PromotionEngineError("A funding amount cannot be negative.")
    scale = 10 ** CURRENCY_EXPONENTS[code]
    total_fils = int((exact * scale).to_integral_value())
    restaurant_fils = int(
        (
            Decimal(total_fils) * restaurant_percent / _PERCENT_HUNDRED
        ).to_integral_value(rounding=ROUND_FLOOR)
    )
    sofra_fils = total_fils - restaurant_fils
    return FundingSplit(
        source=source,
        currency=code,
        total_amount=exact,
        total_fils=total_fils,
        sofra_percent=sofra_percent,
        restaurant_percent=restaurant_percent,
        sofra_amount=quantize_money(Decimal(sofra_fils) / scale, code),
        restaurant_amount=quantize_money(Decimal(restaurant_fils) / scale, code),
        sofra_fils=sofra_fils,
        restaurant_fils=restaurant_fils,
    )


@dataclass(frozen=True)
class CartLine:
    """One priced order line, before any discount."""

    item_id: uuid.UUID
    category_id: uuid.UUID | None
    quantity: int
    unit_price: Decimal
    line_total: Decimal

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise PromotionEngineError("A cart line quantity must be positive.")
        if self.line_total < 0 or self.unit_price < 0:
            raise PromotionEngineError("Cart line amounts must not be negative.")


@dataclass(frozen=True)
class PromotionDefinition:
    """The business rules of one promotion, free of ORM state."""

    id: uuid.UUID
    name: str
    promotion_type: str
    applies_to: str
    store_id: uuid.UUID | None = None
    branch_ids: frozenset[uuid.UUID] = frozenset()
    item_ids: frozenset[uuid.UUID] = frozenset()
    category_ids: frozenset[uuid.UUID] = frozenset()
    code: str | None = None
    percent_off: Decimal | None = None
    amount_off: Decimal | None = None
    max_discount_amount: Decimal | None = None
    min_order_subtotal: Decimal = Decimal("0")
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    weekday_mask: int = (1 << _WEEKDAY_BITS) - 1
    daily_start_time: time | None = None
    daily_end_time: time | None = None
    total_redemption_limit: int | None = None
    per_customer_limit: int | None = None
    first_order_only: bool = False
    new_customer_only: bool = False
    min_loyalty_tier_rank: int | None = None
    priority: int = 100
    stackable: bool = True
    exclusion_group: str | None = None
    status: str = "active"
    auto_apply: bool = True
    currency: str = "JOD"
    funding_source: str | None = None
    sofra_funding_percent: Decimal | None = None
    restaurant_funding_percent: Decimal | None = None

    def __post_init__(self) -> None:
        if self.promotion_type not in PROMOTION_TYPES:
            raise PromotionEngineError(
                f"Unknown promotion type: {self.promotion_type!r}."
            )
        if self.applies_to not in PROMOTION_SCOPES:
            raise PromotionEngineError(f"Unknown promotion scope: {self.applies_to!r}.")
        if self.status not in PROMOTION_STATUSES:
            raise PromotionEngineError(f"Unknown promotion status: {self.status!r}.")
        validate_funding(
            promotion_type=self.promotion_type,
            funding_source=self.funding_source,
            sofra_percent=self.sofra_funding_percent,
            restaurant_percent=self.restaurant_funding_percent,
        )
        if (self.promotion_type in DELIVERY_TYPES) != (self.applies_to == "delivery"):
            raise PromotionEngineError(
                "Delivery promotion types must target delivery, and only they may."
            )
        if self.promotion_type in {"percent", "delivery_percent"}:
            if self.percent_off is None or not (
                Decimal("0") < self.percent_off <= Decimal("100")
            ):
                raise PromotionEngineError(
                    "A percentage promotion requires percent_off between 0 and 100."
                )
        if self.promotion_type in {"fixed", "delivery_fixed"}:
            if self.amount_off is None or self.amount_off <= 0:
                raise PromotionEngineError(
                    "A fixed promotion requires a positive amount_off."
                )
        if self.min_order_subtotal < 0:
            raise PromotionEngineError("min_order_subtotal must not be negative.")
        if self.total_redemption_limit is not None and self.total_redemption_limit < 0:
            raise PromotionEngineError("total_redemption_limit must not be negative.")
        if self.per_customer_limit is not None and self.per_customer_limit < 0:
            raise PromotionEngineError("per_customer_limit must not be negative.")
        if not 0 <= self.weekday_mask < (1 << _WEEKDAY_BITS):
            raise PromotionEngineError("weekday_mask is out of range.")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise PromotionEngineError("A promotion must end after it starts.")
        if self.code:
            object.__setattr__(self, "code", self.code.strip().upper())


@dataclass(frozen=True)
class PromotionContext:
    """The order circumstances a promotion is evaluated against."""

    now: datetime
    store_id: uuid.UUID
    branch_id: uuid.UUID
    customer_id: uuid.UUID | None
    currency: str
    subtotal: Decimal
    delivery_fee: Decimal
    lines: tuple[CartLine, ...]
    first_order: bool = False
    new_customer: bool = False
    loyalty_tier_rank: int = 0
    total_redemptions: Mapping[uuid.UUID, int] = field(default_factory=dict)
    customer_redemptions: Mapping[uuid.UUID, int] = field(default_factory=dict)
    submitted_codes: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if self.subtotal < 0 or self.delivery_fee < 0:
            raise PromotionEngineError("Cart amounts must not be negative.")
        object.__setattr__(
            self,
            "submitted_codes",
            frozenset(code.strip().upper() for code in self.submitted_codes if code),
        )


@dataclass(frozen=True)
class AppliedPromotion:
    promotion_id: uuid.UUID
    name: str
    code: str | None
    discount_amount: Decimal
    delivery_discount: Decimal
    line_allocations: Mapping[uuid.UUID, Decimal]
    exclusion_group: str | None
    priority: int
    funding: FundingSplit | None = None

    @property
    def total_discount(self) -> Decimal:
        return self.discount_amount + self.delivery_discount


@dataclass(frozen=True)
class RejectedPromotion:
    promotion_id: uuid.UUID
    name: str
    reason: str


@dataclass(frozen=True)
class PromotionEvaluation:
    currency: str
    subtotal: Decimal
    delivery_fee: Decimal
    order_discount: Decimal
    delivery_discount: Decimal
    applied: tuple[AppliedPromotion, ...]
    rejected: tuple[RejectedPromotion, ...]
    line_discounts: Mapping[uuid.UUID, Decimal]

    @property
    def total_discount(self) -> Decimal:
        return self.order_discount + self.delivery_discount

    @property
    def subtotal_after_discount(self) -> Decimal:
        return quantize_money(self.subtotal - self.order_discount, self.currency)

    @property
    def delivery_fee_after_discount(self) -> Decimal:
        return quantize_money(self.delivery_fee - self.delivery_discount, self.currency)


def _time_in_window(moment: time, start: time, end: time) -> bool:
    if start == end:
        return False
    if start < end:
        return start <= moment < end
    # Overnight window, e.g. 22:00 -> 02:00.
    return moment >= start or moment < end


def _base_for(
    promotion: PromotionDefinition, context: PromotionContext
) -> tuple[Decimal, tuple[CartLine, ...]]:
    if promotion.applies_to == "delivery":
        return context.delivery_fee, ()
    if promotion.applies_to == "order":
        return context.subtotal, context.lines
    if promotion.applies_to == "item":
        lines = tuple(
            line for line in context.lines if line.item_id in promotion.item_ids
        )
    else:  # category
        lines = tuple(
            line
            for line in context.lines
            if line.category_id is not None
            and line.category_id in promotion.category_ids
        )
    return sum((line.line_total for line in lines), zero_money(context.currency)), lines


def _allocate(
    amount: Decimal, lines: tuple[CartLine, ...], currency: str
) -> dict[uuid.UUID, Decimal]:
    """Allocate ``amount`` across lines proportionally, without losing a unit.

    The final line absorbs the rounding difference so the allocations always sum
    exactly to ``amount``.
    """
    if amount <= 0 or not lines:
        return {}
    total = sum((line.line_total for line in lines), zero_money(currency))
    if total <= 0:
        return {}
    allocations: dict[uuid.UUID, Decimal] = {}
    remaining = quantize_money(amount, currency)
    for index, line in enumerate(lines):
        if index == len(lines) - 1:
            share = remaining
        else:
            share = quantize_money(amount * line.line_total / total, currency)
            share = min(share, remaining)
        allocations[line.item_id] = share
        remaining = quantize_money(remaining - share, currency)
        if remaining <= 0 and index < len(lines) - 1:
            break
    return {key: value for key, value in allocations.items() if value > 0}


def _raw_discount(
    promotion: PromotionDefinition, base: Decimal, currency: str
) -> Decimal:
    zero = zero_money(currency)
    if base <= 0:
        return zero
    if promotion.promotion_type in {"free_delivery"}:
        amount = base
    elif promotion.promotion_type in {"percent", "delivery_percent"}:
        amount = base * (promotion.percent_off or zero) / Decimal(100)
    else:
        amount = promotion.amount_off or zero
    amount = min(amount, base)
    if promotion.max_discount_amount is not None:
        amount = min(amount, promotion.max_discount_amount)
    try:
        return clamp_money(amount, minimum=zero, maximum=base, currency=currency)
    except MoneyError as exc:  # pragma: no cover - defensive
        raise PromotionEngineError(str(exc)) from exc


def _rejection_reason(
    promotion: PromotionDefinition,
    context: PromotionContext,
    base: Decimal,
) -> str | None:
    if promotion.status != "active":
        return f"promotion is {promotion.status}"
    if promotion.currency != context.currency:
        return "currency mismatch"
    if promotion.starts_at is not None and context.now < promotion.starts_at:
        return "not started"
    if promotion.ends_at is not None and context.now >= promotion.ends_at:
        return "expired"
    if not promotion.weekday_mask & (1 << context.now.weekday()):
        return "not valid today"
    if promotion.daily_start_time and promotion.daily_end_time:
        if not _time_in_window(
            context.now.timetz().replace(tzinfo=None),
            promotion.daily_start_time,
            promotion.daily_end_time,
        ):
            return "outside the daily window"
    if promotion.store_id is not None and promotion.store_id != context.store_id:
        return "different store"
    if promotion.branch_ids and context.branch_id not in promotion.branch_ids:
        return "branch not eligible"
    if promotion.code:
        if promotion.code not in context.submitted_codes:
            return "coupon code required"
    elif not promotion.auto_apply:
        return "requires manual application"
    if context.subtotal < promotion.min_order_subtotal:
        return "minimum order not met"
    if promotion.first_order_only and not context.first_order:
        return "first order only"
    if promotion.new_customer_only and not context.new_customer:
        return "new customers only"
    if (
        promotion.min_loyalty_tier_rank is not None
        and context.loyalty_tier_rank < promotion.min_loyalty_tier_rank
    ):
        return "loyalty tier too low"
    if (
        promotion.total_redemption_limit is not None
        and context.total_redemptions.get(promotion.id, 0)
        >= promotion.total_redemption_limit
    ):
        return "campaign usage limit reached"
    if (
        promotion.per_customer_limit is not None
        and context.customer_redemptions.get(promotion.id, 0)
        >= promotion.per_customer_limit
    ):
        return "per-customer usage limit reached"
    if base <= 0:
        return "no eligible items"
    return None


def evaluate_promotions(
    promotions: tuple[PromotionDefinition, ...] | list[PromotionDefinition],
    context: PromotionContext,
) -> PromotionEvaluation:
    """Apply every eligible promotion and return the authoritative discount.

    The result never exceeds the cart subtotal or the delivery fee, so the caller
    can safely use it without a second guard (the order service still asserts a
    non-negative total).
    """
    currency = context.currency
    remaining_lines = {
        line.item_id: quantize_money(line.line_total, currency)
        for line in context.lines
    }
    remaining_delivery = quantize_money(context.delivery_fee, currency)
    applied: list[AppliedPromotion] = []
    rejected: list[RejectedPromotion] = []

    candidates: list[tuple[PromotionDefinition, Decimal, tuple[CartLine, ...]]] = []
    for promotion in promotions:
        base, lines = _base_for(promotion, context)
        reason = _rejection_reason(promotion, context, base)
        if reason is not None:
            rejected.append(
                RejectedPromotion(
                    promotion_id=promotion.id, name=promotion.name, reason=reason
                )
            )
            continue
        discount = _raw_discount(promotion, base, currency)
        if discount <= 0:
            rejected.append(
                RejectedPromotion(
                    promotion_id=promotion.id,
                    name=promotion.name,
                    reason="discount rounds to zero",
                )
            )
            continue
        candidates.append((promotion, discount, lines))

    candidates.sort(
        key=lambda item: (
            item[0].priority,
            -item[1],
            str(item[0].id),
        )
    )

    used_groups: set[str] = set()
    has_non_stackable = False
    for promotion, _discount, lines in candidates:
        if promotion.exclusion_group and promotion.exclusion_group in used_groups:
            rejected.append(
                RejectedPromotion(
                    promotion_id=promotion.id,
                    name=promotion.name,
                    reason="excluded by another applied promotion",
                )
            )
            continue
        if not promotion.stackable and applied:
            rejected.append(
                RejectedPromotion(
                    promotion_id=promotion.id,
                    name=promotion.name,
                    reason="cannot be combined with applied promotions",
                )
            )
            continue
        if has_non_stackable:
            rejected.append(
                RejectedPromotion(
                    promotion_id=promotion.id,
                    name=promotion.name,
                    reason="a non-stackable promotion is already applied",
                )
            )
            continue

        if promotion.applies_to == "delivery":
            discount = _raw_discount(promotion, remaining_delivery, currency)
            if discount <= 0:
                rejected.append(
                    RejectedPromotion(
                        promotion_id=promotion.id,
                        name=promotion.name,
                        reason="delivery fee already fully discounted",
                    )
                )
                continue
            remaining_delivery = quantize_money(remaining_delivery - discount, currency)
            funding = split_delivery_funding(
                discount,
                source=promotion.funding_source or "",
                sofra_percent=promotion.sofra_funding_percent or _PERCENT_ZERO,
                restaurant_percent=(
                    promotion.restaurant_funding_percent or _PERCENT_ZERO
                ),
                currency=currency,
            )
            applied.append(
                AppliedPromotion(
                    promotion_id=promotion.id,
                    name=promotion.name,
                    code=promotion.code,
                    discount_amount=zero_money(currency),
                    delivery_discount=discount,
                    line_allocations={},
                    exclusion_group=promotion.exclusion_group,
                    priority=promotion.priority,
                    funding=funding,
                )
            )
        else:
            eligible = tuple(
                line for line in lines if remaining_lines.get(line.item_id, 0) > 0
            )
            base = sum(
                (remaining_lines[line.item_id] for line in eligible),
                zero_money(currency),
            )
            discount = _raw_discount(promotion, base, currency)
            if discount <= 0:
                rejected.append(
                    RejectedPromotion(
                        promotion_id=promotion.id,
                        name=promotion.name,
                        reason="no remaining eligible amount",
                    )
                )
                continue
            allocations = _allocate(discount, eligible, currency)
            for item_id, share in allocations.items():
                remaining_lines[item_id] = quantize_money(
                    remaining_lines[item_id] - share, currency
                )
            applied.append(
                AppliedPromotion(
                    promotion_id=promotion.id,
                    name=promotion.name,
                    code=promotion.code,
                    discount_amount=discount,
                    delivery_discount=zero_money(currency),
                    line_allocations=allocations,
                    exclusion_group=promotion.exclusion_group,
                    priority=promotion.priority,
                )
            )

        if promotion.exclusion_group:
            used_groups.add(promotion.exclusion_group)
        if not promotion.stackable:
            has_non_stackable = True

    order_discount = quantize_money(
        sum((entry.discount_amount for entry in applied), zero_money(currency)),
        currency,
    )
    order_discount = min(order_discount, quantize_money(context.subtotal, currency))
    delivery_discount = quantize_money(
        sum((entry.delivery_discount for entry in applied), zero_money(currency)),
        currency,
    )
    delivery_discount = min(
        delivery_discount, quantize_money(context.delivery_fee, currency)
    )

    line_discounts: dict[uuid.UUID, Decimal] = {
        line.item_id: zero_money(currency) for line in context.lines
    }
    for entry in applied:
        for item_id, share in entry.line_allocations.items():
            line_discounts[item_id] = quantize_money(
                line_discounts.get(item_id, zero_money(currency)) + share, currency
            )

    return PromotionEvaluation(
        currency=currency,
        subtotal=quantize_money(context.subtotal, currency),
        delivery_fee=quantize_money(context.delivery_fee, currency),
        order_discount=order_discount,
        delivery_discount=delivery_discount,
        applied=tuple(applied),
        rejected=tuple(rejected),
        line_discounts=line_discounts,
    )
