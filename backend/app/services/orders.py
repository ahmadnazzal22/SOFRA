from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from geoalchemy2 import Geography
from geoalchemy2.elements import WKTElement
from sqlalchemy import cast, func, select, text
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.config import get_expected_test_database_name
from app.models.catalog import Branch, BranchItem, Brand, Category, Item, Menu
from app.models.identity import User
from app.models.orders import Order, OrderEvent, OrderItem
from app.models.stores import Store
from app.schemas.orders import (
    AppliedPromotionResponse,
    DeliveryBreakdownResponse,
    OrderCreateRequest,
    OrderQuoteItemResponse,
    OrderQuoteResponse,
    OrderResponse,
    OrderStatus,
)
from app.services import delivery_pricing_service
from app.services.authorization import (
    AuthorizationDenied,
    require_admin,
    require_store_permission,
)
from app.services.branch_hours import (
    branch_accepts_orders,
    evaluate_branch_open_state,
)
from app.services.customer_notifications import record_order_notification
from app.services.delivery_state import cancel_delivery_for_order
from app.services.finance.policy import NotFound, PolicyRequired
from app.services.finance.service import FinanceService
from app.services.loyalty import service as loyalty_service
from app.services.money import quantize_money, zero_money
from app.services.promotions import service as promotions_service
from app.services.promotions.engine import CartLine, PromotionEvaluation
from app.services.rate_limit import enforce_order_limits, enforce_quote_limits
from app.services.whatsapp_notifications import schedule_order_event

_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"accepted", "rejected"}),
    "accepted": frozenset({"preparing"}),
    "preparing": frozenset({"ready"}),
    "ready": frozenset({"out_for_delivery"}),
    "out_for_delivery": frozenset({"delivered", "delivery_failed"}),
    # A failed delivery is final. Reopening it is a separate administrative
    # review (app.services.delivery_exceptions.review_failure), deliberately not
    # reachable through this map, so the store status endpoint cannot retry a
    # failed trip or silently turn it into a cancellation.
    "delivery_failed": frozenset(),
    "delivered": frozenset(),
    "rejected": frozenset(),
    "cancelled": frozenset(),
}
_CANCELLABLE_AFTER_ACCEPTANCE = frozenset(
    {"accepted", "preparing", "ready", "out_for_delivery"}
)
_MAX_MONEY = Decimal("9999999.999")
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_QUOTE_TTL = timedelta(minutes=10)


_CANONICAL_TEST_DB_NAME = re.compile(r"^sofra_test(_[a-z0-9_]+)?$")
_SAFE_DB_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_TEST_DB_UNAVAILABLE = "Test orders are available only in isolated sofra_test databases."


def _is_isolated_test_db_name(db_name: object) -> bool:
    # Accept only the operator-configured isolated test database (env
    # SOFRA_TEST_DATABASE_NAME, default sofra_test) plus, under the canonical
    # default, ephemeral sofra_test_<suffix> databases used by test harnesses.
    if not isinstance(db_name, str) or not db_name:
        return False
    expected = get_expected_test_database_name()
    if not _SAFE_DB_NAME.match(expected):
        return False
    if db_name == expected:
        return True
    return expected == "sofra_test" and bool(
        re.match(r"^sofra_test_[a-z0-9_]+$", db_name)
    )


def _require_test_database(session: Session) -> None:
    db_name = session.scalar(text("SELECT current_database()"))
    if not _is_isolated_test_db_name(db_name):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_TEST_DB_UNAVAILABLE,
        )
    if _CANONICAL_TEST_DB_NAME.match(str(db_name)):
        return
    # Env-configured non-canonical test database (e.g. Neon `neondb`): fail
    # closed unless the session itself proves the expected Neon project and
    # branch through its GUCs. The same database name on a different project
    # or branch is never accepted.
    expected_project = (os.getenv("SOFRA_TEST_NEON_PROJECT_ID") or "").strip()
    expected_branch = (os.getenv("SOFRA_TEST_NEON_BRANCH_ID") or "").strip()
    if not expected_project or not expected_branch:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_TEST_DB_UNAVAILABLE,
        )
    try:
        actual_project = session.scalar(
            text("SELECT current_setting('neon.project_id', true)")
        )
        actual_branch = session.scalar(
            text("SELECT current_setting('neon.branch_id', true)")
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_TEST_DB_UNAVAILABLE,
        ) from None
    if actual_project != expected_project or actual_branch != expected_branch:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_TEST_DB_UNAVAILABLE,
        )


def _require_admin_actor(actor: User) -> None:
    """Defence in depth for callers that intentionally bypass the test-DB gate."""
    try:
        require_admin(actor)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions.",
        ) from exc


def require_customer(user: User) -> None:
    if user.global_role is None or user.global_role.key != "customer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An authenticated customer account is required.",
            # Machine-readable contract (see delivery_idempotency/courier_ops):
            # clients localize from this code instead of rendering `detail`.
            headers={"X-Sofra-Reason": "customer_account_required"},
        )


def _event_actor_type(user: User) -> str:
    if user.global_role is not None and user.global_role.key == "admin":
        return "admin"
    if user.global_role is not None and user.global_role.key == "customer":
        return "customer"
    return "store"


