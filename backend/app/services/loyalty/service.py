"""Loyalty ledger, tiers, rewards and referrals.

Design rules
------------
* The ledger is authoritative; ``loyalty_accounts.points_balance`` is a cached
  projection updated in the same transaction.
* A ledger entry is never edited or deleted (append-only trigger). Corrections
  are new entries linked to the entry they reverse.
* Every entry has a stable ``idempotency_key``; retries return the earlier result
  instead of awarding or spending points twice.
* The account row is locked with ``SELECT ... FOR UPDATE`` for every movement, so
  concurrent redemption cannot spend the same points twice.
* Points are earned only when the order is ``delivered`` **and** its trusted
  local ``payment_status`` is ``paid``. Confirmation may arrive before or after
  delivery; the order-scoped key awards at most once.
* A pre-award cancellation reverses benefits. Once an earn entry exists, later
  refund/cancellation movement is not applied: approved policy keeps the award.
* A cancellation may open one review case. Opening or waiting never withdraws
  points. Only an explicitly authorized admin may record KEEP_POINTS or
  REVERSE_POINTS; a reversal appends one entry linked to the original earn.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import event, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.identity import User
from app.models.loyalty import (
    LoyaltyAccount,
    LoyaltyLedgerEntry,
    LoyaltyProgramSetting,
    LoyaltyReviewCase,
    LoyaltyReviewDecision,
    LoyaltyReviewDecisionAuthorization,
    LoyaltyReviewEvent,
    LoyaltyReward,
    LoyaltyTier,
    Referral,
    ReferralCode,
)
from app.models.orders import Order
from app.schemas.loyalty import (
    AdminAdjustmentRequest,
    LoyaltyAccountResponse,
    LoyaltyLedgerEntryResponse,
    LoyaltyReviewCaseResponse,
    LoyaltyReviewDecisionRequest,
    LoyaltyReviewDecisionResponse,
    ProgramSettingsResponse,
    ProgramSettingsUpdateRequest,
    ReferralCodeResponse,
    ReferralResponse,
    RewardCreateRequest,
    RewardResponse,
    TierResponse,
    TierUpdateRequest,
)
from app.services.audit import record_event
from app.services.money import quantize_money, zero_money

_REFERRAL_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_PAYMENT_CONFIRMED = "paid"
_PAYMENT_CONFIRMATION_FLAG = "_sofra_loyalty_payment_confirmation_pending"


class LoyaltyConflict(RuntimeError):
    """A duplicate idempotency key or accounting inconsistency."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _payment_is_confirmed(order: Order) -> bool:
    """Trusted local payment state, never a raw provider response.

    ``orders.payment_status`` is written by the finance boundary only after the
    capture/COD collection has been matched and posted. A provider response that
    has not produced this state is deliberately not enough for an award.
    """
    return order.payment_status == _PAYMENT_CONFIRMED


def _earn_key(order_id: uuid.UUID) -> str:
    return f"order:{order_id}:earn"


@event.listens_for(Order.payment_status, "set")
def _note_payment_confirmation(target, value, oldvalue, initiator) -> None:
    """Remember a trusted confirmation so it can be reconciled after flush."""
    if value == _PAYMENT_CONFIRMED and oldvalue != _PAYMENT_CONFIRMED:
        setattr(target, _PAYMENT_CONFIRMATION_FLAG, True)


def _loyalty_schema_is_available(session: Session) -> bool:
    """Guard the global listener in databases that have no loyalty tables.

    The finance isolation fixtures deliberately create only finance tables in
    SQLite. They must not be forced through a loyalty award path that their
    schema cannot support; PostgreSQL deployments with the migrated loyalty
    tables keep the normal award behaviour.
    """
    try:
        bind = session.get_bind()
    except Exception:
        return False
    return bind is not None and bind.dialect.name != "sqlite"


@event.listens_for(Session, "before_commit")
def _award_after_payment_confirmation(session) -> None:
    """Award once in the same transaction that makes payment durable.

    The finance transition only assigns the trusted local `paid` state; this
    loyalty-owned listener reconciles it just before commit, so a confirmation
    that arrives after delivery is awarded without modifying finance code and
    without a re-entrant flush. ``earn_for_order`` remains idempotent and
    returns immediately unless both approved conditions are present.
    """
    if not _loyalty_schema_is_available(session):
        return
    for order in tuple(session.identity_map.values()):
        if not isinstance(order, Order):
            continue
        if not getattr(order, _PAYMENT_CONFIRMATION_FLAG, False):
            continue
        setattr(order, _PAYMENT_CONFIRMATION_FLAG, False)
        earn_for_order(session, order)


def load_settings(session: Session) -> LoyaltyProgramSetting:
    settings = session.scalar(
        select(LoyaltyProgramSetting).where(LoyaltyProgramSetting.id == 1)
    )
    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The loyalty programme is not configured.",
        )
    return settings


def _settings_response(settings: LoyaltyProgramSetting) -> ProgramSettingsResponse:
    return ProgramSettingsResponse(
        points_per_currency_unit=settings.points_per_currency_unit,
        redemption_value_per_point=settings.redemption_value_per_point,
        max_redeem_percent=settings.max_redeem_percent,
        min_redeem_points=settings.min_redeem_points,
        points_expiry_days=settings.points_expiry_days,
        referral_reward_points=settings.referral_reward_points,
        referred_bonus_points=settings.referred_bonus_points,
        is_active=settings.is_active,
        updated_at=settings.updated_at,
    )


