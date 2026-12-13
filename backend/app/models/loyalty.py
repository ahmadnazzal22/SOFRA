"""Loyalty accounts, an append-only points ledger, tiers, rewards and referrals.

The ledger is the source of truth. ``loyalty_accounts.points_balance`` is a
cached projection kept inside the same transaction as the ledger entry; it is
never edited without a matching ledger row, and the append-only trigger in the
migration makes rewriting history impossible for the application role.

Every entry carries an ``idempotency_key``; duplicate event processing (retries,
replayed commands) is rejected by a unique constraint instead of double-awarding
points.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

LEDGER_ENTRY_TYPES = (
    "earn",
    "redeem",
    "expire",
    "reverse",
    "adjust",
)
REFERRAL_STATUSES = ("pending", "qualified", "rewarded", "reversed", "rejected")
REWARD_TYPES = ("fixed_discount", "free_delivery")
LOYALTY_REVIEW_CASE_STATUSES = ("pending", "keep_points", "reversed_points")
LOYALTY_REVIEW_EVENT_TYPES = ("opened", "keep_points", "reverse_points")
LOYALTY_REVIEW_DECISIONS = ("KEEP_POINTS", "REVERSE_POINTS")


class LoyaltyTier(Base):
    __tablename__ = "loyalty_tiers"
    __table_args__ = (
        CheckConstraint("rank >= 0", name="ck_loyalty_tiers_rank_nonnegative"),
        CheckConstraint(
            "min_lifetime_points >= 0", name="ck_loyalty_tiers_min_points_nonnegative"
        ),
        CheckConstraint(
            "earn_multiplier >= 1 AND earn_multiplier <= 10",
            name="ck_loyalty_tiers_earn_multiplier",
        ),
        CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_loyalty_tiers_discount_percent",
        ),
        UniqueConstraint("key", name="uq_loyalty_tiers_key"),
        UniqueConstraint("rank", name="uq_loyalty_tiers_rank"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    key: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    min_lifetime_points: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    earn_multiplier: Mapped[Decimal] = mapped_column(
        Numeric(5, 3), default=Decimal("1"), server_default="1", nullable=False
    )
    discount_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("0"), server_default="0", nullable=False
    )
    free_delivery_threshold: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )


class LoyaltyProgramSetting(Base):
    """The single configurable loyalty policy row (``id = 1``).

    These values are business-policy placeholders and require owner approval
    before production use; they are configurable in the database rather than
    hardcoded so a decision never requires a code change.
    """

    __tablename__ = "loyalty_program_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_loyalty_program_single_row"),
        CheckConstraint(
            "points_per_currency_unit >= 0",
            name="ck_loyalty_program_points_rate_nonnegative",
        ),
        CheckConstraint(
            "redemption_value_per_point >= 0",
            name="ck_loyalty_program_redeem_value_nonnegative",
        ),
        CheckConstraint(
            "max_redeem_percent >= 0 AND max_redeem_percent <= 100",
            name="ck_loyalty_program_max_redeem_percent",
        ),
        CheckConstraint("min_redeem_points >= 0", name="ck_loyalty_program_min_redeem"),
        CheckConstraint(
            "points_expiry_days >= 0", name="ck_loyalty_program_expiry_nonnegative"
        ),
        CheckConstraint(
            "referral_reward_points >= 0 AND referred_bonus_points >= 0",
            name="ck_loyalty_program_referral_points",
        ),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)
    points_per_currency_unit: Mapped[Decimal] = mapped_column(
        Numeric(9, 3), default=Decimal("1"), server_default="1", nullable=False
    )
    redemption_value_per_point: Mapped[Decimal] = mapped_column(
        Numeric(9, 6), default=Decimal("0.005"), server_default="0.005", nullable=False
    )
    max_redeem_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), default=Decimal("50"), server_default="50", nullable=False
    )
    min_redeem_points: Mapped[int] = mapped_column(
        Integer, default=100, server_default="100", nullable=False
    )
    points_expiry_days: Mapped[int] = mapped_column(
        Integer, default=365, server_default="365", nullable=False
    )
    referral_reward_points: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    referred_bonus_points: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class LoyaltyAccount(Base):
    __tablename__ = "loyalty_accounts"
    __table_args__ = (
        CheckConstraint(
            "points_balance >= 0", name="ck_loyalty_accounts_balance_nonnegative"
        ),
        CheckConstraint(
            "lifetime_points >= 0", name="ck_loyalty_accounts_lifetime_nonnegative"
        ),
        CheckConstraint("version >= 1", name="ck_loyalty_accounts_version_positive"),
        UniqueConstraint("customer_id", name="uq_loyalty_accounts_customer"),
        Index("ix_loyalty_accounts_tier", "tier_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    tier_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("loyalty_tiers.id", ondelete="RESTRICT")
    )
    points_balance: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    lifetime_points: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    version: Mapped[int] = mapped_column(
        Integer, default=1, server_default="1", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    tier: Mapped[LoyaltyTier | None] = relationship()
    entries: Mapped[list[LoyaltyLedgerEntry]] = relationship(back_populates="account")


class LoyaltyLedgerEntry(Base):
    """One append-only points movement.

    ``points`` is signed: positive for earn/adjust-up, negative for
    redeem/expire/adjust-down. ``balance_after`` is the account balance
    immediately after this entry, so the history can be audited without replaying
    the whole ledger.
    """

    __tablename__ = "loyalty_ledger_entries"
    __table_args__ = (
        CheckConstraint(
            "entry_type IN ('earn', 'redeem', 'expire', 'reverse', 'adjust')",
            name="ck_loyalty_ledger_entry_type",
        ),
        CheckConstraint("points <> 0", name="ck_loyalty_ledger_points_nonzero"),
        CheckConstraint(
            "balance_after >= 0", name="ck_loyalty_ledger_balance_nonnegative"
        ),
        CheckConstraint(
            "(entry_type = 'redeem' AND points < 0) "
            "OR (entry_type = 'expire' AND points < 0) "
            "OR (entry_type IN ('earn') AND points > 0) "
            "OR entry_type IN ('reverse', 'adjust')",
            name="ck_loyalty_ledger_sign",
        ),
        UniqueConstraint("idempotency_key", name="uq_loyalty_ledger_idempotency_key"),
        Index("ix_loyalty_ledger_account_created", "account_id", "created_at"),
        Index("ix_loyalty_ledger_order", "order_id"),
        Index("ix_loyalty_ledger_expiry", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("loyalty_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT")
    )
    reward_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("loyalty_rewards.id", ondelete="RESTRICT")
    )
    entry_type: Mapped[str] = mapped_column(String(16), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    balance_after: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("loyalty_ledger_entries.id", ondelete="RESTRICT")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    account: Mapped[LoyaltyAccount] = relationship(back_populates="entries")


class LoyaltyReward(Base):
    __tablename__ = "loyalty_rewards"
    __table_args__ = (
        CheckConstraint(
            "reward_type IN ('fixed_discount', 'free_delivery')",
            name="ck_loyalty_rewards_type",
        ),
        CheckConstraint("points_cost > 0", name="ck_loyalty_rewards_cost_positive"),
        CheckConstraint("value >= 0", name="ck_loyalty_rewards_value_nonnegative"),
        CheckConstraint(
            "min_order_subtotal >= 0",
            name="ck_loyalty_rewards_min_order_nonnegative",
        ),
        Index("ix_loyalty_rewards_store_active", "store_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stores.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    reward_type: Mapped[str] = mapped_column(String(24), nullable=False)
    value: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    points_cost: Mapped[int] = mapped_column(Integer, nullable=False)
    min_order_subtotal: Mapped[Decimal] = mapped_column(
        Numeric(10, 3), default=Decimal("0"), server_default="0", nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ReferralCode(Base):
    __tablename__ = "referral_codes"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z0-9]{6,16}$'", name="ck_referral_codes_format"),
        UniqueConstraint("code", name="uq_referral_codes_code"),
        UniqueConstraint("customer_id", name="uq_referral_codes_customer"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="true", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Referral(Base):
    """One attributed referral per referred customer, ever.

    ``uq_referrals_referred_customer`` prevents a customer from being attributed
    twice (for example by re-registering with another code).
    """

    __tablename__ = "referrals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'qualified', 'rewarded', 'reversed', 'rejected')",
            name="ck_referrals_status",
        ),
        CheckConstraint(
            "referrer_customer_id <> referred_customer_id",
            name="ck_referrals_no_self_referral",
        ),
        CheckConstraint(
            "referrer_reward_points >= 0 AND referred_reward_points >= 0",
            name="ck_referrals_points_nonnegative",
        ),
        UniqueConstraint("referred_customer_id", name="uq_referrals_referred_customer"),
        Index("ix_referrals_referrer_status", "referrer_customer_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("referral_codes.id", ondelete="RESTRICT"), nullable=False
    )
    referrer_customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    referred_customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending", nullable=False
    )
    qualifying_order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT")
    )
    referrer_reward_points: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    referred_reward_points: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    qualified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rewarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoyaltyReviewCase(Base):
    """An admin-review case opened by a customer cancellation.

    The original customer text and references are immutable. Only the terminal
    status may move from ``pending`` to a recorded decision, and only when a
    matching immutable decision event is written in the same transaction.
    """

    __tablename__ = "loyalty_review_cases"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'keep_points', 'reversed_points')",
            name="ck_loyalty_review_cases_status",
        ),
        UniqueConstraint("order_id", name="uq_loyalty_review_cases_order"),
        Index("ix_loyalty_review_cases_customer_status", "customer_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(16), default="pending", server_default="pending", nullable=False
    )
    original_reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    opened_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    events: Mapped[list[LoyaltyReviewEvent]] = relationship(
        back_populates="case", cascade="all, delete-orphan"
    )


class LoyaltyReviewEvent(Base):
    """One immutable event in an admin-review case's history."""

    __tablename__ = "loyalty_review_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('opened', 'keep_points', 'reverse_points')",
            name="ck_loyalty_review_events_type",
        ),
        UniqueConstraint(
            "idempotency_key", name="uq_loyalty_review_events_idempotency"
        ),
        UniqueConstraint("case_id", "event_type", name="uq_loyalty_review_events_open"),
        Index("ix_loyalty_review_events_case_created", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("loyalty_review_cases.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    case: Mapped[LoyaltyReviewCase] = relationship(back_populates="events")


class LoyaltyReviewDecision(Base):
    """The single, immutable final decision for a loyalty review case.

    A unique ``case_id`` is the database-level guard against a second decision.
    The decision never performs a financial movement; a ``REVERSE_POINTS``
    decision may append one linked loyalty-ledger reversal in the same service
    transaction.
    """

    __tablename__ = "loyalty_review_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('KEEP_POINTS', 'REVERSE_POINTS')",
            name="ck_loyalty_review_decisions_decision",
        ),
        CheckConstraint(
            "length(btrim(reason)) > 0", name="ck_loyalty_review_decisions_reason"
        ),
        UniqueConstraint("case_id", name="uq_loyalty_review_decisions_case"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    case_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("loyalty_review_cases.id", ondelete="RESTRICT"), nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("loyalty_review_events.id", ondelete="SET NULL")
    )
    reversal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("loyalty_ledger_entries.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    case: Mapped[LoyaltyReviewCase] = relationship()


class LoyaltyReviewDecisionAuthorization(Base):
    """Owner-designated admin allowed to decide loyalty review cases.

    No rows are seeded. This is not a new permission or role: the actor must
    still be a global ``admin`` with a verified administrative session. The row
    is the explicit owner designation required before any decision is accepted.
    """

    __tablename__ = "loyalty_review_decision_authorizations"
    __table_args__ = (
        CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_loyalty_review_decision_authorizations_reason",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
