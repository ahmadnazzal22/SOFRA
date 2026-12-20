"""Promotion administration and order integration.

Every mutation here is authorised through the existing store permission
architecture and recorded in the append-only audit log. The discount itself is
computed by the pure engine; this module only supplies the rules and persists
the result.

Redemption safety
-----------------
* ``record_redemptions`` locks the promotion rows it is about to consume, in a
  deterministic (id) order, and re-counts usage *after* the lock. Concurrent
  orders therefore cannot both take the last redemption.
* ``(promotion_id, order_id)`` is unique in the database, so a retry or a race
  surfaces as one applied redemption, never two.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Iterable, Sequence

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.catalog import Branch, Category, Item, Menu
from app.models.identity import User
from app.models.loyalty import LoyaltyAccount, LoyaltyTier
from app.models.orders import Order
from app.models.promotions import (
    Promotion,
    PromotionBranch,
    PromotionCategory,
    PromotionItem,
    PromotionRedemption,
)
from app.models.stores import Store
from app.schemas.promotions import (
    FUNDING_FIELDS,
    CustomerPromotionResponse,
    PromotionCreateRequest,
    PromotionResponse,
    PromotionStatusRequest,
    PromotionUpdateRequest,
)
from app.services.audit import record_event
from app.services.authorization import AuthorizationDenied, require_store_permission
from app.services.money import CURRENCY_EXPONENTS, quantize_money
from app.services.promotions.engine import (
    DELIVERY_TYPES,
    CartLine,
    PromotionContext,
    PromotionDefinition,
    PromotionEngineError,
    PromotionEvaluation,
    RejectedPromotion,
    evaluate_promotions,
    validate_funding,
)

NEW_CUSTOMER_WINDOW = timedelta(days=30)
_ACTIVE_STATUSES = frozenset({"active", "scheduled"})
_CLOSED_ORDER_STATUSES = ("cancelled", "rejected")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def require_store_permission_or_403(
    session: Session, actor: User, store_id: uuid.UUID, permission_key: str
) -> None:
    try:
        require_store_permission(session, actor, store_id, permission_key)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions.",
        ) from exc


def _definition(row: Promotion) -> PromotionDefinition:
    return PromotionDefinition(
        id=row.id,
        name=row.name,
        promotion_type=row.promotion_type,
        applies_to=row.applies_to,
        store_id=row.store_id,
        branch_ids=frozenset(link.branch_id for link in row.branches),
        item_ids=frozenset(link.item_id for link in row.items),
        category_ids=frozenset(link.category_id for link in row.categories),
        code=row.code,
        percent_off=row.percent_off,
        amount_off=row.amount_off,
        max_discount_amount=row.max_discount_amount,
        min_order_subtotal=row.min_order_subtotal,
        starts_at=row.starts_at,
        ends_at=row.ends_at,
        weekday_mask=row.weekday_mask,
        daily_start_time=row.daily_start_time,
        daily_end_time=row.daily_end_time,
        total_redemption_limit=row.total_redemption_limit,
        per_customer_limit=row.per_customer_limit,
        first_order_only=row.first_order_only,
        new_customer_only=row.new_customer_only,
        min_loyalty_tier_rank=row.min_loyalty_tier_rank,
        priority=row.priority,
        stackable=row.stackable,
        exclusion_group=row.exclusion_group,
        status=row.status,
        auto_apply=row.auto_apply,
        currency=row.currency,
        funding_source=row.funding_source,
        sofra_funding_percent=row.sofra_funding_percent,
        restaurant_funding_percent=row.restaurant_funding_percent,
    )


def _require_valid_funding(
    *,
    promotion_type: str,
    funding_source: str | None,
    sofra_percent: Decimal | None,
    restaurant_percent: Decimal | None,
) -> None:
    """Translate fail-closed funding validation into a client-safe 422."""
    try:
        validate_funding(
            promotion_type=promotion_type,
            funding_source=funding_source,
            sofra_percent=sofra_percent,
            restaurant_percent=restaurant_percent,
        )
    except PromotionEngineError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


def _validate_branches(
    session: Session, store_id: uuid.UUID, branch_ids: Sequence[uuid.UUID]
) -> None:
    if not branch_ids:
        return
    found = set(
        session.scalars(
            select(Branch.id).where(
                Branch.id.in_(branch_ids), Branch.store_id == store_id
            )
        )
    )
    if found != set(branch_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Every targeted branch must belong to this store.",
        )


def _validate_items(
    session: Session, store_id: uuid.UUID, item_ids: Sequence[uuid.UUID]
) -> None:
    if not item_ids:
        return
    found = set(
        session.scalars(
            select(Item.id)
            .join(Category, Category.id == Item.category_id)
            .join(Menu, Menu.id == Category.menu_id)
            .join(Branch, Branch.id == Menu.branch_id)
            .where(Item.id.in_(item_ids), Branch.store_id == store_id)
        )
    )
    if found != set(item_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Every targeted item must belong to this store.",
        )


def _validate_categories(
    session: Session, store_id: uuid.UUID, category_ids: Sequence[uuid.UUID]
) -> None:
    if not category_ids:
        return
    found = set(
        session.scalars(
            select(Category.id)
            .join(Menu, Menu.id == Category.menu_id)
            .join(Branch, Branch.id == Menu.branch_id)
            .where(Category.id.in_(category_ids), Branch.store_id == store_id)
        )
    )
    if found != set(category_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Every targeted category must belong to this store.",
        )


def _replace_targets(
    session: Session,
    promotion: Promotion,
    branch_ids: Iterable[uuid.UUID] | None,
    item_ids: Iterable[uuid.UUID] | None,
    category_ids: Iterable[uuid.UUID] | None,
) -> None:
    if branch_ids is not None:
        for link in list(promotion.branches):
            session.delete(link)
        for branch_id in branch_ids:
            session.add(PromotionBranch(promotion_id=promotion.id, branch_id=branch_id))
    if item_ids is not None:
        for link in list(promotion.items):
            session.delete(link)
        for item_id in item_ids:
            session.add(PromotionItem(promotion_id=promotion.id, item_id=item_id))
    if category_ids is not None:
        for link in list(promotion.categories):
            session.delete(link)
        for category_id in category_ids:
            session.add(
                PromotionCategory(promotion_id=promotion.id, category_id=category_id)
            )
    session.flush()


def _load_promotion(session: Session, promotion_id: uuid.UUID) -> Promotion:
    promotion = session.scalar(
        select(Promotion)
        .options(
            selectinload(Promotion.branches),
            selectinload(Promotion.items),
            selectinload(Promotion.categories),
        )
        .where(Promotion.id == promotion_id)
        .with_for_update()
    )
    if promotion is None:
        raise HTTPException(status_code=404, detail="Promotion not found.")
    return promotion


def _require_manage(session: Session, actor: User, promotion: Promotion) -> None:
    if promotion.store_id is None:
        if actor.global_role is None or actor.global_role.key != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only SOFRA administration may manage platform promotions.",
            )
        return
    require_store_permission_or_403(
        session, actor, promotion.store_id, "promotions.manage"
    )


def promotion_response(session: Session, promotion: Promotion) -> PromotionResponse:
    usage = session.execute(
        select(
            func.count(PromotionRedemption.id),
            func.coalesce(func.sum(PromotionRedemption.discount_amount), 0),
            func.count(func.distinct(PromotionRedemption.customer_id)),
        ).where(
            PromotionRedemption.promotion_id == promotion.id,
            PromotionRedemption.status == "applied",
        )
    ).one()
    return PromotionResponse(
        id=promotion.id,
        store_id=promotion.store_id,
        name=promotion.name,
        description=promotion.description,
        promotion_type=promotion.promotion_type,
        applies_to=promotion.applies_to,
        status=promotion.status,
        currency=promotion.currency,
        code=promotion.code,
        percent_off=promotion.percent_off,
        amount_off=promotion.amount_off,
        funding_source=promotion.funding_source,
        sofra_funding_percent=promotion.sofra_funding_percent,
        restaurant_funding_percent=promotion.restaurant_funding_percent,
        max_discount_amount=promotion.max_discount_amount,
        min_order_subtotal=promotion.min_order_subtotal,
        starts_at=promotion.starts_at,
        ends_at=promotion.ends_at,
        weekday_mask=promotion.weekday_mask,
        daily_start_time=promotion.daily_start_time,
        daily_end_time=promotion.daily_end_time,
        total_redemption_limit=promotion.total_redemption_limit,
        per_customer_limit=promotion.per_customer_limit,
        first_order_only=promotion.first_order_only,
        new_customer_only=promotion.new_customer_only,
        min_loyalty_tier_rank=promotion.min_loyalty_tier_rank,
        priority=promotion.priority,
        stackable=promotion.stackable,
        exclusion_group=promotion.exclusion_group,
        auto_apply=promotion.auto_apply,
        version=promotion.version,
        created_at=promotion.created_at,
        updated_at=promotion.updated_at,
        branch_ids=[link.branch_id for link in promotion.branches],
        item_ids=[link.item_id for link in promotion.items],
        category_ids=[link.category_id for link in promotion.categories],
        redemption_count=int(usage[0] or 0),
        total_discount_amount=Decimal(str(usage[1] or 0)),
        unique_customers=int(usage[2] or 0),
    )


def create_promotion(
    session: Session,
    actor: User,
    store_id: uuid.UUID | None,
    payload: PromotionCreateRequest,
) -> PromotionResponse:
    if store_id is None:
        if actor.global_role is None or actor.global_role.key != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only SOFRA administration may create platform promotions.",
            )
    else:
        require_store_permission_or_403(session, actor, store_id, "promotions.manage")
        _validate_branches(session, store_id, payload.branch_ids)
        _validate_items(session, store_id, payload.item_ids)
        _validate_categories(session, store_id, payload.category_ids)
    if store_id is None and (payload.branch_ids or payload.item_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A platform promotion cannot target a store's branches or items.",
        )
    _require_valid_funding(
        promotion_type=payload.promotion_type,
        funding_source=payload.funding_source,
        sofra_percent=payload.sofra_funding_percent,
        restaurant_percent=payload.restaurant_funding_percent,
    )

    promotion = Promotion(
        store_id=store_id,
        name=payload.name,
        description=payload.description,
        promotion_type=payload.promotion_type,
        applies_to=payload.applies_to,
        status=payload.status,
        code=payload.code,
        percent_off=payload.percent_off,
        amount_off=payload.amount_off,
        funding_source=payload.funding_source,
        sofra_funding_percent=payload.sofra_funding_percent,
        restaurant_funding_percent=payload.restaurant_funding_percent,
        max_discount_amount=payload.max_discount_amount,
        min_order_subtotal=payload.min_order_subtotal,
        starts_at=payload.starts_at,
        ends_at=payload.ends_at,
        weekday_mask=payload.weekday_mask,
        daily_start_time=payload.daily_start_time,
        daily_end_time=payload.daily_end_time,
        total_redemption_limit=payload.total_redemption_limit,
        per_customer_limit=payload.per_customer_limit,
        first_order_only=payload.first_order_only,
        new_customer_only=payload.new_customer_only,
        min_loyalty_tier_rank=payload.min_loyalty_tier_rank,
        priority=payload.priority,
        stackable=payload.stackable,
        exclusion_group=payload.exclusion_group,
        auto_apply=payload.auto_apply,
        created_by_user_id=actor.id,
    )
    session.add(promotion)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A promotion with this coupon code already exists.",
        ) from exc
    _replace_targets(
        session,
        promotion,
        payload.branch_ids,
        payload.item_ids,
        payload.category_ids,
    )
    session.refresh(promotion)
    record_event(
        session,
        "promotions.created",
        actor_user_id=actor.id,
        details={
            "promotion_id": str(promotion.id),
            "store_id": str(store_id) if store_id else None,
            "promotion_type": promotion.promotion_type,
            "applies_to": promotion.applies_to,
            "funding_source": promotion.funding_source,
            "sofra_funding_percent": (
                str(promotion.sofra_funding_percent)
                if promotion.sofra_funding_percent is not None
                else None
            ),
            "restaurant_funding_percent": (
                str(promotion.restaurant_funding_percent)
                if promotion.restaurant_funding_percent is not None
                else None
            ),
        },
    )
    return promotion_response(session, promotion)


def update_promotion(
    session: Session,
    actor: User,
    promotion_id: uuid.UUID,
    payload: PromotionUpdateRequest,
) -> PromotionResponse:
    promotion = _load_promotion(session, promotion_id)
    _require_manage(session, actor, promotion)
    if promotion.version != payload.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This promotion changed since it was loaded. Refresh and retry.",
        )
    funding_updates = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
        if key in FUNDING_FIELDS
    }
    if funding_updates:
        if promotion.promotion_type not in DELIVERY_TYPES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Only delivery discounts may carry funding metadata.",
            )
        if len(funding_updates) != len(FUNDING_FIELDS):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="A funding update must include the source and both percentages.",
            )
        _require_valid_funding(
            promotion_type=promotion.promotion_type,
            funding_source=funding_updates["funding_source"],
            sofra_percent=funding_updates["sofra_funding_percent"],
            restaurant_percent=funding_updates["restaurant_funding_percent"],
        )
        redeemed = int(
            session.scalar(
                select(func.count())
                .select_from(PromotionRedemption)
                .where(
                    PromotionRedemption.promotion_id == promotion.id,
                    PromotionRedemption.status == "applied",
                )
            )
            or 0
        )
        if redeemed:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Funding cannot change after this promotion has been redeemed.",
            )
    updates = payload.model_dump(
        exclude_unset=True,
        exclude={"version", "branch_ids", "item_ids", "category_ids"},
    )
    for key, value in updates.items():
        if key == "code" and isinstance(value, str):
            value = value.strip().upper()
        if key == "name" and isinstance(value, str):
            value = value.strip()
        setattr(promotion, key, value)
    if payload.branch_ids is not None and promotion.store_id is not None:
        _validate_branches(session, promotion.store_id, payload.branch_ids)
    if payload.item_ids is not None and promotion.store_id is not None:
        _validate_items(session, promotion.store_id, payload.item_ids)
    if payload.category_ids is not None and promotion.store_id is not None:
        _validate_categories(session, promotion.store_id, payload.category_ids)
    promotion.version += 1
    _replace_targets(
        session,
        promotion,
        payload.branch_ids,
        payload.item_ids,
        payload.category_ids,
    )
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A promotion with this coupon code already exists.",
        ) from exc
    session.refresh(promotion)
    record_event(
        session,
        "promotions.updated",
        actor_user_id=actor.id,
        details={
            "promotion_id": str(promotion.id),
            "fields": sorted(updates),
            "version": promotion.version,
        },
    )
    return promotion_response(session, promotion)


def _validate_status_transition(current: str, requested: str) -> None:
    allowed = {
        "draft": {"active", "scheduled", "ended"},
        "scheduled": {"active", "paused", "ended"},
        "active": {"paused", "ended"},
        "paused": {"active", "ended"},
        "ended": set(),
    }
    if requested == current:
        return
    if requested not in allowed[current]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A promotion cannot move from '{current}' to '{requested}'.",
        )


def set_promotion_status(
    session: Session,
    actor: User,
    promotion_id: uuid.UUID,
    payload: PromotionStatusRequest,
) -> PromotionResponse:
    promotion = _load_promotion(session, promotion_id)
    _require_manage(session, actor, promotion)
    _validate_status_transition(promotion.status, payload.status)
    if payload.status in {"active", "scheduled"}:
        _require_valid_funding(
            promotion_type=promotion.promotion_type,
            funding_source=promotion.funding_source,
            sofra_percent=promotion.sofra_funding_percent,
            restaurant_percent=promotion.restaurant_funding_percent,
        )
    previous = promotion.status
    promotion.status = payload.status
    promotion.version += 1
    session.flush()
    record_event(
        session,
        "promotions.status_changed",
        actor_user_id=actor.id,
        details={
            "promotion_id": str(promotion.id),
            "previous_status": previous,
            "new_status": promotion.status,
            "reason": payload.reason,
        },
    )
    return promotion_response(session, promotion)


def list_store_promotions(
    session: Session,
    actor: User,
    store_id: uuid.UUID,
    *,
    status_filter: str | None,
    offset: int,
    limit: int,
) -> list[PromotionResponse]:
    require_store_permission_or_403(session, actor, store_id, "promotions.read")
    query = (
        select(Promotion)
        .options(
            selectinload(Promotion.branches),
            selectinload(Promotion.items),
            selectinload(Promotion.categories),
        )
        .where(Promotion.store_id == store_id)
        .order_by(Promotion.created_at.desc(), Promotion.id)
        .offset(offset)
        .limit(limit)
    )
    if status_filter:
        query = query.where(Promotion.status == status_filter)
    return [promotion_response(session, row) for row in session.scalars(query)]


def get_promotion(
    session: Session, actor: User, promotion_id: uuid.UUID
) -> PromotionResponse:
    promotion = session.scalar(
        select(Promotion)
        .options(
            selectinload(Promotion.branches),
            selectinload(Promotion.items),
            selectinload(Promotion.categories),
        )
        .where(Promotion.id == promotion_id)
    )
    if promotion is None:
        raise HTTPException(status_code=404, detail="Promotion not found.")
    try:
        _require_manage(session, actor, promotion)
    except HTTPException as exc:
        if exc.status_code == 403 and promotion.store_id is not None:
            require_store_permission_or_403(
                session, actor, promotion.store_id, "promotions.read"
            )
        else:
            raise
    return promotion_response(session, promotion)


def public_promotions(
    session: Session, branch: Branch, now: datetime | None = None
) -> list[CustomerPromotionResponse]:
    """Live campaigns a customer can see for this branch."""
    moment = now or _utcnow()
    rows = session.scalars(
        select(Promotion)
        .options(
            selectinload(Promotion.branches),
            selectinload(Promotion.items),
            selectinload(Promotion.categories),
        )
        .where(
            Promotion.status == "active",
            or_(Promotion.store_id.is_(None), Promotion.store_id == branch.store_id),
            or_(Promotion.starts_at.is_(None), Promotion.starts_at <= moment),
            or_(Promotion.ends_at.is_(None), Promotion.ends_at > moment),
        )
        .order_by(Promotion.priority, Promotion.name)
    )
    result: list[CustomerPromotionResponse] = []
    for row in rows:
        if row.branches and branch.id not in {link.branch_id for link in row.branches}:
            continue
        result.append(
            CustomerPromotionResponse(
                id=row.id,
                store_id=row.store_id,
                name=row.name,
                description=row.description,
                promotion_type=row.promotion_type,
                applies_to=row.applies_to,
                percent_off=row.percent_off,
                amount_off=row.amount_off,
                min_order_subtotal=row.min_order_subtotal,
                ends_at=row.ends_at,
                auto_apply=row.auto_apply,
                requires_code=row.code is not None,
                branch_ids=[link.branch_id for link in row.branches],
                item_ids=[link.item_id for link in row.items],
                category_ids=[link.category_id for link in row.categories],
            )
        )
    return result


def _usage_counts(
    session: Session,
    promotion_ids: Sequence[uuid.UUID],
    customer_id: uuid.UUID | None = None,
) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, int]]:
    """Return ``(total, per_customer)`` applied-redemption counts."""
    if not promotion_ids:
        return {}, {}
    total_rows = session.execute(
        select(PromotionRedemption.promotion_id, func.count())
        .where(
            PromotionRedemption.promotion_id.in_(promotion_ids),
            PromotionRedemption.status == "applied",
        )
        .group_by(PromotionRedemption.promotion_id)
    ).all()
    totals = {promotion_id: int(count) for promotion_id, count in total_rows}
    per_customer: dict[uuid.UUID, int] = {}
    if customer_id is not None:
        customer_rows = session.execute(
            select(PromotionRedemption.promotion_id, func.count())
            .where(
                PromotionRedemption.promotion_id.in_(promotion_ids),
                PromotionRedemption.customer_id == customer_id,
                PromotionRedemption.status == "applied",
            )
            .group_by(PromotionRedemption.promotion_id)
        ).all()
        per_customer = {
            promotion_id: int(count) for promotion_id, count in customer_rows
        }
    return totals, per_customer


def _customer_order_counts(session: Session, customer_id: uuid.UUID) -> tuple[int, int]:
    previous_orders = int(
        session.scalar(
            select(func.count())
            .select_from(Order)
            .where(
                Order.customer_id == customer_id,
                Order.status.notin_(_CLOSED_ORDER_STATUSES),
            )
        )
        or 0
    )
    delivered_orders = int(
        session.scalar(
            select(func.count())
            .select_from(Order)
            .where(Order.customer_id == customer_id, Order.status == "delivered")
        )
        or 0
    )
    return previous_orders, delivered_orders


def _tier_rank(session: Session, customer_id: uuid.UUID) -> int:
    row = session.execute(
        select(LoyaltyTier.rank)
        .join(LoyaltyAccount, LoyaltyAccount.tier_id == LoyaltyTier.id)
        .where(LoyaltyAccount.customer_id == customer_id)
    ).first()
    return int(row[0]) if row is not None else 0


def evaluate_for_order(
    session: Session,
    *,
    customer: User,
    branch: Branch,
    lines: Sequence[CartLine],
    subtotal: Decimal,
    delivery_fee: Decimal,
    submitted_codes: Sequence[str] = (),
    currency: str = "JOD",
    now: datetime | None = None,
) -> PromotionEvaluation:
    """Evaluate every promotion that could apply to this cart."""
    moment = now or _utcnow()
    rows = list(
        session.scalars(
            select(Promotion)
            .options(
                selectinload(Promotion.branches),
                selectinload(Promotion.items),
                selectinload(Promotion.categories),
            )
            .where(
                Promotion.status == "active",
                or_(
                    Promotion.store_id.is_(None),
                    Promotion.store_id == branch.store_id,
                ),
            )
            .order_by(Promotion.priority, Promotion.id)
        )
    )
    definitions: list[PromotionDefinition] = []
    invalid: list[RejectedPromotion] = []
    for row in rows:
        try:
            definitions.append(_definition(row))
        except PromotionEngineError as exc:
            # Legacy or malformed rows are never assumed funded. They are
            # reported as rejected and cannot produce a new discount.
            invalid.append(
                RejectedPromotion(
                    promotion_id=row.id,
                    name=row.name,
                    reason=str(exc),
                )
            )
    promotion_ids = [row.id for row in rows]
    totals, per_customer = _usage_counts(session, promotion_ids, customer.id)
    previous_orders, delivered_orders = _customer_order_counts(session, customer.id)
    account_created = session.scalar(
        select(User.created_at).where(User.id == customer.id)
    )
    new_customer = delivered_orders == 0 and (
        account_created is None or account_created >= moment - NEW_CUSTOMER_WINDOW
    )
    context = PromotionContext(
        now=moment,
        store_id=branch.store_id,
        branch_id=branch.id,
        customer_id=customer.id,
        currency=currency,
        subtotal=quantize_money(subtotal, currency),
        delivery_fee=quantize_money(delivery_fee, currency),
        lines=tuple(lines),
        first_order=previous_orders == 0,
        new_customer=new_customer,
        loyalty_tier_rank=_tier_rank(session, customer.id),
        total_redemptions=totals,
        customer_redemptions=per_customer,
        submitted_codes=frozenset(submitted_codes),
    )
    evaluation = evaluate_promotions(tuple(definitions), context)
    if invalid:
        evaluation = replace(
            evaluation, rejected=evaluation.rejected + tuple(invalid)
        )
    return evaluation


def _delivery_funding_totals(
    evaluation: PromotionEvaluation,
) -> dict[str, Any] | None:
    splits = [entry.funding for entry in evaluation.applied if entry.funding]
    if not splits:
        return None
    currency = evaluation.currency
    scale = 10 ** CURRENCY_EXPONENTS[currency]
    total_fils = sum(split.total_fils for split in splits)
    sofra_fils = sum(split.sofra_fils for split in splits)
    restaurant_fils = sum(split.restaurant_fils for split in splits)
    return {
        "currency": currency,
        "total_fils": total_fils,
        "sofra_fils": sofra_fils,
        "restaurant_fils": restaurant_fils,
        "total_amount": str(quantize_money(Decimal(total_fils) / scale, currency)),
        "sofra_amount": str(quantize_money(Decimal(sofra_fils) / scale, currency)),
        "restaurant_amount": str(
            quantize_money(Decimal(restaurant_fils) / scale, currency)
        ),
        "splits": [split.as_dict() for split in splits],
    }


def promotion_snapshot(evaluation: PromotionEvaluation) -> dict[str, Any]:
    """JSON-safe record of exactly what was applied (and why not)."""
    return {
        "currency": evaluation.currency,
        "subtotal": str(evaluation.subtotal),
        "delivery_fee": str(evaluation.delivery_fee),
        "order_discount": str(evaluation.order_discount),
        "delivery_discount": str(evaluation.delivery_discount),
        "applied": [
            {
                "promotion_id": str(entry.promotion_id),
                "name": entry.name,
                "code": entry.code,
                "discount_amount": str(entry.discount_amount),
                "delivery_discount": str(entry.delivery_discount),
                "priority": entry.priority,
                "line_allocations": {
                    str(item_id): str(amount)
                    for item_id, amount in entry.line_allocations.items()
                },
                "funding": (
                    entry.funding.as_dict() if entry.funding is not None else None
                ),
            }
            for entry in evaluation.applied
        ],
        "delivery_funding": _delivery_funding_totals(evaluation),
        "rejected": [
            {
                "promotion_id": str(entry.promotion_id),
                "name": entry.name,
                "reason": entry.reason,
            }
            for entry in evaluation.rejected
        ],
    }


def record_redemptions(
    session: Session,
    *,
    order: Order,
    evaluation: PromotionEvaluation,
    customer: User,
    submitted_codes: Sequence[str] = (),
) -> None:
    """Persist the applied promotions, re-checking limits under row locks."""
    if not evaluation.applied:
        return
    promotion_ids = sorted({entry.promotion_id for entry in evaluation.applied})
    locked = list(
        session.scalars(
            select(Promotion)
            .where(Promotion.id.in_(promotion_ids))
            .order_by(Promotion.id)
            .with_for_update()
        )
    )
    if len(locked) != len(promotion_ids):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A promotion was removed while the order was being placed.",
        )
    totals, per_customer = _usage_counts(
        session,
        promotion_ids,
        customer.id,  # type: ignore[arg-type]
    )
    codes = {code.strip().upper() for code in submitted_codes if code}
    for promotion in locked:
        applied = next(
            entry for entry in evaluation.applied if entry.promotion_id == promotion.id
        )
        if (
            promotion.total_redemption_limit is not None
            and totals.get(promotion.id, 0) >= promotion.total_redemption_limit
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"The promotion '{promotion.name}' reached its usage limit. "
                    "Review the order total and retry."
                ),
            )
        if (
            promotion.per_customer_limit is not None
            and per_customer.get(promotion.id, 0) >= promotion.per_customer_limit
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"You have already used the promotion '{promotion.name}' the "
                    "maximum number of times."
                ),
            )
        if promotion.code and promotion.code not in codes:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The coupon code is no longer valid for this order.",
            )
        session.add(
            PromotionRedemption(
                promotion_id=promotion.id,
                order_id=order.id,
                customer_id=customer.id,
                code_used=promotion.code,
                discount_amount=applied.discount_amount,
                delivery_discount=applied.delivery_discount,
                status="applied",
                snapshot={
                    "name": promotion.name,
                    "priority": promotion.priority,
                    "line_allocations": {
                        str(item_id): str(amount)
                        for item_id, amount in applied.line_allocations.items()
                    },
                    "funding": (
                        applied.funding.as_dict()
                        if applied.funding is not None
                        else None
                    ),
                },
            )
        )
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A promotion was already applied to this order.",
        ) from exc


def reverse_promotions(
    session: Session, order: Order, *, reason: str, actor_user_id: uuid.UUID | None
) -> int:
    """Mark this order's redemptions reversed (idempotent)."""
    redemptions = list(
        session.scalars(
            select(PromotionRedemption)
            .where(
                PromotionRedemption.order_id == order.id,
                PromotionRedemption.status == "applied",
            )
            .with_for_update()
        )
    )
    for redemption in redemptions:
        redemption.status = "reversed"
        redemption.reversed_at = func.now()
        redemption.reversal_reason = reason
    if redemptions:
        session.flush()
        record_event(
            session,
            "promotions.redemptions_reversed",
            actor_user_id=actor_user_id,
            details={
                "order_id": str(order.id),
                "redemptions": len(redemptions),
                "reason": reason,
            },
        )
    return len(redemptions)


def branch_for_order(session: Session, branch_id: uuid.UUID) -> Branch:
    branch = session.scalar(
        select(Branch)
        .join(Store, Store.id == Branch.store_id)
        .where(Branch.id == branch_id)
    )
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return branch