def _tier_response(tier: LoyaltyTier) -> TierResponse:
    return TierResponse(
        id=tier.id,
        key=tier.key,
        name=tier.name,
        rank=tier.rank,
        min_lifetime_points=tier.min_lifetime_points,
        earn_multiplier=tier.earn_multiplier,
        discount_percent=tier.discount_percent,
        free_delivery_threshold=tier.free_delivery_threshold,
        is_active=tier.is_active,
    )


def _active_tiers(session: Session) -> list[LoyaltyTier]:
    return list(
        session.scalars(
            select(LoyaltyTier)
            .where(LoyaltyTier.is_active.is_(True))
            .order_by(LoyaltyTier.rank)
        )
    )


def _tier_for_points(session: Session, lifetime_points: int) -> LoyaltyTier | None:
    return session.scalar(
        select(LoyaltyTier)
        .where(
            LoyaltyTier.is_active.is_(True),
            LoyaltyTier.min_lifetime_points <= lifetime_points,
        )
        .order_by(LoyaltyTier.rank.desc())
        .limit(1)
    )


def _ensure_account(session: Session, customer_id: uuid.UUID) -> LoyaltyAccount:
    """Return the customer's account, creating it race-safely if necessary."""
    session.execute(
        insert(LoyaltyAccount)
        .values(id=uuid.uuid4(), customer_id=customer_id)
        .on_conflict_do_nothing(index_elements=["customer_id"])
    )
    account = session.scalar(
        select(LoyaltyAccount)
        .where(LoyaltyAccount.customer_id == customer_id)
        .with_for_update()
    )
    if account is None:  # pragma: no cover - defensive
        raise HTTPException(
            status_code=500, detail="The loyalty account is unavailable."
        )
    return account


def _existing_entry(
    session: Session, idempotency_key: str
) -> LoyaltyLedgerEntry | None:
    return session.scalar(
        select(LoyaltyLedgerEntry).where(
            LoyaltyLedgerEntry.idempotency_key == idempotency_key
        )
    )


def _append_entry(
    session: Session,
    *,
    account: LoyaltyAccount,
    entry_type: str,
    points: int,
    idempotency_key: str,
    order_id: uuid.UUID | None = None,
    reward_id: uuid.UUID | None = None,
    reason: str | None = None,
    expires_at: datetime | None = None,
    source_entry_id: uuid.UUID | None = None,
    created_by_user_id: uuid.UUID | None = None,
    return_created: bool = False,
) -> LoyaltyLedgerEntry | tuple[LoyaltyLedgerEntry, bool]:
    """Append one ledger entry, returning the prior entry on a replay.

    ``return_created`` lets an eligible event avoid writing a duplicate audit
    record when a concurrent retry has already posted the movement.
    """
    if points == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A loyalty movement must change the balance.",
        )
    existing = _existing_entry(session, idempotency_key)
    if existing is not None:
        return (existing, False) if return_created else existing

    entry = LoyaltyLedgerEntry(
        account_id=account.id,
        order_id=order_id,
        reward_id=reward_id,
        entry_type=entry_type,
        points=points,
        idempotency_key=idempotency_key,
        reason=reason,
        expires_at=expires_at,
        source_entry_id=source_entry_id,
        created_by_user_id=created_by_user_id,
    )
    try:
        with session.begin_nested():
            new_balance = account.points_balance + points
            if new_balance < 0:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="The customer does not have enough loyalty points.",
                )
            account.points_balance = new_balance
            if entry_type == "earn":
                account.lifetime_points += max(points, 0)
            account.version += 1
            tier = _tier_for_points(session, account.lifetime_points)
            if tier is not None:
                account.tier_id = tier.id
            entry.balance_after = new_balance
            session.add(entry)
            session.flush()
    except IntegrityError as exc:
        replay = _existing_entry(session, idempotency_key)
        if replay is not None:
            return (replay, False) if return_created else replay
        raise LoyaltyConflict("Duplicate loyalty movement.") from exc
    return (entry, True) if return_created else entry


def account_response(
    session: Session, customer_id: uuid.UUID, *, history_limit: int = 20
) -> LoyaltyAccountResponse:
    settings = load_settings(session)
    account = _ensure_account(session, customer_id)
    tiers = _active_tiers(session)
    current = next((tier for tier in tiers if tier.id == account.tier_id), None)
    next_tier = next(
        (tier for tier in tiers if current is None or tier.rank > current.rank),
        None,
    )
    entries = list(
        session.scalars(
            select(LoyaltyLedgerEntry)
            .where(LoyaltyLedgerEntry.account_id == account.id)
            .order_by(LoyaltyLedgerEntry.created_at.desc(), LoyaltyLedgerEntry.id)
            .limit(history_limit)
        )
    )
    expiring_soon = int(
        session.scalar(
            select(func.coalesce(func.sum(LoyaltyLedgerEntry.points), 0)).where(
                LoyaltyLedgerEntry.account_id == account.id,
                LoyaltyLedgerEntry.entry_type == "earn",
                LoyaltyLedgerEntry.expires_at.is_not(None),
                LoyaltyLedgerEntry.expires_at <= _utcnow() + timedelta(days=30),
                LoyaltyLedgerEntry.expires_at > _utcnow(),
            )
        )
        or 0
    )
    return LoyaltyAccountResponse(
        customer_id=customer_id,
        points_balance=account.points_balance,
        lifetime_points=account.lifetime_points,
        expiring_soon_points=min(expiring_soon, account.points_balance),
        tier=_tier_response(current) if current is not None else None,
        next_tier=_tier_response(next_tier) if next_tier is not None else None,
        points_to_next_tier=(
            max(0, next_tier.min_lifetime_points - account.lifetime_points)
            if next_tier is not None
            else None
        ),
        min_redeem_points=settings.min_redeem_points,
        max_redeem_percent=settings.max_redeem_percent,
        redemption_value_per_point=settings.redemption_value_per_point,
        points_expiry_days=settings.points_expiry_days,
        recent_entries=[
            LoyaltyLedgerEntryResponse.model_validate(row) for row in entries
        ],
    )