def _normalize_idempotency_key(key: str) -> str:
    normalized = key.strip()
    if not _IDEMPOTENCY_KEY.fullmatch(normalized):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Idempotency-Key may contain only letters, digits, dot, "
                "underscore, colon and hyphen."
            ),
        )
    return normalized


def _test_branch_query(branch_id: uuid.UUID):
    return (
        select(Branch)
        .join(Brand, Brand.id == Branch.brand_id)
        .join(Store, Store.id == Branch.store_id)
        .options(joinedload(Branch.brand), joinedload(Branch.store))
        .where(Branch.id == branch_id)
        .with_for_update(of=Branch)
    )


def _require_orderable_branch(session: Session, branch: Branch) -> None:
    """General order-eligibility gate: the branch must accept orders now.

    This is deliberately independent of ``SOFRA_ENVIRONMENT`` and of whether the
    branch is test data. Callers that price or create an order must run it after
    locking the branch row and before touching items or money; item
    availability is a separate check.
    """
    state = evaluate_branch_open_state(session, branch)
    if not branch_accepts_orders(branch, state):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The selected branch is closed and is not accepting orders.",
        )


def _validate_test_branch(session: Session, branch: Branch) -> None:
    """Validate the test-only ordering fixture and its live eligibility.

    Order routes are test-only today (``require_test_environment`` and
    ``_require_test_database``). The fixture checks below are therefore
    test-specific, but the final eligibility decision is delegated to the
    general :func:`_require_orderable_branch` gate.
    """
    if (
        not branch.is_test_data
        or not branch.brand.is_test_data
        or branch.test_data_retired
        or not branch.store.is_active
        or branch.test_service_status != "open"
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The selected branch is not active and accepting test orders.",
        )
    if (
        branch.location is None
        or branch.location_source != "synthetic_zarqa_grid_v1"
        or branch.delivery_policy_source != "test_fixture"
        or branch.delivery_radius_m is None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A valid test-only branch location and delivery radius are required."
            ),
        )
    if (
        branch.delivery_fee is not None and branch.delivery_fee < 0
    ) or branch.delivery_radius_m <= 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The test delivery configuration is invalid.",
        )
    # Order eligibility is branch-level and independent of item availability:
    # a temporary closure (or a closed schedule for a non-fixture branch) must
    # never accept an order even when every item is still available.
    _require_orderable_branch(session, branch)


def _delivery_measure(
    session: Session,
    branch: Branch,
    latitude: float,
    longitude: float,
) -> tuple[bool, float]:
    branch_point = cast(Branch.location, Geography(srid=4326))
    delivery_point = cast(
        func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326),
        Geography(srid=4326),
    )
    distance = session.scalar(
        select(func.ST_Distance(branch_point, delivery_point)).where(
            Branch.id == branch.id
        )
    )
    if distance is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The branch location cannot be used for delivery.",
        )
    return float(distance) <= branch.delivery_radius_m, float(distance)


def quote_test_delivery(
    session: Session,
    branch_id: uuid.UUID,
    latitude: float,
    longitude: float,
) -> dict[str, Any]:
    _require_test_database(session)
    branch = session.scalar(_test_branch_query(branch_id))
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    _validate_test_branch(session, branch)
    in_range, distance_m = _delivery_measure(session, branch, latitude, longitude)
    if not in_range:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The delivery location is outside this test branch's delivery radius."
            ),
        )
    return {
        "branch_id": branch.id,
        "distance_m": distance_m,
        "delivery_fee": branch.delivery_fee,
        "currency": "JOD",
        "is_test_data": True,
        "fee_source": "test_fixture",
    }


