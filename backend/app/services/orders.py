from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from geoalchemy2 import Geography
from geoalchemy2.elements import WKTElement
from sqlalchemy import cast, func, select, text
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.catalog import Branch, BranchItem, Brand, Category, Item, Menu
from app.models.identity import User
from app.models.ordering import Delivery
from app.models.orders import Order, OrderEvent, OrderItem
from app.models.stores import Store
from app.schemas.orders import (
    OrderCreateRequest,
    OrderQuoteItemResponse,
    OrderQuoteResponse,
    OrderResponse,
    OrderStatus,
)
from app.services.restaurant_claims import is_operational
from app.services.authorization import AuthorizationDenied, require_store_permission

_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"accepted", "rejected"}),
    "accepted": frozenset({"preparing"}),
    "preparing": frozenset({"ready"}),
    "ready": frozenset({"out_for_delivery"}),
    "out_for_delivery": frozenset({"delivered"}),
    "delivered": frozenset(),
    "rejected": frozenset(),
    "cancelled": frozenset(),
}
_CANCELLABLE_AFTER_ACCEPTANCE = frozenset(
    {"accepted", "preparing", "ready", "out_for_delivery"}
)
_MAX_MONEY = Decimal("9999999.999")
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _require_test_database(session: Session) -> None:
    """Legacy guard for the assistant's test-only tool surface.

    Customer ordering no longer uses it: real orders are validated against
    live Store/Branch state instead of a database-name allowlist.
    """
    if session.scalar(text("SELECT current_database()")) != "sofra_test":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Test orders are available only in sofra_test.",
        )


def require_customer(user: User) -> None:
    if user.global_role is None or user.global_role.key != "customer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="An authenticated customer account is required.",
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


def _branch_query(branch_id: uuid.UUID):
    return (
        select(Branch)
        .join(Brand, Brand.id == Branch.brand_id)
        .join(Store, Store.id == Branch.store_id)
        .options(joinedload(Branch.brand), joinedload(Branch.store))
        .where(Branch.id == branch_id)
        .with_for_update(of=Branch)
    )


def _validate_branch(branch: Branch) -> None:
    """Validate the branch/store state required to accept a real order.

    Fixture branches keep the stricter synthetic-source checks used by the
    seeded test catalog. Verified production branches must be approved, active
    and have an explicit delivery configuration. In both cases an unverified /
    rejected branch can never receive orders.
    """
    if not branch.store.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This restaurant is not currently accepting orders.",
        )
    if branch.test_data_retired or branch.review_status == "rejected":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The selected branch is not active.",
        )
    if branch.is_test_data:
        if (
            not branch.brand.is_test_data
            or branch.test_service_status != "open"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The selected branch is not active and accepting orders.",
            )
        if (
            branch.location_source != "synthetic_zarqa_grid_v1"
            or branch.delivery_policy_source != "test_fixture"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The test branch delivery configuration is invalid.",
            )
    else:
        if (
            branch.review_status != "approved"
            or branch.data_verification_status != "verified"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "This branch is not verified yet, so ordering is disabled. "
                    "The restaurant must complete review first."
                ),
            )
    # Unclaimed-restaurant policy: ordering stays disabled until that specific
    # branch's data is verified. An ingested discovery record is 'unverified'
    # and therefore cannot be ordered from, even if a store row exists.
    if not is_operational(branch):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This branch is not verified yet, so ordering is disabled. "
                "The restaurant must complete the claim and verification "
                "process first."
            ),
        )
    if (
        branch.location is None
        or branch.delivery_policy_source is None
        or branch.delivery_fee is None
        or branch.delivery_radius_m is None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A branch location, delivery radius and delivery fee are required.",
        )
    if branch.delivery_fee < 0 or branch.delivery_radius_m <= 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The branch delivery configuration is invalid.",
        )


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
    branch = session.scalar(_branch_query(branch_id))
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    _validate_branch(branch)
    in_range, distance_m = _delivery_measure(
        session, branch, latitude, longitude
    )
    if not in_range:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The delivery location is outside this test branch's "
                "delivery radius."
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
        "payment_method": payload.payment_method,
        "customer_phone_e164": payload.customer_phone_e164,
        "customer_note": payload.customer_note,
        "delivery_address": payload.delivery_address,
        "latitude": format(Decimal(str(payload.latitude)), "f"),
        "longitude": format(Decimal(str(payload.longitude)), "f"),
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
class _OrderCalculation:
    branch: Branch
    currency: str
    subtotal: Decimal
    total: Decimal
    delivery_distance_m: float
    lines: tuple[_QuotedOrderLine, ...]