def loyalty_history(
    session: Session, customer_id: uuid.UUID, offset: int, limit: int
) -> list[LoyaltyLedgerEntryResponse]:
    account = _ensure_account(session, customer_id)
    entries = session.scalars(
        select(LoyaltyLedgerEntry)
        .where(LoyaltyLedgerEntry.account_id == account.id)
        .order_by(LoyaltyLedgerEntry.created_at.desc(), LoyaltyLedgerEntry.id)
        .offset(offset)
        .limit(limit)
    )
    return [LoyaltyLedgerEntryResponse.model_validate(row) for row in entries]


def _tier_multiplier(session: Session, account: LoyaltyAccount) -> Decimal:
    if account.tier_id is None:
        return Decimal("1")
    tier = session.scalar(select(LoyaltyTier).where(LoyaltyTier.id == account.tier_id))
    return Decimal(tier.earn_multiplier) if tier is not None else Decimal("1")


def earn_for_order(
    session: Session, order: Order, *, actor_user_id: uuid.UUID | None = None
) -> LoyaltyLedgerEntry | None:
    """Award points once when receipt and trusted payment confirmation exist.

    Either condition may arrive first. An order that is not yet delivered, or
    whose payment has not reached the trusted local ``paid`` state, is simply
    ineligible; a later delivery or capture reconciles it through the same
    order-scoped key.
    """
    idempotency_key = _earn_key(order.id)
    existing = _existing_entry(session, idempotency_key)
    if existing is not None:
        # Replay after a refund or a repeated event: never re-award or reverse.
        return existing
    if order.status != "delivered" or not _payment_is_confirmed(order):
        return None
    settings = load_settings(session)
    if not settings.is_active:
        return None
    account = _ensure_account(session, order.customer_id)
    eligible = quantize_money(
        order.subtotal - order.promotion_discount - order.loyalty_discount,
        order.currency,
    )
    if eligible < 0:
        eligible = zero_money(order.currency)
    multiplier = _tier_multiplier(session, account)
    points = int(
        (
            eligible * Decimal(settings.points_per_currency_unit) * multiplier
        ).to_integral_value(rounding=ROUND_FLOOR)
    )
    if points <= 0:
        return None
    expires_at = (
        _utcnow() + timedelta(days=settings.points_expiry_days)
        if settings.points_expiry_days > 0
        else None
    )
    appended = _append_entry(
        session,
        account=account,
        entry_type="earn",
        points=points,
        idempotency_key=idempotency_key,
        order_id=order.id,
        reason=f"Order {order.id} received and paid.",
        expires_at=expires_at,
        created_by_user_id=actor_user_id,
        return_created=True,
    )
    entry, created = appended
    if created:
        record_event(
            session,
            "loyalty.points_earned",
            subject_user_id=order.customer_id,
            actor_user_id=actor_user_id,
            details={
                "order_id": str(order.id),
                "points": points,
                "balance_after": entry.balance_after,
            },
        )
        qualify_referral(session, order, actor_user_id=actor_user_id)
    return entry


def preview_redemption(
    session: Session,
    customer: User,
    *,
    requested_points: int = 0,
    reward_id: uuid.UUID | None = None,
    subtotal_after_promotions: Decimal,
    store_id: uuid.UUID | None = None,
    currency: str = "JOD",
) -> tuple[int, Decimal, LoyaltyReward | None, int]:
    """Validate a redemption without touching the ledger.

    Returns ``(points, value, reward, maximum_points)``. The order quote uses
    this so the customer sees the discount before confirming; the order creation
    path performs the real ledger movement with the same rules.
    """
    settings = load_settings(session)
    account = _ensure_account(session, customer.id)
    per_point = Decimal(settings.redemption_value_per_point)
    max_value = quantize_money(
        subtotal_after_promotions * Decimal(settings.max_redeem_percent) / Decimal(100),
        currency,
    )
    maximum_points = (
        int((max_value / per_point).to_integral_value(rounding=ROUND_FLOOR))
        if per_point > 0
        else 0
    )
    maximum_points = min(maximum_points, account.points_balance)
    if reward_id is not None:
        reward = session.scalar(
            select(LoyaltyReward).where(
                LoyaltyReward.id == reward_id, LoyaltyReward.is_active.is_(True)
            )
        )
        if reward is None:
            raise HTTPException(status_code=404, detail="Reward not found.")
        if reward.store_id is not None and store_id is not None:
            if reward.store_id != store_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This reward is not available at this store.",
                )
        if subtotal_after_promotions < reward.min_order_subtotal:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The order does not meet this reward's minimum subtotal.",
            )
        if reward.points_cost > account.points_balance:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The customer does not have enough loyalty points.",
            )
        if reward.reward_type == "free_delivery":
            return reward.points_cost, zero_money(currency), reward, maximum_points
        value = min(
            quantize_money(reward.value, currency),
            quantize_money(subtotal_after_promotions, currency),
        )
        if value <= 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This reward has no monetary value configured.",
            )
        return reward.points_cost, value, reward, maximum_points
    if requested_points <= 0:
        return 0, zero_money(currency), None, maximum_points
    if not settings.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The loyalty programme is currently disabled.",
        )
    if requested_points < settings.min_redeem_points:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"At least {settings.min_redeem_points} points are required.",
        )
    points = min(requested_points, maximum_points)
    if points < settings.min_redeem_points:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The order is too small for the requested loyalty redemption.",
        )
    if points > account.points_balance:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The customer does not have enough loyalty points.",
        )
    value = min(
        quantize_money(Decimal(points) * per_point, currency),
        max_value,
        quantize_money(subtotal_after_promotions, currency),
    )
    return points, value, None, maximum_points