def _request_fingerprint(payload: OrderCreateRequest) -> str:
    serialized = {
        "branch_id": str(payload.branch_id),
        "items": [
            {"item_id": str(line.item_id), "quantity": line.quantity}
            for line in payload.items
        ],
        "delivery_address": payload.delivery_address,
        "latitude": format(Decimal(str(payload.latitude)), "f"),
        "longitude": format(Decimal(str(payload.longitude)), "f"),
    }
    return hashlib.sha256(
        json.dumps(serialized, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _quote_fingerprint(
    calculation: _OrderCalculation, payload: OrderCreateRequest
) -> str:
    """Fingerprint the exact server-calculated quote contents.

    This binds confirmation to the quoted prices/totals and request inputs so a
    modified or stale client quote cannot be confirmed as the same quote.
    """

    serialized = {
        "request": {
            "branch_id": str(payload.branch_id),
            "items": [
                {"item_id": str(line.item_id), "quantity": line.quantity}
                for line in payload.items
            ],
            "delivery_address": payload.delivery_address,
            "latitude": format(Decimal(str(payload.latitude)), "f"),
            "longitude": format(Decimal(str(payload.longitude)), "f"),
            "coupon_codes": list(payload.coupon_codes),
            "loyalty_points": payload.loyalty_points,
            "loyalty_reward_id": (
                str(payload.loyalty_reward_id)
                if payload.loyalty_reward_id is not None
                else None
            ),
            "referral_code": payload.referral_code,
        },
        "quote": {
            "branch_id": str(calculation.branch.id),
            "currency": calculation.currency,
            "subtotal": str(calculation.subtotal),
            "delivery_fee": str(calculation.delivery_fee),
            "delivery_fee_source": calculation.delivery.fee_source,
            "delivery_distance_m": calculation.delivery.distance_m,
            "promotion_discount": str(calculation.promotion_discount),
            "delivery_discount": str(calculation.delivery_discount),
            "loyalty_discount": str(calculation.loyalty_discount),
            "loyalty_points": calculation.loyalty_points,
            "total": str(calculation.total),
            "applied_promotions": [
                {
                    "promotion_id": str(entry.promotion_id),
                    "discount": str(entry.discount_amount),
                    "delivery_discount": str(entry.delivery_discount),
                    "funding": (
                        entry.funding.as_dict() if entry.funding is not None else None
                    ),
                }
                for entry in calculation.evaluation.applied
            ],
            "items": [
                {
                    "item_id": str(line.item.id),
                    "quantity": line.quantity,
                    "unit_price": str(line.branch_item.price),
                    "currency": line.branch_item.currency,
                    "line_total": str(line.line_total),
                    "discount": str(
                        calculation.evaluation.line_discounts.get(
                            line.item.id, zero_money(calculation.currency)
                        )
                    ),
                }
                for line in calculation.lines
            ],
        },
    }
    return hashlib.sha256(
        json.dumps(serialized, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _idempotency_lock_key(customer_id: uuid.UUID, idempotency_key: str) -> int:
    digest = hashlib.sha256(f"{customer_id}:{idempotency_key}".encode()).digest()[:8]
    return int.from_bytes(digest, byteorder="big", signed=True)


@dataclass(frozen=True)
class _QuotedOrderLine:
    branch_item: BranchItem
    item: Item
    quantity: int
    line_total: Decimal


@dataclass(frozen=True)
class _DeliveryCharge:
    fee: Decimal
    distance_m: int | None
    fee_source: str
    breakdown: dict[str, Any] | None
    policy_id: uuid.UUID | None
    zone_name: str | None = None


@dataclass(frozen=True)
class _OrderCalculation:
    branch: Branch
    currency: str
    subtotal: Decimal
    delivery_fee: Decimal
    promotion_discount: Decimal
    delivery_discount: Decimal
    loyalty_discount: Decimal
    loyalty_points: int
    loyalty_reward_id: uuid.UUID | None
    total: Decimal
    lines: tuple[_QuotedOrderLine, ...]
    evaluation: PromotionEvaluation
    delivery: _DeliveryCharge


def _delivery_charge(
    session: Session,
    branch: Branch,
    customer: User,
    payload: OrderCreateRequest,
    subtotal: Decimal,
) -> _DeliveryCharge:
    """Resolve the server-authoritative delivery fee for this cart.

    A configured pricing policy always wins. The fixed test-fixture fee is only
    a fallback for the seeded test catalog, which keeps existing test orders
    working without inventing a production fee.
    """
    if delivery_pricing_service.resolve_policy(session, branch) is not None:
        result = delivery_pricing_service.quote(
            session,
            branch_id=branch.id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            subtotal=subtotal,
            customer_id=customer.id,
        )
        if result.breakdown is None:  # pragma: no cover - defensive
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The delivery fee could not be calculated.",
            )
        return _DeliveryCharge(
            fee=result.breakdown.total_fee,
            distance_m=result.distance_m,
            fee_source=result.fee_source,
            breakdown=result.breakdown.as_dict(),
            policy_id=result.policy.id if result.policy is not None else None,
            zone_name=result.zone.name if result.zone is not None else None,
        )
    if branch.delivery_fee is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Delivery pricing is not configured for this branch.",
        )
    in_range, distance_m = _delivery_measure(
        session, branch, payload.latitude, payload.longitude
    )
    if not in_range:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The delivery location is outside this test branch's delivery radius."
            ),
        )
    fixed_fee = quantize_money(branch.delivery_fee, "JOD")
    rounded_distance = int(round(distance_m))
    return _DeliveryCharge(
        fee=fixed_fee,
        distance_m=rounded_distance,
        fee_source="test_fixture",
        breakdown={
            "currency": "JOD",
            "distance_m": rounded_distance,
            "distance_km": str(Decimal(rounded_distance) / Decimal(1000)),
            "distance_basis": "straight_line",
            "base_fee": str(fixed_fee),
            "included_distance_m": 0,
            "chargeable_distance_m": 0,
            "per_km_fee": "0.000",
            "distance_charge": "0.000",
            "fuel_adjustment": "0.000",
            "zone_name": None,
            "zone_multiplier": "1.000",
            "zone_adjustment": "0.000",
            "subtotal_before_clamp": str(fixed_fee),
            "min_fee": str(fixed_fee),
            "max_fee": str(fixed_fee),
            "total_fee": str(fixed_fee),
            "free_delivery_applied": False,
            "clamped": False,
            "applied_rule": "test_fixture",
            "notes": ["Test fixture delivery fee."],
        },
        policy_id=None,
    )