def _calculate_order(
    session: Session, payload: OrderCreateRequest
) -> _OrderCalculation:
    branch = session.scalar(_branch_query(payload.branch_id))
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    _validate_branch(branch)
    in_range, distance_m = _delivery_measure(
        session, branch, payload.latitude, payload.longitude
    )
    if not in_range:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The delivery location is outside this test branch's "
                "delivery radius."
            ),
        )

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
        branch_item.item_id: (branch_item, item)
        for branch_item, item, _, _ in rows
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
    total = subtotal + branch.delivery_fee
    if subtotal > _MAX_MONEY or total > _MAX_MONEY:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The order total exceeds the supported monetary precision.",
        )
    return _OrderCalculation(
        branch=branch,
        currency=currency,
        subtotal=subtotal,
        total=total,
        delivery_distance_m=distance_m,
        lines=lines,
    )


def _load_order(session: Session, order_id: uuid.UUID) -> Order | None:
    return session.scalar(
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.events),
            selectinload(Order.delivery).selectinload(Delivery.courier),
        )
        .where(Order.id == order_id)
    )


def order_response(order: Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        customer_id=order.customer_id,
        branch_id=order.branch_id,
        store_id=order.store_id,
        status=order.status,
        payment_status=order.payment_status,
        payment_method=order.payment_method,
        customer_phone_e164=order.customer_phone_e164,
        customer_note=order.customer_note,
        currency=order.currency,
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        delivery_fee_source=order.delivery_fee_source,
        total=order.total,
        delivery_address=order.delivery_address,
        latitude=order.latitude,
        longitude=order.longitude,
        delivery_status=(
            order.delivery.status if order.delivery is not None else None
        ),
        is_test_order=order.is_test_order,
        cancel_request_by=order.cancel_request_by,
        cancel_request_status=order.cancel_request_status,
        cancel_request_reason=order.cancel_request_reason,
        created_at=order.created_at,
        updated_at=order.updated_at,
        items=order.items,
        events=order.events,
    )


def append_order_event(
    session: Session,
    order: Order,
    actor: User | None,
    actor_type: str,
    event_type: str,
    previous_status: str | None,
    new_status: str,
    reason: str | None = None,
    event_metadata: dict[str, object] | None = None,
) -> None:
    """Append one audit row. Callers must hold the order row lock."""

    session.add(
        OrderEvent(
            order_id=order.id,
            actor_user_id=actor.id if actor is not None else None,
            actor_type=actor_type,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            reason=reason,
            event_metadata=event_metadata,
            created_at=func.clock_timestamp(),
        )
    )


_append_event = append_order_event


def create_order(
    session: Session,
    customer: User,
    payload: OrderCreateRequest,
    idempotency_key: str,
    expected_total: Decimal | None = None,
) -> OrderResponse:
    require_customer(customer)
    idempotency_key = _normalize_idempotency_key(idempotency_key)

    request_hash = _request_fingerprint(payload)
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
                    "This Idempotency-Key was already used with a different "
                    "request."
                ),
            )
        loaded = _load_order(session, existing.id)
        if loaded is None:
            raise HTTPException(
                status_code=500, detail="The existing order is unavailable."
            )
        return order_response(loaded)

    calculation = _calculate_order(session, payload)
    if (
        expected_total is not None
        and expected_total != calculation.total
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The quoted total changed. Request a new quote before confirming.",
        )
    branch = calculation.branch

    order = Order(
        customer_id=customer.id,
        branch_id=branch.id,
        store_id=branch.store_id,
        status="pending",
        payment_status="unpaid",
        currency=calculation.currency,
        subtotal=calculation.subtotal,
        delivery_fee=branch.delivery_fee,
        total=calculation.total,
        payment_method=payload.payment_method,
        customer_phone_e164=(
            payload.customer_phone_e164 or customer.phone_e164
        ),
        customer_note=payload.customer_note,
        delivery_address=payload.delivery_address,
        latitude=Decimal(str(payload.latitude)),
        longitude=Decimal(str(payload.longitude)),
        delivery_location=WKTElement(
            f"POINT({payload.longitude} {payload.latitude})", srid=4326
        ),
        delivery_fee_source=(
            branch.delivery_policy_source
            or ("test_fixture" if branch.is_test_data else "branch_fee")
        ),
        is_test_order=branch.is_test_data,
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
            )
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
    return order_response(loaded)