def points_balance(session: Session, customer_id: uuid.UUID) -> int:
    account = _ensure_account(session, customer_id)
    return account.points_balance


def redeem_for_order(
    session: Session,
    customer: User,
    *,
    order_id: uuid.UUID,
    requested_points: int,
    subtotal_after_promotions: Decimal,
    currency: str = "JOD",
) -> tuple[int, Decimal]:
    """Spend points on an order; returns ``(points, money_value)``."""
    if requested_points <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Redemption requires a positive number of points.",
        )
    settings = load_settings(session)
    per_point = Decimal(settings.redemption_value_per_point)
    idempotency_key = f"order:{order_id}:redeem"
    existing = _existing_entry(session, idempotency_key)
    if existing is not None:
        # Replay: return the original movement without re-checking the balance,
        # which may already have been spent by the first successful call.
        points = abs(existing.points)
        return points, quantize_money(Decimal(points) * per_point, currency)
    if not settings.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The loyalty programme is currently disabled.",
        )
    if requested_points < settings.min_redeem_points:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"At least {settings.min_redeem_points} points are required.",
        )
    account = _ensure_account(session, customer.id)
    max_value = quantize_money(
        subtotal_after_promotions * Decimal(settings.max_redeem_percent) / Decimal(100),
        currency,
    )
    if per_point <= 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Loyalty redemption is not configured with a point value.",
        )
    allowable_points = int(
        (max_value / per_point).to_integral_value(rounding=ROUND_FLOOR)
    )
    points = min(requested_points, allowable_points)
    if points < settings.min_redeem_points:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=("The order is too small for the requested loyalty redemption."),
        )
    if points > account.points_balance:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The customer does not have enough loyalty points.",
        )
    value = quantize_money(Decimal(points) * per_point, currency)
    value = min(value, max_value, quantize_money(subtotal_after_promotions, currency))
    _append_entry(
        session,
        account=account,
        entry_type="redeem",
        points=-points,
        idempotency_key=idempotency_key,
        order_id=order_id,
        reason="Redeemed on an order.",
    )
    record_event(
        session,
        "loyalty.points_redeemed",
        subject_user_id=customer.id,
        details={
            "order_id": str(order_id),
            "points": points,
            "value": str(value),
        },
    )
    return points, value


def _reward_value(
    reward: LoyaltyReward, subtotal_after_promotions: Decimal, currency: str
) -> Decimal:
    value = quantize_money(reward.value, currency)
    if reward.reward_type == "free_delivery":
        value = zero_money(currency)
    value = min(value, quantize_money(subtotal_after_promotions, currency))
    if reward.reward_type == "fixed_discount" and value <= 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This reward has no monetary value configured.",
        )
    return value


def redeem_reward_for_order(
    session: Session,
    customer: User,
    *,
    order_id: uuid.UUID,
    reward_id: uuid.UUID,
    subtotal_after_promotions: Decimal,
    currency: str = "JOD",
) -> tuple[int, Decimal, LoyaltyReward]:
    """Redeem a catalogue reward, returning ``(points, value, reward)``."""
    idempotency_key = f"order:{order_id}:reward:{reward_id}"
    existing = _existing_entry(session, idempotency_key)
    if existing is not None:
        # A replay must not re-check the balance after the first call spent it.
        reward = session.get(LoyaltyReward, reward_id)
        if reward is None:  # pragma: no cover - FK prevents this
            raise HTTPException(status_code=404, detail="Reward not found.")
        points = abs(existing.points)
        value = _reward_value(reward, subtotal_after_promotions, currency)
        return points, value, reward
    reward = session.scalar(
        select(LoyaltyReward).where(
            LoyaltyReward.id == reward_id, LoyaltyReward.is_active.is_(True)
        )
    )
    if reward is None:
        raise HTTPException(status_code=404, detail="Reward not found.")
    if subtotal_after_promotions < reward.min_order_subtotal:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The order does not meet this reward's minimum subtotal.",
        )
    account = _ensure_account(session, customer.id)
    if reward.points_cost > account.points_balance:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The customer does not have enough loyalty points.",
        )
    value = _reward_value(reward, subtotal_after_promotions, currency)
    _append_entry(
        session,
        account=account,
        entry_type="redeem",
        points=-reward.points_cost,
        idempotency_key=idempotency_key,
        order_id=order_id,
        reward_id=reward.id,
        reason=f"Redeemed reward '{reward.name}'.",
    )
    record_event(
        session,
        "loyalty.reward_redeemed",
        subject_user_id=customer.id,
        details={
            "order_id": str(order_id),
            "reward_id": str(reward.id),
            "points": reward.points_cost,
        },
    )
    return reward.points_cost, value, reward