def _calculate_order(
    session: Session, customer: User, payload: OrderCreateRequest
) -> _OrderCalculation:
    branch = session.scalar(_test_branch_query(payload.branch_id))
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    _validate_test_branch(session, branch)

    item_ids = [line.item_id for line in payload.items]
    rows = session.execute(
        select(BranchItem, Item, Category, Menu)
        .join(Item, Item.id == BranchItem.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(
            BranchItem.branch_id == branch.id,
            BranchItem.item_id.in_(item_ids),
            BranchItem.is_available.is_(True),
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            Menu.branch_id == branch.id,
        )
        .order_by(BranchItem.item_id)
        .with_for_update(of=BranchItem)
    ).all()
    rows_by_item_id = {
        branch_item.item_id: (branch_item, item) for branch_item, item, _, _ in rows
    }
    if len(rows_by_item_id) != len(item_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="One or more items are unavailable at the selected branch.",
        )

    currency_set = {rows_by_item_id[item_id][0].currency for item_id in item_ids}
    if len(currency_set) != 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Items with different currencies cannot be placed in one order.",
        )
    currency = currency_set.pop()
    if currency != "JOD":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The test delivery fee is denominated in JOD; items in another "
                "currency cannot be included."
            ),
        )

    quantities = {line.item_id: line.quantity for line in payload.items}
    lines = tuple(
        _QuotedOrderLine(
            branch_item=rows_by_item_id[item_id][0],
            item=rows_by_item_id[item_id][1],
            quantity=quantities[item_id],
            line_total=rows_by_item_id[item_id][0].price * quantities[item_id],
        )
        for item_id in item_ids
    )
    subtotal = sum((line.line_total for line in lines), Decimal("0"))
    delivery = _delivery_charge(session, branch, customer, payload, subtotal)
    cart_lines = tuple(
        CartLine(
            item_id=line.item.id,
            category_id=line.item.category_id,
            quantity=line.quantity,
            unit_price=line.branch_item.price,
            line_total=line.line_total,
        )
        for line in lines
    )
    evaluation = promotions_service.evaluate_for_order(
        session,
        customer=customer,
        branch=branch,
        lines=cart_lines,
        subtotal=subtotal,
        delivery_fee=delivery.fee,
        submitted_codes=payload.coupon_codes,
        currency=currency,
    )
    promotion_discount = evaluation.order_discount
    delivery_fee = evaluation.delivery_fee_after_discount
    subtotal_after_promotions = quantize_money(subtotal - promotion_discount, currency)
    loyalty_points = 0
    loyalty_discount = zero_money(currency)
    if payload.loyalty_points or payload.loyalty_reward_id is not None:
        (
            loyalty_points,
            loyalty_discount,
            _reward,
            _maximum,
        ) = loyalty_service.preview_redemption(
            session,
            customer,
            requested_points=payload.loyalty_points,
            reward_id=payload.loyalty_reward_id,
            subtotal_after_promotions=subtotal_after_promotions,
            store_id=branch.store_id,
            currency=currency,
        )
    total = quantize_money(
        subtotal_after_promotions - loyalty_discount + delivery_fee, currency
    )
    if subtotal > _MAX_MONEY or total > _MAX_MONEY:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The order total exceeds the supported monetary precision.",
        )
    if total < 0:  # pragma: no cover - guarded by the discount clamps
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The order total cannot be negative.",
        )
    return _OrderCalculation(
        branch=branch,
        currency=currency,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        promotion_discount=promotion_discount,
        delivery_discount=evaluation.delivery_discount,
        loyalty_discount=loyalty_discount,
        loyalty_points=loyalty_points,
        loyalty_reward_id=payload.loyalty_reward_id,
        total=total,
        lines=lines,
        evaluation=evaluation,
        delivery=delivery,
    )


def _load_order(session: Session, order_id: uuid.UUID) -> Order | None:
    return session.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == order_id)
    )


def _delivery_breakdown_response(
    delivery: _DeliveryCharge,
) -> DeliveryBreakdownResponse | None:
    breakdown = delivery.breakdown
    if not breakdown:
        return None
    return DeliveryBreakdownResponse(
        currency=breakdown.get("currency", "JOD"),
        distance_m=int(breakdown.get("distance_m", delivery.distance_m or 0)),
        distance_km=Decimal(str(breakdown.get("distance_km", "0"))),
        distance_basis=breakdown.get("distance_basis", "straight_line"),
        base_fee=Decimal(str(breakdown.get("base_fee", "0"))),
        included_distance_m=int(breakdown.get("included_distance_m", 0)),
        chargeable_distance_m=int(breakdown.get("chargeable_distance_m", 0)),
        per_km_fee=Decimal(str(breakdown.get("per_km_fee", "0"))),
        distance_charge=Decimal(str(breakdown.get("distance_charge", "0"))),
        fuel_adjustment=Decimal(str(breakdown.get("fuel_adjustment", "0"))),
        zone_name=delivery.zone_name,
        zone_multiplier=Decimal(str(breakdown.get("zone_multiplier", "1"))),
        zone_adjustment=Decimal(str(breakdown.get("zone_adjustment", "0"))),
        subtotal_before_clamp=Decimal(str(breakdown.get("subtotal_before_clamp", "0"))),
        min_fee=Decimal(str(breakdown.get("min_fee", "0"))),
        max_fee=(
            Decimal(str(breakdown["max_fee"]))
            if breakdown.get("max_fee") is not None
            else None
        ),
        total_fee=Decimal(str(breakdown.get("total_fee", "0"))),
        free_delivery_applied=bool(breakdown.get("free_delivery_applied", False)),
        clamped=bool(breakdown.get("clamped", False)),
        notes=[str(note) for note in breakdown.get("notes", [])],
    )