def quote_order(
    session: Session, customer: User, payload: OrderCreateRequest
) -> OrderQuoteResponse:
    require_customer(customer)
    calculation = _calculate_order(session, payload)
    return OrderQuoteResponse(
        branch_id=calculation.branch.id,
        store_id=calculation.branch.store_id,
        currency=calculation.currency,
        subtotal=calculation.subtotal,
        delivery_fee=calculation.branch.delivery_fee,
        total=calculation.total,
        delivery_fee_source=(
            calculation.branch.delivery_policy_source
            or (
                "test_fixture"
                if calculation.branch.is_test_data
                else "branch_fee"
            )
        ),
        delivery_distance_m=calculation.delivery_distance_m,
        payment_method=payload.payment_method,
        is_test_order=calculation.branch.is_test_data,
        items=[
            OrderQuoteItemResponse(
                item_id=line.item.id,
                item_name=line.item.name,
                quantity=line.quantity,
                unit_price=line.branch_item.price,
                currency=line.branch_item.currency,
                line_total=line.line_total,
            )
            for line in calculation.lines
        ],
    )


def get_customer_order(
    session: Session, customer: User, order_id: uuid.UUID
) -> OrderResponse:
    require_customer(customer)
    order = _load_order(session, order_id)
    if order is None or order.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order_response(order)


def list_customer_orders(
    session: Session, customer: User, offset: int, limit: int
) -> list[OrderResponse]:
    require_customer(customer)
    orders = session.scalars(
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.events),
            selectinload(Order.delivery),
        )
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
    order = session.scalar(
        select(Order)
        .where(Order.id == order_id)
        .with_for_update()
    )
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
    session: Session, actor: User, order_id: uuid.UUID
) -> OrderResponse:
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
    try:
        require_store_permission(session, actor, store_id, "orders.read")
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc
    orders = session.scalars(
        select(Order)
        .options(
            selectinload(Order.items),
            selectinload(Order.events),
            selectinload(Order.delivery),
        )
        .where(Order.store_id == store_id)
        .order_by(Order.created_at.desc(), Order.id)
        .offset(offset)
        .limit(limit)
    )
    return [order_response(order) for order in orders]


def update_order_status(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    new_status: OrderStatus,
    reason: str | None,
) -> OrderResponse:
    order = _store_order(session, order_id, actor)
    if order.cancel_request_status == "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Resolve the pending cancellation request before changing "
                "order status."
            ),
        )
    if new_status not in _STATUS_TRANSITIONS[order.status]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Transition from '{order.status}' to '{new_status}' "
                "is not allowed."
            ),
        )
    if (
        new_status == "accepted"
        and order.payment_method == "card"
        and order.payment_status != "paid"
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The card payment must be confirmed before this order can "
                "be accepted."
            ),
        )
    # When a courier delivery exists, the courier owns the physical
    # out_for_delivery/delivered transitions. Store staff may still use the
    # legacy direct flow for orders without a delivery record.
    if new_status in {"out_for_delivery", "delivered"} and order.delivery is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This order is handled by a courier; delivery status drives "
                "these transitions."
            ),
        )
    previous_status = order.status
    order.status = new_status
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
    if (
        new_status == "delivered"
        and order.payment_method == "cash_on_delivery"
        and order.payment_status == "unpaid"
    ):
        order.payment_status = "paid"
        _append_event(
            session,
            order,
            actor,
            _event_actor_type(actor),
            "payment_status_transition",
            previous_status=order.status,
            new_status=order.status,
            reason="Cash collected on delivery.",
            event_metadata={"payment_status": "paid", "method": "cash"},
        )
    session.flush()
    loaded = _load_order(session, order.id)
    if loaded is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order_response(loaded)


def _customer_order(
    session: Session, actor: User, order_id: uuid.UUID
) -> Order:
    require_customer(actor)
    order = session.scalar(
        select(Order).where(Order.id == order_id).with_for_update()
    )
    if order is None or order.customer_id != actor.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


def _response_for_order(
    session: Session, order: Order
) -> OrderResponse:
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
    order = _customer_order(session, customer, order_id)
    if order.status == "pending":
        previous_status = order.status
        order.status = "cancelled"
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
                "The store can request cancellation only after the order "
                "is accepted."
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
    order = session.scalar(
        select(Order).where(Order.id == order_id).with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.cancel_request_status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="There is no pending cancellation request.",
        )
    if order.cancel_request_by == "customer":
        try:
            require_store_permission(
                session, actor, order.store_id, "orders.manage"
            )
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
    order.cancel_request_status = decision
    if decision == "approved":
        order.status = "cancelled"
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
    return _response_for_order(session, order)