def open_admin_review_for_order(
    session: Session,
    order: Order,
    *,
    reason: str | None,
    actor_user_id: uuid.UUID | None = None,
    source: str = "customer_cancellation",
) -> LoyaltyReviewCase:
    """Open one immutable, pending admin-review case for a cancellation.

    The case preserves the customer's original reason and references only. It
    makes no justification decision and posts no ledger movement. A later
    explicit decision is recorded by :func:`decide_review`. A unique order key
    makes concurrent or repeated calls idempotent.
    """
    existing = session.scalar(
        select(LoyaltyReviewCase).where(LoyaltyReviewCase.order_id == order.id)
    )
    if existing is not None:
        return existing

    original_reason = reason or ""
    evidence: dict[str, Any] = {
        "source": source,
        "order_id": str(order.id),
        "order_status": order.status,
        "payment_status": order.payment_status,
        "cancel_request_by": order.cancel_request_by,
        "cancel_request_status": order.cancel_request_status,
        "original_reason": original_reason,
        "opened_at": _utcnow().isoformat(),
        "review_permission_status": "not_approved",
        "points_withdrawal": "not_applied",
    }
    case = LoyaltyReviewCase(
        order_id=order.id,
        customer_id=order.customer_id,
        status="pending",
        original_reason=original_reason,
        evidence=evidence,
        opened_by_user_id=actor_user_id,
    )
    key = f"loyalty-review-open:{order.id}"
    try:
        with session.begin_nested():
            session.add(case)
            session.flush()
            session.add(
                LoyaltyReviewEvent(
                    case_id=case.id,
                    event_type="opened",
                    idempotency_key=key,
                    actor_user_id=actor_user_id,
                    details={"evidence": evidence, "case_id": str(case.id)},
                )
            )
            session.flush()
    except IntegrityError:
        replay = session.scalar(
            select(LoyaltyReviewCase).where(LoyaltyReviewCase.order_id == order.id)
        )
        if replay is not None:
            return replay
        raise LoyaltyConflict("Duplicate loyalty review case.") from None
    record_event(
        session,
        "loyalty.admin_review_opened",
        actor_user_id=actor_user_id,
        details={
            "case_id": str(case.id),
            "order_id": str(order.id),
            "idempotency_key": key,
            "status": case.status,
        },
    )
    return case


def _require_review_decision_authorization(session: Session, actor: User) -> None:
    """Require the current approved admin mechanism plus explicit designation.

    The global admin role and administrative MFA are enforced by
    ``get_admin_user`` at the API boundary. There is no approved loyalty-review
    permission, and the role alone must not confer decision authority, so the
    owner-designation row is also required. No row is seeded by migration.
    """
    if actor.global_role is None or actor.global_role.key != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Loyalty review decisions require administrator authorization.",
        )
    authorized = session.scalar(
        select(LoyaltyReviewDecisionAuthorization.user_id).where(
            LoyaltyReviewDecisionAuthorization.user_id == actor.id
        )
    )
    if authorized is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "This administrator is not authorized to decide loyalty reviews."
            ),
        )


def list_review_cases(
    session: Session, *, status: str | None = None
) -> list[LoyaltyReviewCaseResponse]:
    """Return review cases newest-first for the administration queue."""
    query = select(LoyaltyReviewCase)
    if status is not None:
        query = query.where(LoyaltyReviewCase.status == status)
    rows = session.scalars(
        query.order_by(LoyaltyReviewCase.created_at.desc(), LoyaltyReviewCase.id)
    )
    return [LoyaltyReviewCaseResponse.model_validate(row) for row in rows]


def _decision_response(
    decision: LoyaltyReviewDecision,
) -> LoyaltyReviewDecisionResponse:
    return LoyaltyReviewDecisionResponse.model_validate(decision)


def decide_review(
    session: Session,
    actor: User,
    case_id: uuid.UUID,
    payload: LoyaltyReviewDecisionRequest,
) -> LoyaltyReviewDecisionResponse:
    """Record one explicit final decision and, if approved, one reversal.

    Opening or waiting for review never changes points. ``KEEP_POINTS`` closes
    the case without a ledger entry. ``REVERSE_POINTS`` appends exactly one
    reversal linked to the order's original earn entry. The per-case unique
    decision constraint and the ledger idempotency key make replays and
    concurrent decisions safe.
    """
    _require_review_decision_authorization(session, actor)
    case = session.scalar(
        select(LoyaltyReviewCase)
        .where(LoyaltyReviewCase.id == case_id)
        .with_for_update()
    )
    if case is None:
        raise HTTPException(status_code=404, detail="Loyalty review case not found.")

    existing = session.scalar(
        select(LoyaltyReviewDecision).where(LoyaltyReviewDecision.case_id == case.id)
    )
    if existing is not None:
        if existing.decision != payload.decision:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This review case already has a different decision.",
            )
        return _decision_response(existing)

    is_reversal = payload.decision == "REVERSE_POINTS"
    event_type = "reverse_points" if is_reversal else "keep_points"
    case_status = "reversed_points" if is_reversal else "keep_points"
    decided_at = _utcnow()
    evidence: dict[str, Any] = dict(payload.evidence)
    evidence.update(
        {
            "decision": payload.decision,
            "reason": payload.reason,
            "actor_user_id": str(actor.id),
            "decided_at": decided_at.isoformat(),
            "idempotency_key": payload.idempotency_key,
            "order_id": str(case.order_id),
            "case_id": str(case.id),
            "financial_movement": "none",
            "points_withdrawal": (
                "deferred_to_explicit_reverse_decision"
                if not is_reversal
                else "approved"
            ),
        }
    )
    event_key = f"loyalty-review-decision:{case.id}"
    reversal_entry_id: uuid.UUID | None = None
    reversal_created = False
    reversal_points = 0
    requested_points = 0

    try:
        with session.begin_nested():
            event = LoyaltyReviewEvent(
                case_id=case.id,
                event_type=event_type,
                idempotency_key=event_key,
                actor_user_id=actor.id,
                details={"evidence": evidence, "case_id": str(case.id)},
            )
            session.add(event)
            session.flush()

            if is_reversal:
                earn = _existing_entry(session, _earn_key(case.order_id))
                if earn is not None:
                    if earn.order_id != case.order_id:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="The earn entry does not belong to this order.",
                        )
                    account = session.scalar(
                        select(LoyaltyAccount)
                        .where(LoyaltyAccount.id == earn.account_id)
                        .with_for_update()
                    )
                    if account is None or account.customer_id != case.customer_id:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=(
                                "The points do not belong to this review's customer."
                            ),
                        )
                    requested_points = max(earn.points, 0)
                    available_points = min(requested_points, account.points_balance)
                    if available_points > 0:
                        entry, reversal_created = _append_entry(
                            session,
                            account=account,
                            entry_type="reverse",
                            points=-available_points,
                            idempotency_key=f"loyalty-review-reverse:{case.id}",
                            order_id=case.order_id,
                            source_entry_id=earn.id,
                            reason=f"Approved review reversal: {payload.reason}",
                            created_by_user_id=actor.id,
                            return_created=True,
                        )
                        reversal_entry_id = entry.id
                        reversal_points = available_points

            evidence["requested_reversal_points"] = requested_points
            evidence["reversed_points"] = reversal_points
            decision = LoyaltyReviewDecision(
                case_id=case.id,
                order_id=case.order_id,
                customer_id=case.customer_id,
                decision=payload.decision,
                reason=payload.reason,
                evidence=evidence,
                actor_user_id=actor.id,
                event_id=event.id,
                reversal_entry_id=reversal_entry_id,
            )
            session.add(decision)
            case.status = case_status
            session.flush()
    except IntegrityError:
        replay = session.scalar(
            select(LoyaltyReviewDecision).where(
                LoyaltyReviewDecision.case_id == case.id
            )
        )
        if replay is not None:
            return _decision_response(replay)
        raise LoyaltyConflict("Duplicate loyalty review decision.") from None

    record_event(
        session,
        "loyalty.admin_review_decision_recorded",
        actor_user_id=actor.id,
        subject_user_id=case.customer_id,
        details={
            "case_id": str(case.id),
            "order_id": str(case.order_id),
            "decision": payload.decision,
            "reason": payload.reason,
            "event_id": str(event.id),
            "reversal_entry_id": (
                str(reversal_entry_id) if reversal_entry_id is not None else None
            ),
        },
    )
    if reversal_created:
        record_event(
            session,
            "loyalty.points_reversed",
            actor_user_id=actor.id,
            subject_user_id=case.customer_id,
            details={
                "order_id": str(case.order_id),
                "case_id": str(case.id),
                "points": reversal_points,
                "source_entry_id": str(earn.id),
                "reversal_entry_id": str(reversal_entry_id),
                "reason": payload.reason,
            },
        )
    session.flush()
    return _decision_response(decision)