def order_response(order: Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        customer_id=order.customer_id,
        branch_id=order.branch_id,
        store_id=order.store_id,
        status=order.status,
        payment_status=order.payment_status,
        currency=order.currency,
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        delivery_fee_source=order.delivery_fee_source,
        promotion_discount=order.promotion_discount,
        delivery_discount=order.delivery_discount,
        loyalty_discount=order.loyalty_discount,
        discount_total=order.discount_total,
        loyalty_points_redeemed=order.loyalty_points_redeemed,
        coupon_code=order.coupon_code,
        delivery_distance_m=order.delivery_distance_m,
        delivery_fee_breakdown=order.delivery_fee_breakdown,
        promotion_snapshot=order.promotion_snapshot,
        total=order.total,
        delivery_address=order.delivery_address,
        latitude=order.latitude,
        longitude=order.longitude,
        is_test_order=order.is_test_order,
        cancel_request_by=order.cancel_request_by,
        cancel_request_status=order.cancel_request_status,
        cancel_request_reason=order.cancel_request_reason,
        created_at=order.created_at,
        updated_at=order.updated_at,
        items=order.items,
        events=order.events,
    )


def _append_event(
    session: Session,
    order: Order,
    actor: User,
    actor_type: str,
    event_type: str,
    previous_status: str | None,
    new_status: str,
    reason: str | None = None,
) -> None:
    session.add(
        OrderEvent(
            order_id=order.id,
            actor_user_id=actor.id,
            actor_type=actor_type,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            reason=reason,
            created_at=func.clock_timestamp(),
        )
    )


