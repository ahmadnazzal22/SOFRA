"""Courier offers, explicit availability and COD cash custody.

This module owns the three contracts that were previously implicit:

* an offer is a real row (``courier_offers``) with its own lifecycle, not "a
  delivery that happens to have no ``accepted_at``";
* availability is an explicit ``courier_profiles.availability`` value. Going
  offline stops *new* offers only; assigned, accepted and picked-up tasks are
  never cancelled by an availability change;
* COD collection and cash settlement are separate from delivery completion.
  The courier's wallet is derived from append-only COD collections minus
  authorized confirmed settlements, and a latched block stops new offers at the
  owner-approved ceiling.

Money is always ``Decimal``. Collections use JOD's three minor digits; the
wallet ceiling and release threshold are the owner-approved two-decimal values
``50.00`` and ``1.00``.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_delivery_tracking_mode
from app.models.courier import (
    CourierCashSettlement,
    CourierCodDestination,
    CourierOffer,
    CourierProfile,
)
from app.models.delivery import OrderDelivery
from app.models.finance import FinanceCodCollection, FinancePaymentIntent
from app.models.identity import Role, User
from app.models.orders import Order, OrderItem
from app.services.finance.service import FinanceService
from app.services.money import MoneyError, decimal_value, quantize_money

WALLET_CURRENCY = "JOD"
# Owner-approved values. These are policy constants, not derived estimates.
WALLET_LIMIT = Decimal("50.00")
WALLET_RELEASE_THRESHOLD = Decimal("1.00")

OFFER_PENDING = "pending"
OFFER_ACCEPTED = "accepted"
OFFER_REJECTED = "rejected"
OFFER_CANCELLED = "cancelled"
OFFER_EXPIRED = "expired"

REASON_OFFLINE = "courier_offline"
REASON_WALLET = "cod_wallet_limit"
REASON_SUSPENDED = "courier_not_active"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_admin(user: User) -> bool:
    return user.global_role is not None and user.global_role.key == "admin"


def _is_courier(user: User) -> bool:
    return user.global_role is not None and user.global_role.key == "courier"


def _conflict(detail: str, *, code: str | None = None) -> HTTPException:
    headers = {"X-Sofra-Reason": code} if code is not None else None
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail=detail, headers=headers
    )


def _supports_row_lock(session: Session) -> bool:
    return session.get_bind().dialect.name != "sqlite"


def _lock(query, session: Session):
    return query.with_for_update() if _supports_row_lock(session) else query


def get_or_create_profile(
    session: Session,
    courier_id: uuid.UUID,
    *,
    lock: bool = False,
    availability: str = "offline",
) -> CourierProfile:
    """Return the courier profile, creating it offline on first use.

    Offline is the safe default: an account being active is not, by itself,
    evidence that the courier is available for new offers. Existing delivery
    rows and accepted tasks are unaffected by this default.
    """
    query = select(CourierProfile).where(CourierProfile.user_id == courier_id)
    if lock:
        query = _lock(query, session)
    profile = session.scalar(query)
    if profile is not None:
        return profile
    profile = CourierProfile(user_id=courier_id, availability=availability)
    session.add(profile)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        # Another request created the row first; use theirs and take the lock.
        query = select(CourierProfile).where(CourierProfile.user_id == courier_id)
        if lock:
            query = _lock(query, session)
        profile = session.scalar(query)
        if profile is None:  # pragma: no cover - unique violation implies a row
            raise
    return profile


def _profile(
    session: Session, courier_id: uuid.UUID, *, lock: bool = True
) -> CourierProfile:
    profile = get_or_create_profile(session, courier_id, lock=lock)
    if lock and _supports_row_lock(session):
        # Re-select after a possible nested-savepoint rollback so the caller
        # holds a live, locked row for the rest of the transaction.
        profile = session.scalar(
            select(CourierProfile)
            .where(CourierProfile.user_id == courier_id)
            .with_for_update()
        )
        if profile is None:  # pragma: no cover
            raise _conflict("Courier profile is unavailable.")
    return profile


def wallet_balance(session: Session, courier_id: uuid.UUID) -> Decimal:
    collected = session.scalar(
        select(func.coalesce(func.sum(FinanceCodCollection.collected_amount), 0)).where(
            FinanceCodCollection.courier_id == courier_id
        )
    )
    settled = session.scalar(
        select(func.coalesce(func.sum(CourierCashSettlement.amount), 0)).where(
            CourierCashSettlement.courier_id == courier_id,
            CourierCashSettlement.status == "confirmed",
        )
    )
    balance = Decimal(collected or 0) - Decimal(settled or 0)
    return quantize_money(balance, WALLET_CURRENCY)


def _apply_collection_block(profile: CourierProfile, balance: Decimal) -> None:
    """Latch the wallet block; collections never release it."""
    if balance >= WALLET_LIMIT and not profile.wallet_blocked:
        profile.wallet_blocked = True
        profile.wallet_blocked_at = _now()


def _apply_settlement_release(profile: CourierProfile, balance: Decimal) -> None:
    """Release only after a *confirmed* settlement, and only below 1.00."""
    if profile.wallet_blocked and balance < WALLET_RELEASE_THRESHOLD:
        profile.wallet_blocked = False
        profile.wallet_blocked_at = None


def _blocked_reasons(
    profile: CourierProfile, balance: Decimal, *, active: bool
) -> list[str]:
    reasons: list[str] = []
    if not active:
        reasons.append(REASON_SUSPENDED)
    if profile.availability != "online":
        reasons.append(REASON_OFFLINE)
    if profile.wallet_blocked or balance >= WALLET_LIMIT:
        reasons.append(REASON_WALLET)
    return reasons


def availability_snapshot(session: Session, actor: User) -> dict:
    if not _is_courier(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    profile = get_or_create_profile(session, actor.id)
    balance = wallet_balance(session, actor.id)
    reasons = _blocked_reasons(profile, balance, active=actor.status == "active")
    return {
        "status": profile.availability,
        "receiving_offers": not reasons,
        "wallet": {
            "balance": balance,
            "currency": WALLET_CURRENCY,
            "limit": quantize_money(WALLET_LIMIT, WALLET_CURRENCY),
            "release_threshold": quantize_money(
                WALLET_RELEASE_THRESHOLD, WALLET_CURRENCY
            ),
        },
        "wallet_blocked": profile.wallet_blocked,
        "blocked_reasons": reasons,
    }


def set_availability(session: Session, actor: User, value: str) -> dict:
    """Idempotently set online/offline without touching existing tasks."""
    if not _is_courier(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    if actor.status != "active":
        raise _conflict(
            "A non-active courier cannot change availability.",
            code=REASON_SUSPENDED,
        )
    if value not in {"online", "offline"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Availability must be 'online' or 'offline'.",
        )
    profile = _profile(session, actor.id)
    if profile.availability != value:
        profile.availability = value
        profile.updated_at = _now()
    session.flush()
    return availability_snapshot(session, actor)


def assert_can_receive_offer(session: Session, courier: User) -> CourierProfile:
    """Gate a *new* offer on account state, availability and cash custody.

    This deliberately does not look at or modify current deliveries: an
    accepted or picked-up task survives going offline or reaching the ceiling.
    """
    if (
        courier.status != "active"
        or courier.global_role is None
        or courier.global_role.key != "courier"
    ):
        raise _conflict(
            "The selected user is not an active courier.",
            code=REASON_SUSPENDED,
        )
    profile = _profile(session, courier.id)
    balance = wallet_balance(session, courier.id)
    if profile.availability != "online":
        raise _conflict(
            "The courier is offline and cannot receive new offers.",
            code=REASON_OFFLINE,
        )
    if profile.wallet_blocked or balance >= WALLET_LIMIT:
        if not profile.wallet_blocked:
            _apply_collection_block(profile, balance)
        raise _conflict(
            "The courier's COD cash balance reached the 50.00 JOD limit; "
            "a confirmed settlement below 1.00 JOD is required first.",
            code=REASON_WALLET,
        )
    return profile


def cancel_pending_offers(session: Session, order_id: uuid.UUID) -> int:
    """Close live offers for an order; safe to call more than once."""
    offers = session.scalars(
        select(CourierOffer)
        .where(
            CourierOffer.order_id == order_id,
            CourierOffer.status == OFFER_PENDING,
        )
        .with_for_update()
    ).all()
    now = _now()
    for offer in offers:
        offer.status = OFFER_CANCELLED
        offer.cancelled_at = now
    return len(offers)


def expire_stale_pending_offers(session: Session) -> list[uuid.UUID]:
    """Mark expired pending offers as expired. Returns affected order IDs."""
    now = _now()
    offers = session.scalars(
        select(CourierOffer)
        .where(
            CourierOffer.status == OFFER_PENDING,
            CourierOffer.expires_at.is_not(None),
            CourierOffer.expires_at <= now,
        )
        .with_for_update(skip_locked=True)
    ).all()
    affected: list[uuid.UUID] = []
    for offer in offers:
        offer.status = OFFER_EXPIRED
        offer.responded_at = now
        affected.append(offer.order_id)
    if affected:
        session.flush()
    return affected


def eligible_courier_ids_for_redistribution(
    session: Session,
    *,
    order_id: uuid.UUID,
    exclude_courier_ids: set[uuid.UUID] | None = None,
) -> list[uuid.UUID]:
    """Deterministic, fair eligible courier candidates for reassignment.

    Policy (explicit): active courier role + active user + online + not wallet
    blocked + under COD ceiling + not excluded (rejected/expired/failed for this
    order). Candidates are ordered by least-recent assignment time (NULL first),
    then courier user_id ascending as a stable tie-breaker. This gives a clear,
    auditable, repeatable distribution without randomness.
    """
    exclude = exclude_courier_ids or set()
    courier_role = session.scalar(select(Role).where(Role.key == "courier"))
    if courier_role is None:
        return []

    last_assignment = dict(
        session.execute(
            select(OrderDelivery.courier_id, func.max(OrderDelivery.assigned_at))
            .group_by(OrderDelivery.courier_id)
        ).all()
    )

    rows = session.scalars(
        select(User)
        .options(joinedload(User.global_role))
        .where(User.role_id == courier_role.id, User.status == "active")
        .order_by(User.id.asc())
    ).all()
    eligible: list[tuple[datetime | None, uuid.UUID]] = []
    for courier in rows:
        if courier.id in exclude:
            continue
        profile = get_or_create_profile(session, courier.id)
        balance = wallet_balance(session, courier.id)
        if profile.availability != "online":
            continue
        if profile.wallet_blocked or balance >= WALLET_LIMIT:
            continue
        eligible.append((last_assignment.get(courier.id), courier.id))

    eligible.sort(key=lambda item: (item[0] is not None, item[0] or datetime.min.replace(tzinfo=timezone.utc), item[1]))
    return [courier_id for _, courier_id in eligible]


def _offer_ttl_seconds() -> int:
    raw = os.getenv("SOFRA_OFFER_TTL_SECONDS", "0").strip()
    try:
        value = int(raw)
    except ValueError:
        return 0
    return max(0, value)


def create_offer_for_assignment(
    session: Session,
    *,
    order: Order,
    courier: User,
    actor: User,
) -> CourierOffer:
    """Create the single live offer that mirrors a store assignment.

    Any previous live offer for the order is cancelled first, so reassignment
    cannot leave two couriers holding an offer for the same task.
    """
    cancel_pending_offers(session, order.id)
    ttl = _offer_ttl_seconds()
    expires_at = _now() + timedelta(seconds=ttl) if ttl > 0 else None
    offer = CourierOffer(
        order_id=order.id,
        courier_id=courier.id,
        created_by_user_id=actor.id,
        status=OFFER_PENDING,
        created_at=_now(),
        expires_at=expires_at,
    )
    session.add(offer)
    session.flush()
    return offer


def mark_offer_accepted(
    session: Session, offer: CourierOffer, delivery: OrderDelivery
) -> None:
    offer.status = OFFER_ACCEPTED
    offer.responded_at = _now()
    offer.accepted_delivery_id = delivery.id


def _cod_order_ids(session: Session, order_ids: list[uuid.UUID]) -> set[str]:
    if not order_ids:
        return set()
    return {
        str(order_id)
        for order_id in session.scalars(
            select(FinancePaymentIntent.order_id)
            .where(
                FinancePaymentIntent.order_id.in_(order_ids),
                FinancePaymentIntent.method == "cod",
            )
            .distinct()
        ).all()
    }


def _item_counts(session: Session, order_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not order_ids:
        return {}
    return {
        order_id: int(total or 0)
        for order_id, total in session.execute(
            select(OrderItem.order_id, func.sum(OrderItem.quantity))
            .where(OrderItem.order_id.in_(order_ids))
            .group_by(OrderItem.order_id)
        ).all()
    }


def list_offers(session: Session, actor: User, limit: int = 20) -> list[dict]:
    """Pending offers addressed to this courier, with decision-safe fields only."""
    if not _is_courier(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    query = (
        select(CourierOffer, Order)
        .join(Order, Order.id == CourierOffer.order_id)
        .where(
            CourierOffer.courier_id == actor.id,
            CourierOffer.status == OFFER_PENDING,
        )
    )
    if get_delivery_tracking_mode() == "live":
        query = query.where(Order.is_test_order.is_(False))
    rows = session.execute(
        query.order_by(CourierOffer.created_at, CourierOffer.id).limit(limit)
    ).all()
    order_ids = [order.id for _, order in rows]
    counts = _item_counts(session, order_ids)
    cod_ids = _cod_order_ids(session, order_ids)
    return [
        {
            "id": offer.id,
            "order_id": order.id,
            "order_status": order.status,
            "status": offer.status,
            "total": order.total,
            "currency": order.currency,
            "item_count": counts.get(order.id, 0),
            "delivery_address": order.delivery_address,
            "delivery_latitude": order.latitude,
            "delivery_longitude": order.longitude,
            "payment_method": "cod" if str(order.id) in cod_ids else None,
            "created_at": offer.created_at,
            "expires_at": offer.expires_at,
        }
        for offer, order in rows
    ]


def wallet_snapshot(
    session: Session, actor: User, *, limit: int = 100
) -> dict:
    if not _is_courier(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    profile = get_or_create_profile(session, actor.id)
    balance = wallet_balance(session, actor.id)
    collections = session.scalars(
        select(FinanceCodCollection)
        .where(FinanceCodCollection.courier_id == actor.id)
        .order_by(FinanceCodCollection.collected_at.desc())
        .limit(limit)
    ).all()
    settlements = session.scalars(
        select(CourierCashSettlement)
        .where(
            CourierCashSettlement.courier_id == actor.id,
            CourierCashSettlement.status == "confirmed",
        )
        .order_by(CourierCashSettlement.confirmed_at.desc())
        .limit(limit)
    ).all()
    transactions = [
        {
            "kind": "cod_collection",
            "id": row.id,
            "order_id": row.order_id,
            "direction": "collected",
            "amount": row.collected_amount,
            "currency": row.currency,
            "status": row.status,
            "occurred_at": row.collected_at,
            "reference": None,
        }
        for row in collections
    ] + [
        {
            "kind": "cash_settlement",
            "id": row.id,
            "order_id": None,
            "direction": "settled",
            "amount": row.amount,
            "currency": row.currency,
            "status": row.status,
            "occurred_at": row.confirmed_at or row.created_at,
            "reference": row.transfer_reference,
        }
        for row in settlements
    ]
    transactions.sort(key=lambda item: item["occurred_at"], reverse=True)
    return {
        "balance": balance,
        "currency": WALLET_CURRENCY,
        "limit": quantize_money(WALLET_LIMIT, WALLET_CURRENCY),
        "release_threshold": quantize_money(WALLET_RELEASE_THRESHOLD, WALLET_CURRENCY),
        "blocked": profile.wallet_blocked,
        "wallet_blocked_at": profile.wallet_blocked_at,
        "transactions": transactions[:limit],
    }


def _collection_response(
    session: Session,
    collection: FinanceCodCollection,
    *,
    replay: bool,
) -> dict:
    profile = get_or_create_profile(session, collection.courier_id)
    return {
        "id": collection.id,
        "order_id": collection.order_id,
        "courier_id": collection.courier_id,
        "expected_amount": collection.expected_amount,
        "collected_amount": collection.collected_amount,
        "currency": collection.currency,
        "status": collection.status,
        "collected_at": collection.collected_at,
        "wallet_balance": wallet_balance(session, collection.courier_id),
        "wallet_blocked": profile.wallet_blocked,
        "idempotent_replay": replay,
    }


def record_cod_collection(
    session: Session,
    actor: User,
    *,
    order_id: uuid.UUID,
    amount: Decimal,
    collected_at: datetime | None = None,
) -> dict:
    """Record cash handed to the assigned courier for a delivered COD order.

    Delivery completion is *not* collection: this is a separate movement with
    its own journal entry, unique per order. The amount must equal the
    authoritative ``orders.total``; a shortfall needs an owner-approved policy
    and is refused rather than guessed.
    """
    if not _is_courier(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    # Lock order -> delivery -> profile, the same order used by offer
    # acceptance, so concurrent cash recording and task acceptance cannot
    # deadlock each other.
    order = session.scalar(
        _lock(select(Order).where(Order.id == order_id), session)
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    delivery = session.scalar(
        _lock(
            select(OrderDelivery).where(OrderDelivery.order_id == order.id),
            session,
        )
    )
    if delivery is None or delivery.courier_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the assigned courier may record this collection.",
        )
    profile = _profile(session, actor.id)
    cod_intent = session.scalar(
        select(FinancePaymentIntent).where(
            FinancePaymentIntent.order_id == order.id,
            FinancePaymentIntent.method == "cod",
        )
    )
    if cod_intent is None:
        raise _conflict(
            "This order is not cash on delivery.",
            code="not_cod",
        )
    existing = session.scalar(
        select(FinanceCodCollection).where(FinanceCodCollection.order_id == order.id)
    )
    if existing is not None:
        if existing.courier_id != actor.id:
            raise _conflict(
                "This order's cash was already recorded for another courier.",
                code="collection_owned_by_other",
            )
        return _collection_response(session, existing, replay=True)
    if delivery.state != "delivered":
        raise _conflict(
            "Cash can be recorded only after the delivery is completed.",
            code="delivery_not_completed",
        )
    expected = quantize_money(order.total, order.currency)
    try:
        value = quantize_money(decimal_value(amount, label="amount"), order.currency)
    except MoneyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    if value != expected:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "The collected amount must equal the authoritative order total "
                f"({expected} {order.currency}); partial collection is not an "
                "approved policy."
            ),
        )
    moment = collected_at or _now()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        collection = FinanceService(session, actor=actor.id.hex).record_cod_collection(
            order_id=order.id,
            courier_id=actor.id,
            collected_amount=value,
            collected_at=moment,
        )
    except IntegrityError as exc:
        # Lost a concurrent first-write race: the unique order_id guarantees a
        # single collection, so return the winner instead of double-posting.
        session.rollback()
        existing = session.scalar(
            select(FinanceCodCollection).where(
                FinanceCodCollection.order_id == order_id
            )
        )
        if existing is not None and existing.courier_id == actor.id:
            return _collection_response(session, existing, replay=True)
        raise _conflict(
            "This order's cash collection was recorded concurrently.",
            code="collection_race",
        ) from exc
    session.flush()
    balance = wallet_balance(session, actor.id)
    _apply_collection_block(profile, balance)
    session.flush()
    return _collection_response(session, collection, replay=False)


def list_due_cod(session: Session, actor: User, limit: int = 50) -> list[dict]:
    """Delivered COD tasks whose cash has not been recorded yet."""
    if not _is_courier(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    # Filter before limiting: a non-COD or already-collected delivery must not
    # consume a page slot. The response keeps ``collected: False`` because this
    # endpoint only lists cash that has not been recorded yet.
    rows = session.execute(
        select(OrderDelivery, Order)
        .join(Order, Order.id == OrderDelivery.order_id)
        .where(
            OrderDelivery.courier_id == actor.id,
            OrderDelivery.state == "delivered",
            Order.id.in_(
                select(FinancePaymentIntent.order_id).where(
                    FinancePaymentIntent.method == "cod"
                )
            ),
            Order.id.notin_(select(FinanceCodCollection.order_id)),
        )
        .order_by(OrderDelivery.delivered_at.desc(), OrderDelivery.id)
        .limit(limit)
    ).all()
    return [
        {
            "order_id": order.id,
            "expected_amount": order.total,
            "currency": order.currency,
            "delivered_at": delivery.delivered_at,
            "collected": False,
        }
        for delivery, order in rows
    ]


DESTINATION_ACTIVE = "active"
DESTINATION_RETIRED = "retired"


def _require_admin(user: User) -> None:
    if not _is_admin(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="COD destination custody requires a SOFRA administrator.",
        )


def _destination_response(row: CourierCodDestination) -> dict:
    return {
        "id": row.id,
        "version": row.version,
        "label": row.label,
        "destination_ref": row.destination_ref,
        "status": row.status,
        "created_by_user_id": row.created_by_user_id,
        "created_at": row.created_at,
        "activated_at": row.activated_at,
        "retired_at": row.retired_at,
    }


def register_destination(
    session: Session,
    admin: User,
    *,
    label: str,
    destination_ref: str,
    metadata: dict | None = None,
) -> dict:
    """Create a new retired destination version. No beneficiary is invented."""
    _require_admin(admin)
    clean_label = str(label or "").strip()
    clean_ref = str(destination_ref or "").strip()
    if not clean_label or not clean_ref:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A destination label and operator-supplied reference are required.",
        )
    if len(clean_label) > 120 or len(clean_ref) > 200:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Destination label or reference is too long.",
        )
    latest = session.scalar(
        select(func.coalesce(func.max(CourierCodDestination.version), 0))
    )
    version = int(latest or 0) + 1
    row = CourierCodDestination(
        version=version,
        label=clean_label,
        destination_ref=clean_ref,
        metadata_json=metadata or {},
        status=DESTINATION_RETIRED,
        created_by_user_id=admin.id,
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        raise _conflict("A destination with this version already exists.") from None
    FinanceService(session, actor=admin.id.hex).audit(
        "courier.cod_destination_registered",
        "courier_cod_destination",
        str(row.id),
        detail={"version": row.version, "label": row.label},
    )
    session.flush()
    return _destination_response(row)


def activate_destination(
    session: Session, admin: User, destination_id: uuid.UUID
) -> dict:
    """Make exactly one operator-supplied destination active."""
    _require_admin(admin)
    row = session.scalar(
        _lock(
            select(CourierCodDestination).where(
                CourierCodDestination.id == destination_id
            ),
            session,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="COD destination not found.")
    if row.status == DESTINATION_ACTIVE:
        return _destination_response(row)
    active_rows = list(
        session.scalars(
            _lock(
                select(CourierCodDestination).where(
                    CourierCodDestination.status == DESTINATION_ACTIVE
                ),
                session,
            )
        )
    )
    for active in active_rows:
        active.status = DESTINATION_RETIRED
        active.retired_at = _now()
    # The partial unique index is checked row-by-row: retire the old version
    # in the database before promoting the new one.
    session.flush()
    row.status = DESTINATION_ACTIVE
    row.activated_at = _now()
    row.retired_at = None
    session.flush()
    FinanceService(session, actor=admin.id.hex).audit(
        "courier.cod_destination_activated",
        "courier_cod_destination",
        str(row.id),
        detail={"version": row.version},
    )
    session.flush()
    return _destination_response(row)


def list_destinations(session: Session, actor: User) -> list[dict]:
    """Admin-only version history; no beneficiary account is seeded or inferred."""
    _require_admin(actor)
    rows = session.scalars(
        select(CourierCodDestination)
        .order_by(CourierCodDestination.version.desc())
        .limit(100)
    )
    return [_destination_response(row) for row in rows]


def _active_destination(session: Session) -> CourierCodDestination:
    row = session.scalar(
        _lock(
            select(CourierCodDestination).where(
                CourierCodDestination.status == DESTINATION_ACTIVE
            ),
            session,
        )
    )
    if row is None:
        raise _conflict(
            "No active COD destination is configured by an authorized operator.",
            code="cod_destination_missing",
        )
    return row


def _destination_snapshot(row: CourierCodDestination) -> dict:
    return {
        "id": str(row.id),
        "version": row.version,
        "label": row.label,
        "destination_ref": row.destination_ref,
        "activated_at": row.activated_at.isoformat() if row.activated_at else None,
    }


def _settlement_response(
    session: Session,
    row: CourierCashSettlement,
    *,
    replay: bool = False,
) -> dict:
    profile = get_or_create_profile(session, row.courier_id)
    return {
        "id": row.id,
        "courier_id": row.courier_id,
        "amount": row.amount,
        "currency": row.currency,
        "status": row.status,
        "transfer_reference": row.transfer_reference,
        "note": row.note,
        "created_at": row.created_at,
        "confirmed_at": row.confirmed_at,
        "confirmed_by_user_id": row.confirmed_by_user_id,
        "rejected_at": row.rejected_at,
        "rejection_reason": row.rejection_reason,
        "destination_version_id": row.destination_version_id,
        "destination_snapshot": row.destination_snapshot,
        "wallet_balance": wallet_balance(session, row.courier_id),
        "wallet_blocked": profile.wallet_blocked,
        "idempotent_replay": replay,
    }


def create_settlement(
    session: Session,
    actor: User,
    *,
    amount: Decimal,
    transfer_reference: str | None,
    note: str | None,
    idempotency_key: str,
) -> dict:
    """Record the courier's declared transfer. Never releases the block alone."""
    if not _is_courier(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    _profile(session, actor.id)
    existing = session.scalar(
        select(CourierCashSettlement).where(
            CourierCashSettlement.idempotency_key == idempotency_key
        )
    )
    if existing is not None:
        if existing.courier_id != actor.id:
            raise _conflict("This settlement key belongs to another courier.")
        return _settlement_response(session, existing, replay=True)
    try:
        value = quantize_money(decimal_value(amount, label="amount"), WALLET_CURRENCY)
    except MoneyError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    if value <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A settlement amount must be greater than zero.",
        )
    balance = wallet_balance(session, actor.id)
    if value > balance:
        raise _conflict(
            "A settlement cannot exceed the current cash balance.",
            code="settlement_exceeds_balance",
        )
    destination = _active_destination(session)
    row = CourierCashSettlement(
        courier_id=actor.id,
        amount=value,
        currency=WALLET_CURRENCY,
        status="pending",
        transfer_reference=transfer_reference,
        note=note,
        destination_version_id=destination.id,
        destination_snapshot=_destination_snapshot(destination),
        idempotency_key=idempotency_key,
        created_by_user_id=actor.id,
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        replay = session.scalar(
            select(CourierCashSettlement).where(
                CourierCashSettlement.idempotency_key == idempotency_key
            )
        )
        if replay is None:
            raise _conflict("The settlement was recorded concurrently.")
        if replay.courier_id != actor.id:
            raise _conflict("This settlement key belongs to another courier.")
        return _settlement_response(session, replay, replay=True)
    # The declaration is visible, but the latched block stays until an
    # authorized confirmation below.
    return _settlement_response(session, row)


def _locked_settlement(
    session: Session, settlement_id: uuid.UUID
) -> CourierCashSettlement:
    row = session.scalar(
        _lock(
            select(CourierCashSettlement).where(
                CourierCashSettlement.id == settlement_id
            ),
            session,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Settlement not found.")
    return row


def confirm_settlement(
    session: Session, admin: User, settlement_id: uuid.UUID
) -> dict:
    """Authorized confirmation: the only path that releases wallet balance."""
    if not _is_admin(admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Settlement confirmation requires a SOFRA administrator.",
        )
    row = _locked_settlement(session, settlement_id)
    if row.status == "confirmed":
        return _settlement_response(session, row, replay=True)
    if row.status != "pending":
        raise _conflict("Only a pending settlement can be confirmed.")
    if row.created_by_user_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The settlement creator cannot confirm it.",
        )
    profile = _profile(session, row.courier_id)
    balance = wallet_balance(session, row.courier_id)
    if row.amount > balance:
        raise _conflict(
            "The settlement exceeds the current cash balance; review it first.",
            code="settlement_exceeds_balance",
        )
    row.status = "confirmed"
    row.confirmed_by_user_id = admin.id
    row.confirmed_at = _now()
    session.flush()
    new_balance = wallet_balance(session, row.courier_id)
    _apply_settlement_release(profile, new_balance)
    FinanceService(session, actor=admin.id.hex).audit(
        "courier.settlement_confirmed",
        "courier_cash_settlement",
        str(row.id),
        detail={
            "courier_id": str(row.courier_id),
            "amount": str(row.amount),
            "balance_after": str(new_balance),
            "wallet_blocked": str(profile.wallet_blocked).lower(),
        },
    )
    session.flush()
    return _settlement_response(session, row)


def reject_settlement(
    session: Session, admin: User, settlement_id: uuid.UUID, reason: str | None
) -> dict:
    if not _is_admin(admin):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Settlement review requires a SOFRA administrator.",
        )
    row = _locked_settlement(session, settlement_id)
    if row.status == "rejected":
        return _settlement_response(session, row, replay=True)
    if row.status != "pending":
        raise _conflict("Only a pending settlement can be rejected.")
    row.status = "rejected"
    row.rejected_at = _now()
    row.rejection_reason = reason
    FinanceService(session, actor=admin.id.hex).audit(
        "courier.settlement_rejected",
        "courier_cash_settlement",
        str(row.id),
        reason=reason,
    )
    session.flush()
    return _settlement_response(session, row)


def list_settlements(session: Session, actor: User) -> list[dict]:
    if not _is_courier(actor) and not _is_admin(actor):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A courier account is required.",
        )
    query = select(CourierCashSettlement).order_by(
        CourierCashSettlement.created_at.desc()
    )
    if not _is_admin(actor):
        query = query.where(CourierCashSettlement.courier_id == actor.id)
    return [
        _settlement_response(session, row)
        for row in session.scalars(query.limit(100)).all()
    ]


__all__ = [
    "WALLET_LIMIT",
    "WALLET_RELEASE_THRESHOLD",
    "activate_destination",
    "availability_snapshot",
    "assert_can_receive_offer",
    "cancel_pending_offers",
    "confirm_settlement",
    "create_offer_for_assignment",
    "create_settlement",
    "get_or_create_profile",
    "list_destinations",
    "list_due_cod",
    "list_offers",
    "list_settlements",
    "register_destination",
    "mark_offer_accepted",
    "record_cod_collection",
    "reject_settlement",
    "set_availability",
    "wallet_balance",
    "wallet_snapshot",
]