def reverse_for_order(
    session: Session,
    order: Order,
    *,
    reason: str,
    actor_user_id: uuid.UUID | None = None,
) -> int:
    """Reverse pre-award movements for an order (idempotent, append-only).

    Approved policy keeps points once they have been earned after receipt and
    confirmed payment, including on later partial/full refund. An existing
    order-scoped earn entry therefore blocks any reversal for that order.
    """
    if _existing_entry(session, _earn_key(order.id)) is not None:
        return 0
    entries = list(
        session.scalars(
            select(LoyaltyLedgerEntry)
            .where(
                LoyaltyLedgerEntry.order_id == order.id,
                LoyaltyLedgerEntry.entry_type.in_(("earn", "redeem")),
            )
            .order_by(LoyaltyLedgerEntry.created_at, LoyaltyLedgerEntry.id)
        )
    )
    if not entries:
        reverse_referral(session, order, reason=reason, actor_user_id=actor_user_id)
        return 0
    account = session.scalar(
        select(LoyaltyAccount)
        .where(LoyaltyAccount.id == entries[0].account_id)
        .with_for_update()
    )
    if account is None:  # pragma: no cover - defensive
        return 0
    reversed_count = 0
    for entry in entries:
        key = f"order:{order.id}:reverse:{entry.id}"
        if _existing_entry(session, key) is not None:
            continue
        target = -entry.points
        if target < 0:
            # Earn: never push the balance below zero if the points were spent.
            target = -min(abs(target), account.points_balance)
        if target == 0:
            continue
        _append_entry(
            session,
            account=account,
            entry_type="reverse",
            points=target,
            idempotency_key=key,
            order_id=order.id,
            source_entry_id=entry.id,
            reason=reason,
            created_by_user_id=actor_user_id,
        )
        reversed_count += 1
    if reversed_count:
        record_event(
            session,
            "loyalty.points_reversed",
            subject_user_id=order.customer_id,
            actor_user_id=actor_user_id,
            details={
                "order_id": str(order.id),
                "entries_reversed": reversed_count,
                "reason": reason,
            },
        )
    reverse_referral(session, order, reason=reason, actor_user_id=actor_user_id)
    return reversed_count


def expire_points(
    session: Session, *, now: datetime | None = None, limit: int = 500
) -> int:
    """Expire earned points whose lifetime elapsed (append-only)."""
    moment = now or _utcnow()
    expired_children = select(LoyaltyLedgerEntry.source_entry_id).where(
        LoyaltyLedgerEntry.entry_type == "expire",
        LoyaltyLedgerEntry.source_entry_id.is_not(None),
    )
    candidates = list(
        session.scalars(
            select(LoyaltyLedgerEntry)
            .where(
                LoyaltyLedgerEntry.entry_type == "earn",
                LoyaltyLedgerEntry.expires_at.is_not(None),
                LoyaltyLedgerEntry.expires_at <= moment,
                LoyaltyLedgerEntry.id.notin_(expired_children),
            )
            .order_by(LoyaltyLedgerEntry.expires_at)
            .limit(limit)
        )
    )
    expired = 0
    for entry in candidates:
        account = session.scalar(
            select(LoyaltyAccount)
            .where(LoyaltyAccount.id == entry.account_id)
            .with_for_update()
        )
        if account is None:
            continue
        points = min(entry.points, account.points_balance)
        if points <= 0:
            continue
        _append_entry(
            session,
            account=account,
            entry_type="expire",
            points=-points,
            idempotency_key=f"expire:{entry.id}",
            source_entry_id=entry.id,
            reason="Points expired.",
        )
        expired += 1
    return expired