def create_order(
    session: Session,
    customer: User,
    payload: OrderCreateRequest,
    idempotency_key: str,
    expected_total: Decimal | None = None,
    quote_fingerprint: str | None = None,
    quote_expires_at: datetime | None = None,
) -> OrderResponse:
    _require_test_database(session)
    require_customer(customer)
    idempotency_key = _normalize_idempotency_key(idempotency_key)

    request_hash = _request_fingerprint(payload)
    # A replay is answered from the existing row below, before this limit is
    # evaluated, so a client retrying the same key is never throttled.

    session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": _idempotency_lock_key(customer.id, idempotency_key)},
    )
    existing = session.scalar(
        select(Order)
        .where(
            Order.customer_id == customer.id,
            Order.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This Idempotency-Key was already used with a different request."
                ),
            )
        loaded = _load_order(session, existing.id)
        if loaded is None:
            raise HTTPException(
                status_code=500, detail="The existing order is unavailable."
            )
        return order_response(loaded)

    enforce_order_limits(session, customer.id)
    calculation = _calculate_order(session, customer, payload)
    if expected_total is not None and expected_total != calculation.total:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The quoted total changed. Request a new quote before confirming.",
        )
    if quote_fingerprint is not None:
        current_fingerprint = _quote_fingerprint(calculation, payload)
        if quote_fingerprint.strip() != current_fingerprint:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "The quote is no longer valid. Request a new quote "
                    "before confirming."
                ),
            )
    if quote_expires_at is not None:
        expires_at = quote_expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The quote has expired. Request a new quote before confirming.",
            )
    branch = calculation.branch
    # Attribution is validated against the customer's order history, so it must
    # happen before this order row exists.
    if payload.referral_code:
        loyalty_service.attribute_referral(session, customer, payload.referral_code)
    subtotal_after_promotions = quantize_money(
        calculation.subtotal - calculation.promotion_discount,
        calculation.currency,
    )
    snapshot = promotions_service.promotion_snapshot(calculation.evaluation)
    snapshot["loyalty"] = {
        "points_redeemed": calculation.loyalty_points,
        "discount": str(calculation.loyalty_discount),
        "reward_id": (
            str(calculation.loyalty_reward_id)
            if calculation.loyalty_reward_id is not None
            else None
        ),
    }
    snapshot["coupon_codes"] = list(payload.coupon_codes)
    discount_total = quantize_money(
        calculation.promotion_discount + calculation.loyalty_discount,
        calculation.currency,
    )

    order = Order(
        customer_id=customer.id,
        branch_id=branch.id,
        store_id=branch.store_id,
        status="pending",
        payment_status="unpaid",
        currency=calculation.currency,
        subtotal=calculation.subtotal,
        delivery_fee=calculation.delivery_fee,
        promotion_discount=calculation.promotion_discount,
        delivery_discount=calculation.delivery_discount,
        loyalty_discount=calculation.loyalty_discount,
        discount_total=discount_total,
        loyalty_points_redeemed=calculation.loyalty_points,
        coupon_code=(payload.coupon_codes[0] if payload.coupon_codes else None),
        delivery_distance_m=calculation.delivery.distance_m,
        delivery_pricing_policy_id=calculation.delivery.policy_id,
        delivery_fee_breakdown=calculation.delivery.breakdown,
        promotion_snapshot=snapshot,
        total=calculation.total,
        delivery_address=payload.delivery_address,
        latitude=Decimal(str(payload.latitude)),
        longitude=Decimal(str(payload.longitude)),
        delivery_location=WKTElement(
            f"POINT({payload.longitude} {payload.latitude})", srid=4326
        ),
        delivery_fee_source=calculation.delivery.fee_source,
        is_test_order=True,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    session.add(order)
    session.flush()
    for line in calculation.lines:
        session.add(
            OrderItem(
                order_id=order.id,
                item_id=line.item.id,
                item_name=line.item.name,
                item_description=line.item.description,
                quantity=line.quantity,
                unit_price=line.branch_item.price,
                currency=line.branch_item.currency,
                line_total=line.line_total,
                discount_amount=calculation.evaluation.line_discounts.get(
                    line.item.id, zero_money(calculation.currency)
                ),
            )
        )
    promotions_service.record_redemptions(
        session,
        order=order,
        evaluation=calculation.evaluation,
        customer=customer,
        submitted_codes=payload.coupon_codes,
    )
    if payload.loyalty_reward_id is not None:
        loyalty_service.redeem_reward_for_order(
            session,
            customer,
            order_id=order.id,
            reward_id=payload.loyalty_reward_id,
            subtotal_after_promotions=subtotal_after_promotions,
            currency=calculation.currency,
        )
    elif calculation.loyalty_points:
        loyalty_service.redeem_for_order(
            session,
            customer,
            order_id=order.id,
            requested_points=calculation.loyalty_points,
            subtotal_after_promotions=subtotal_after_promotions,
            currency=calculation.currency,
        )
    _append_event(
        session,
        order,
        customer,
        "customer",
        "status_transition",
        None,
        "pending",
    )
    session.flush()
    loaded = _load_order(session, order.id)
    if loaded is None:
        raise HTTPException(status_code=500, detail="The order could not be loaded.")
    # Buffered on the session: the outbox write happens only after this
    # transaction commits, so a rollback never notifies a customer about an
    # order that does not exist.
    schedule_order_event(
        session,
        "order_created",
        order_id=str(order.id),
        recipient_phone=customer.phone_e164,
        variables={"order_id": str(order.id)},
        idempotency_key=f"order-created:{order.id}",
    )
    # Same transaction, same idempotency key: the customer's inbox row survives
    # exactly when the order does, and a retried request writes it once.
    record_order_notification(
        session,
        order=order,
        event_type="order_created",
        dedupe_key=f"order-created:{order.id}",
    )
    return order_response(loaded)


def quote_order(
    session: Session, customer: User, payload: OrderCreateRequest
) -> OrderQuoteResponse:
    _require_test_database(session)
    require_customer(customer)
    enforce_quote_limits(session, customer.id)
    calculation = _calculate_order(session, customer, payload)
    subtotal_after_promotions = quantize_money(
        calculation.subtotal - calculation.promotion_discount,
        calculation.currency,
    )
    _points, _value, _reward, maximum_points = loyalty_service.preview_redemption(
        session,
        customer,
        requested_points=0,
        subtotal_after_promotions=subtotal_after_promotions,
        store_id=calculation.branch.store_id,
        currency=calculation.currency,
    )
    issued_at = datetime.now(timezone.utc)
    return OrderQuoteResponse(
        branch_id=calculation.branch.id,
        currency=calculation.currency,
        subtotal=calculation.subtotal,
        delivery_fee=calculation.delivery_fee,
        promotion_discount=calculation.promotion_discount,
        delivery_discount=calculation.delivery_discount,
        loyalty_discount=calculation.loyalty_discount,
        discount_total=quantize_money(
            calculation.promotion_discount + calculation.loyalty_discount,
            calculation.currency,
        ),
        loyalty_points_redeemed=calculation.loyalty_points,
        delivery_distance_m=calculation.delivery.distance_m,
        delivery_breakdown=_delivery_breakdown_response(calculation.delivery),
        applied_promotions=[
            AppliedPromotionResponse(
                promotion_id=entry.promotion_id,
                name=entry.name,
                code=entry.code,
                discount_amount=entry.discount_amount,
                delivery_discount=entry.delivery_discount,
            )
            for entry in calculation.evaluation.applied
        ],
        loyalty_points_balance=loyalty_service.points_balance(session, customer.id),
        max_redeemable_points=maximum_points,
        total=calculation.total,
        delivery_fee_source=calculation.delivery.fee_source,
        is_test_order=True,
        items=[
            OrderQuoteItemResponse(
                item_id=line.item.id,
                item_name=line.item.name,
                quantity=line.quantity,
                unit_price=line.branch_item.price,
                currency=line.branch_item.currency,
                line_total=line.line_total,
                discount_amount=calculation.evaluation.line_discounts.get(
                    line.item.id, zero_money(calculation.currency)
                ),
            )
            for line in calculation.lines
        ],
        quote_fingerprint=_quote_fingerprint(calculation, payload),
        issued_at=issued_at,
        expires_at=issued_at + _QUOTE_TTL,
    )


def get_customer_order(
    session: Session, customer: User, order_id: uuid.UUID
) -> OrderResponse:
    _require_test_database(session)
    require_customer(customer)
    order = _load_order(session, order_id)
    if order is None or order.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order_response(order)


def list_customer_orders(
    session: Session, customer: User, offset: int, limit: int
) -> list[OrderResponse]:
    _require_test_database(session)
    require_customer(customer)
    orders = session.scalars(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.customer_id == customer.id)
        .order_by(Order.created_at.desc(), Order.id)
        .offset(offset)
        .limit(limit)
    )
    return [order_response(order) for order in orders]