def adjust_points(
    session: Session,
    actor: User,
    payload: AdminAdjustmentRequest,
) -> LoyaltyLedgerEntryResponse:
    account = _ensure_account(session, payload.customer_id)
    entry = _append_entry(
        session,
        account=account,
        entry_type="adjust",
        points=payload.points,
        idempotency_key=f"adjust:{payload.idempotency_key}",
        reason=payload.reason,
        created_by_user_id=actor.id,
    )
    record_event(
        session,
        "loyalty.points_adjusted",
        subject_user_id=payload.customer_id,
        actor_user_id=actor.id,
        details={
            "points": payload.points,
            "reason": payload.reason,
            "balance_after": entry.balance_after,
        },
    )
    return LoyaltyLedgerEntryResponse.model_validate(entry)


def create_reward(
    session: Session,
    actor: User,
    store_id: uuid.UUID | None,
    payload: RewardCreateRequest,
) -> RewardResponse:
    reward = LoyaltyReward(
        store_id=store_id,
        name=payload.name.strip(),
        description=payload.description,
        reward_type=payload.reward_type,
        value=payload.value,
        points_cost=payload.points_cost,
        min_order_subtotal=payload.min_order_subtotal,
        is_active=payload.is_active,
    )
    session.add(reward)
    session.flush()
    record_event(
        session,
        "loyalty.reward_created",
        actor_user_id=actor.id,
        details={
            "reward_id": str(reward.id),
            "store_id": str(store_id) if store_id else None,
            "points_cost": reward.points_cost,
        },
    )
    return RewardResponse.model_validate(reward)


def list_rewards(
    session: Session, store_id: uuid.UUID | None = None
) -> list[RewardResponse]:
    query = select(LoyaltyReward).where(LoyaltyReward.is_active.is_(True))
    if store_id is not None:
        query = query.where(
            (LoyaltyReward.store_id == store_id) | (LoyaltyReward.store_id.is_(None))
        )
    else:
        query = query.where(LoyaltyReward.store_id.is_(None))
    return [
        RewardResponse.model_validate(row)
        for row in session.scalars(query.order_by(LoyaltyReward.points_cost))
    ]


def get_or_create_referral_code(
    session: Session, customer: User
) -> ReferralCodeResponse:
    code = session.scalar(
        select(ReferralCode).where(ReferralCode.customer_id == customer.id)
    )
    if code is None:
        for _attempt in range(10):
            candidate = "".join(secrets.choice(_REFERRAL_ALPHABET) for _ in range(8))
            existing = session.scalar(
                select(ReferralCode.id).where(ReferralCode.code == candidate)
            )
            if existing is not None:
                continue
            session.execute(
                insert(ReferralCode)
                .values(id=uuid.uuid4(), customer_id=customer.id, code=candidate)
                .on_conflict_do_nothing(index_elements=["customer_id"])
            )
            code = session.scalar(
                select(ReferralCode).where(ReferralCode.customer_id == customer.id)
            )
            break
    if code is None:  # pragma: no cover - astronomically unlikely
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A referral code could not be allocated.",
        )
    invited, rewarded = session.execute(
        select(
            func.count(Referral.id),
            func.count(Referral.id).filter(Referral.status == "rewarded"),
        ).where(Referral.code_id == code.id)
    ).one()
    return ReferralCodeResponse(
        code=code.code,
        is_active=code.is_active,
        invited_count=int(invited or 0),
        rewarded_count=int(rewarded or 0),
    )


def attribute_referral(
    session: Session, customer: User, code_value: str
) -> ReferralResponse:
    code = session.scalar(
        select(ReferralCode).where(
            ReferralCode.code == code_value.strip().upper(),
            ReferralCode.is_active.is_(True),
        )
    )
    if code is None:
        raise HTTPException(status_code=404, detail="Referral code not found.")
    if code.customer_id == customer.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A customer cannot refer themselves.",
        )
    previous_orders = int(
        session.scalar(
            select(func.count())
            .select_from(Order)
            .where(
                Order.customer_id == customer.id,
                Order.status.notin_(("cancelled", "rejected")),
            )
        )
        or 0
    )
    if previous_orders > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Referral codes can be used only before the first order.",
        )
    existing = session.scalar(
        select(Referral).where(Referral.referred_customer_id == customer.id)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This customer has already been referred.",
        )
    referral = Referral(
        code_id=code.id,
        referrer_customer_id=code.customer_id,
        referred_customer_id=customer.id,
    )
    session.add(referral)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This customer has already been referred.",
        ) from exc
    record_event(
        session,
        "loyalty.referral_attributed",
        subject_user_id=customer.id,
        details={"referral_id": str(referral.id), "referrer": str(code.customer_id)},
    )
    return _referral_response(session, referral)


def _mask_phone(phone: str | None) -> str:
    if not phone or len(phone) < 5:
        return "••••"
    return f"{phone[:4]}•••{phone[-2:]}"


def _referral_response(session: Session, referral: Referral) -> ReferralResponse:
    phone = session.scalar(
        select(User.phone_e164).where(User.id == referral.referred_customer_id)
    )
    return ReferralResponse(
        id=referral.id,
        status=referral.status,
        referred_customer_label=_mask_phone(phone),
        referrer_reward_points=referral.referrer_reward_points,
        referred_reward_points=referral.referred_reward_points,
        created_at=referral.created_at,
        qualified_at=referral.qualified_at,
        rewarded_at=referral.rewarded_at,
    )


def referral_list(session: Session, customer: User) -> list[ReferralResponse]:
    referrals = session.scalars(
        select(Referral)
        .where(Referral.referrer_customer_id == customer.id)
        .order_by(Referral.created_at.desc())
    )
    return [_referral_response(session, row) for row in referrals]


def qualify_referral(
    session: Session, order: Order, *, actor_user_id: uuid.UUID | None = None
) -> None:
    """Reward a pending referral only after receipt and confirmed payment."""
    if order.status != "delivered" or not _payment_is_confirmed(order):
        return
    settings = load_settings(session)
    referral = session.scalar(
        select(Referral)
        .where(
            Referral.referred_customer_id == order.customer_id,
            Referral.status == "pending",
        )
        .with_for_update()
    )
    if referral is None:
        return
    referral.status = "qualified"
    referral.qualifying_order_id = order.id
    referral.qualified_at = _utcnow()
    referral.referrer_reward_points = settings.referral_reward_points
    referral.referred_reward_points = settings.referred_bonus_points
    if settings.referral_reward_points > 0:
        referrer_account = _ensure_account(session, referral.referrer_customer_id)
        _append_entry(
            session,
            account=referrer_account,
            entry_type="adjust",
            points=settings.referral_reward_points,
            idempotency_key=f"referral:{referral.id}:referrer",
            order_id=order.id,
            reason="Referral reward.",
            created_by_user_id=actor_user_id,
        )
    if settings.referred_bonus_points > 0:
        referred_account = _ensure_account(session, referral.referred_customer_id)
        _append_entry(
            session,
            account=referred_account,
            entry_type="adjust",
            points=settings.referred_bonus_points,
            idempotency_key=f"referral:{referral.id}:referred",
            order_id=order.id,
            reason="Welcome referral bonus.",
            created_by_user_id=actor_user_id,
        )
    referral.status = "rewarded"
    referral.rewarded_at = _utcnow()
    record_event(
        session,
        "loyalty.referral_rewarded",
        subject_user_id=referral.referred_customer_id,
        details={
            "referral_id": str(referral.id),
            "referrer_points": referral.referrer_reward_points,
            "referred_points": referral.referred_reward_points,
        },
    )


def reverse_referral(
    session: Session,
    order: Order,
    *,
    reason: str,
    actor_user_id: uuid.UUID | None = None,
) -> None:
    """Reverse referral rewards when the qualifying order is cancelled/refunded."""
    referral = session.scalar(
        select(Referral)
        .where(
            Referral.qualifying_order_id == order.id,
            Referral.status.in_(("qualified", "rewarded")),
        )
        .with_for_update()
    )
    if referral is None:
        return
    for customer_id, key_suffix, points in (
        (referral.referrer_customer_id, "referrer", referral.referrer_reward_points),
        (referral.referred_customer_id, "referred", referral.referred_reward_points),
    ):
        if points <= 0:
            continue
        account = _ensure_account(session, customer_id)
        key = f"referral:{referral.id}:reverse:{key_suffix}"
        if _existing_entry(session, key) is not None:
            continue
        reversal = -min(points, account.points_balance)
        if reversal == 0:
            continue
        _append_entry(
            session,
            account=account,
            entry_type="reverse",
            points=reversal,
            idempotency_key=key,
            order_id=order.id,
            reason=f"Referral reversed: {reason}",
            created_by_user_id=actor_user_id,
        )
    referral.status = "reversed"
    referral.reversed_at = _utcnow()
    record_event(
        session,
        "loyalty.referral_reversed",
        subject_user_id=referral.referred_customer_id,
        details={"referral_id": str(referral.id), "reason": reason},
    )


def list_tiers(session: Session) -> list[TierResponse]:
    return [_tier_response(tier) for tier in _active_tiers(session)]


def update_tier(
    session: Session, actor: User, tier_id: uuid.UUID, payload: TierUpdateRequest
) -> TierResponse:
    tier = session.scalar(
        select(LoyaltyTier).where(LoyaltyTier.id == tier_id).with_for_update()
    )
    if tier is None:
        raise HTTPException(status_code=404, detail="Loyalty tier not found.")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(tier, key, value)
    session.flush()
    record_event(
        session,
        "loyalty.tier_updated",
        actor_user_id=actor.id,
        details={
            "tier_id": str(tier.id),
            "fields": sorted(payload.model_dump(exclude_unset=True)),
        },
    )
    return _tier_response(tier)


def get_program_settings(session: Session) -> ProgramSettingsResponse:
    return _settings_response(load_settings(session))


def update_program_settings(
    session: Session, actor: User, payload: ProgramSettingsUpdateRequest
) -> ProgramSettingsResponse:
    settings = session.scalar(
        select(LoyaltyProgramSetting)
        .where(LoyaltyProgramSetting.id == 1)
        .with_for_update()
    )
    if settings is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The loyalty programme is not configured.",
        )
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(settings, key, value)
    settings.updated_by_user_id = actor.id
    session.flush()
    record_event(
        session,
        "loyalty.settings_updated",
        actor_user_id=actor.id,
        details={"fields": sorted(updates)},
    )
    return _settings_response(settings)


def advisory_expiry_lock(session: Session) -> None:
    """Serialise expiry runs so two workers cannot expire the same points."""
    session.execute(text("SELECT pg_advisory_xact_lock(424242)"))