def _store_order(
    session: Session,
    order_id: uuid.UUID,
    actor: User,
    permission_key: str = "orders.manage",
) -> Order:
    order = session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    try:
        require_store_permission(session, actor, order.store_id, permission_key)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc
    return order


def get_store_order(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    *,
    enforce_test_database: bool = True,
) -> OrderResponse:
    if enforce_test_database:
        _require_test_database(session)
    else:
        _require_admin_actor(actor)
    order = _store_order(session, order_id, actor, "orders.read")
    loaded = _load_order(session, order.id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order_response(loaded)


def list_store_orders(
    session: Session,
    actor: User,
    store_id: uuid.UUID,
    offset: int,
    limit: int,
) -> list[OrderResponse]:
    _require_test_database(session)
    try:
        require_store_permission(session, actor, store_id, "orders.read")
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc
    orders = session.scalars(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.store_id == store_id)
        .order_by(Order.created_at.desc(), Order.id)
        .offset(offset)
        .limit(limit)
    )
    return [order_response(order) for order in orders]


def _reverse_order_benefits(
    session: Session,
    order: Order,
    *,
    reason: str,
    actor: User,
    reverse_loyalty: bool = True,
) -> None:
    """Reverse promotions and, when approved, pre-award loyalty movements.

    Customer-caused cancellations open an admin review instead of withdrawing
    points while that review is pending; promotion reversal remains idempotent.
    """
    promotions_service.reverse_promotions(
        session, order, reason=reason, actor_user_id=actor.id
    )
    if reverse_loyalty:
        loyalty_service.reverse_for_order(
            session, order, reason=reason, actor_user_id=actor.id
        )


def update_order_status(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    new_status: OrderStatus,
    reason: str | None,
    *,
    enforce_test_database: bool = True,
) -> OrderResponse:
    if enforce_test_database:
        _require_test_database(session)
    else:
        _require_admin_actor(actor)
    order = _store_order(session, order_id, actor)
    if order.cancel_request_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Resolve the pending cancellation request before changing order status."
            ),
        )
    if new_status not in _STATUS_TRANSITIONS[order.status]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Transition from '{order.status}' to '{new_status}' is not allowed."
            ),
        )
    previous_status = order.status
    order.status = new_status
    if new_status == "delivered":
        loyalty_service.earn_for_order(session, order, actor_user_id=actor.id)
        # Best-effort commission accrual: only when a matching active rule exists.
        # Idempotent per order; never blocks delivery status on missing policy.
        try:
            FinanceService(session, actor=actor.id.hex).accrue_commission(order.id)
        except (PolicyRequired, NotFound):
            pass
    elif new_status == "rejected":
        _reverse_order_benefits(
            session, order, reason=reason or "Order rejected.", actor=actor
        )
        # Rejecting ends the trip: an already assigned courier must be released
        # instead of keeping a live delivery for a rejected order.
        cancel_delivery_for_order(session, order.id)
    _append_event(
        session,
        order,
        actor,
        _event_actor_type(actor),
        "status_transition",
        previous_status=previous_status,
        new_status=order.status,
        reason=reason,
    )
    session.flush()
    customer = session.get(User, order.customer_id)
    if customer is not None:
        event_type = None
        if new_status == "accepted":
            event_type = "order_accepted"
        elif new_status == "rejected":
            event_type = "order_rejected"
        elif new_status in {"preparing", "ready", "out_for_delivery", "delivered"}:
            event_type = "order_status_update"
        if event_type is not None:
            schedule_order_event(
                session,
                event_type,
                order_id=str(order.id),
                recipient_phone=customer.phone_e164,
                variables={"order_id": str(order.id), "status": new_status},
                idempotency_key=f"order-status:{order.id}:{new_status}",
            )
            record_order_notification(
                session,
                order=order,
                event_type=event_type,
                status_value=new_status,
                dedupe_key=f"order-status:{order.id}:{new_status}",
            )
    loaded = _load_order(session, order.id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order_response(loaded)


def _customer_order(session: Session, actor: User, order_id: uuid.UUID) -> Order:
    require_customer(actor)
    order = session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None or order.customer_id != actor.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


def _response_for_order(session: Session, order: Order) -> OrderResponse:
    session.flush()
    loaded = _load_order(session, order.id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order_response(loaded)


def cancel_or_request_cancellation(
    session: Session,
    customer: User,
    order_id: uuid.UUID,
    reason: str | None,
) -> OrderResponse:
    _require_test_database(session)
    order = _customer_order(session, customer, order_id)
    if order.status == "pending":
        previous_status = order.status
        order.status = "cancelled"
        cancellation_reason = reason or ""
        _reverse_order_benefits(
            session,
            order,
            reason=cancellation_reason or "Cancelled by customer.",
            actor=customer,
            reverse_loyalty=False,
        )
        loyalty_service.open_admin_review_for_order(
            session,
            order,
            reason=cancellation_reason,
            actor_user_id=customer.id,
            source="customer_cancellation_before_acceptance",
        )
        cancel_delivery_for_order(session, order.id)
        _append_event(
            session,
            order,
            customer,
            "customer",
            "status_transition",
            previous_status,
            "cancelled",
            reason,
        )
        schedule_order_event(
            session,
            "order_cancelled",
            order_id=str(order.id),
            recipient_phone=customer.phone_e164,
            variables={
                "order_id": str(order.id),
                "reason": reason or "Cancelled by customer.",
            },
            idempotency_key=f"order-cancelled:{order.id}",
        )
        record_order_notification(
            session,
            order=order,
            event_type="order_cancelled",
            dedupe_key=f"order-cancelled:{order.id}",
        )
        return _response_for_order(session, order)
    if order.status not in _CANCELLABLE_AFTER_ACCEPTANCE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order can no longer be cancelled.",
        )
    if order.cancel_request_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A cancellation request is already awaiting a decision.",
        )
    normalized_reason = (reason or "").strip()
    if not normalized_reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A reason is required to request cancellation after acceptance.",
        )
    order.cancel_request_by = "customer"
    order.cancel_request_status = "pending"
    order.cancel_request_reason = normalized_reason
    order.cancel_request_created_at = func.now()
    loyalty_service.open_admin_review_for_order(
        session,
        order,
        reason=normalized_reason,
        actor_user_id=customer.id,
        source="customer_cancellation_after_acceptance",
    )
    _append_event(
        session,
        order,
        customer,
        "customer",
        "cancellation_requested",
        order.status,
        order.status,
        normalized_reason,
    )
    return _response_for_order(session, order)


def request_store_cancellation(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    reason: str,
) -> OrderResponse:
    _require_test_database(session)
    order = _store_order(session, order_id, actor)
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A reason is required to request cancellation.",
        )
    if order.status not in _CANCELLABLE_AFTER_ACCEPTANCE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The store can request cancellation only after the order is accepted."
            ),
        )
    if order.cancel_request_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A cancellation request is already awaiting a decision.",
        )
    order.cancel_request_by = "store"
    order.cancel_request_status = "pending"
    order.cancel_request_reason = normalized_reason
    order.cancel_request_created_at = func.now()
    _append_event(
        session,
        order,
        actor,
        _event_actor_type(actor),
        "cancellation_requested",
        order.status,
        order.status,
        normalized_reason,
    )
    return _response_for_order(session, order)


def decide_cancellation_request(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    decision: str,
    reason: str | None,
) -> OrderResponse:
    _require_test_database(session)
    order = session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.cancel_request_status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="There is no pending cancellation request.",
        )
    if order.cancel_request_by == "customer":
        try:
            require_store_permission(session, actor, order.store_id, "orders.manage")
        except AuthorizationDenied as exc:
            raise HTTPException(
                status_code=403, detail="Insufficient permissions."
            ) from exc
        actor_type = _event_actor_type(actor)
    elif order.cancel_request_by == "store":
        require_customer(actor)
        if order.customer_id != actor.id:
            raise HTTPException(status_code=404, detail="Order not found.")
        actor_type = "customer"
    else:
        raise HTTPException(
            status_code=409, detail="The cancellation request is invalid."
        )

    previous_status = order.status
    if decision == "approved" and order.status not in _CANCELLABLE_AFTER_ACCEPTANCE:
        # The order already reached a final state (delivered/rejected/cancelled).
        # Approving here would rewrite history, so refuse instead.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order has already reached a final state.",
        )
    order.cancel_request_status = decision
    if decision == "approved":
        order.status = "cancelled"
        _reverse_order_benefits(
            session,
            order,
            reason=reason or "Cancellation approved.",
            actor=actor,
            reverse_loyalty=order.cancel_request_by != "customer",
        )
        # Keep the delivery row consistent with the cancelled order in the same
        # transaction; the courier must stop seeing it as an active trip.
        cancel_delivery_for_order(session, order.id)
    _append_event(
        session,
        order,
        actor,
        actor_type,
        "cancellation_decision",
        previous_status,
        order.status,
        reason,
    )
    if decision == "approved":
        _append_event(
            session,
            order,
            actor,
            actor_type,
            "status_transition",
            previous_status,
            "cancelled",
            order.cancel_request_reason,
        )
        cust = session.get(User, order.customer_id)
        if cust is not None:
            schedule_order_event(
                session,
                "order_cancelled",
                order_id=str(order.id),
                recipient_phone=cust.phone_e164,
                variables={
                    "order_id": str(order.id),
                    "reason": order.cancel_request_reason or "",
                },
                idempotency_key=f"order-cancelled:{order.id}",
            )
            # The approved-cancellation path shares the key with the direct
            # cancellation path, so only one inbox row can exist per order.
            record_order_notification(
                session,
                order=order,
                event_type="order_cancelled",
                dedupe_key=f"order-cancelled:{order.id}",
            )
    return _response_for_order(session, order)
