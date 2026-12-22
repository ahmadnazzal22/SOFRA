"""Promotions, delivery pricing and loyalty ledger.

Additive migration:

* promotion campaigns with branch/item/category targeting and redemption records;
* versioned delivery pricing policies, geographic zones, an append-only fuel
  price history and a fee-quote audit trail;
* loyalty tiers, a single configurable programme policy, accounts, an append-only
  points ledger, a reward catalogue and referrals;
* order snapshot columns plus database-checked arithmetic invariants.

It also merges the two pre-existing Alembic heads (``c20261113mfa`` and
``d20261117assistantmemory``) so ``alembic upgrade head`` is unambiguous.

No business amounts are seeded: a default delivery fee or loyalty rate is an
owner decision, so only structural rows (tiers, programme settings, permissions)
are created, with neutral values documented in ``docs/pricing``. The four
permission keys below intentionally repeat the Phase C catalogue so this
migration is self-contained when replayed from an earlier chain; all inserts
are idempotent and shared rows are deliberately left in place on downgrade.

Revision ID: d20261120pyld
Revises: c20261113mfa, d20261117assistantmemory
"""

from __future__ import annotations

import os
import uuid

import sqlalchemy as sa
from alembic import context, op
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision = "d20261120pyld"
down_revision = ("c20261113mfa", "d20261117assistantmemory")
branch_labels = None
depends_on = None

_NAMESPACE = uuid.UUID("6f1c2f5e-6b0b-4f5a-9d1e-2b5a7c9e8f10")

NEW_PERMISSIONS: dict[str, str] = {
    "promotions.read": "View promotions and campaign performance",
    "promotions.manage": "Create, edit, schedule and pause promotions",
    "delivery.pricing.read": "View delivery pricing policies and zones",
    "delivery.pricing.manage": "Configure delivery pricing policies and zones",
}

NEW_GRANTS: dict[str, tuple[str, ...]] = {
    "owner": (
        "promotions.read",
        "promotions.manage",
        "delivery.pricing.read",
        "delivery.pricing.manage",
    ),
    "manager": (
        "promotions.read",
        "promotions.manage",
        "delivery.pricing.read",
    ),
}


def _permission_id(key: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"sofra-permission:{key}"))


def _execute_seed(sql: str, params: dict[str, str | int]) -> None:
    """Run a seed statement online or render literals for offline SQL.

    Offline Alembic connections return ``None`` from ``execute()`` and render
    bound parameters as ``NULL``. Inline literals are safe here because every
    value comes from the constant catalogues in this migration.
    """
    statement = sa.text(sql)
    if context.is_offline_mode():
        for name, value in params.items():
            statement = statement.bindparams(
                sa.bindparam(name, value, literal_execute=True)
            )
        op.execute(statement)
    else:
        op.get_bind().execute(statement, params)


def upgrade() -> None:
    # ------------------------------------------------------------------ loyalty
    op.create_table(
        "loyalty_tiers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column(
            "min_lifetime_points", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "earn_multiplier", sa.Numeric(5, 3), server_default="1", nullable=False
        ),
        sa.Column(
            "discount_percent", sa.Numeric(5, 2), server_default="0", nullable=False
        ),
        sa.Column("free_delivery_threshold", sa.Numeric(10, 3), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.CheckConstraint("rank >= 0", name="ck_loyalty_tiers_rank_nonnegative"),
        sa.CheckConstraint(
            "min_lifetime_points >= 0",
            name="ck_loyalty_tiers_min_points_nonnegative",
        ),
        sa.CheckConstraint(
            "earn_multiplier >= 1 AND earn_multiplier <= 10",
            name="ck_loyalty_tiers_earn_multiplier",
        ),
        sa.CheckConstraint(
            "discount_percent >= 0 AND discount_percent <= 100",
            name="ck_loyalty_tiers_discount_percent",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key", name="uq_loyalty_tiers_key"),
        sa.UniqueConstraint("rank", name="uq_loyalty_tiers_rank"),
    if_not_exists=True,
    )
    op.create_table(
        "loyalty_program_settings",
        sa.Column("id", sa.SmallInteger(), nullable=False),
        sa.Column(
            "points_per_currency_unit",
            sa.Numeric(9, 3),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "redemption_value_per_point",
            sa.Numeric(9, 6),
            server_default="0.005",
            nullable=False,
        ),
        sa.Column(
            "max_redeem_percent", sa.Numeric(5, 2), server_default="50", nullable=False
        ),
        sa.Column(
            "min_redeem_points", sa.Integer(), server_default="100", nullable=False
        ),
        sa.Column(
            "points_expiry_days", sa.Integer(), server_default="365", nullable=False
        ),
        sa.Column(
            "referral_reward_points", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "referred_bonus_points", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_by_user_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_loyalty_program_single_row"),
        sa.CheckConstraint(
            "points_per_currency_unit >= 0",
            name="ck_loyalty_program_points_rate_nonnegative",
        ),
        sa.CheckConstraint(
            "redemption_value_per_point >= 0",
            name="ck_loyalty_program_redeem_value_nonnegative",
        ),
        sa.CheckConstraint(
            "max_redeem_percent >= 0 AND max_redeem_percent <= 100",
            name="ck_loyalty_program_max_redeem_percent",
        ),
        sa.CheckConstraint(
            "min_redeem_points >= 0", name="ck_loyalty_program_min_redeem"
        ),
        sa.CheckConstraint(
            "points_expiry_days >= 0",
            name="ck_loyalty_program_expiry_nonnegative",
        ),
        sa.CheckConstraint(
            "referral_reward_points >= 0 AND referred_bonus_points >= 0",
            name="ck_loyalty_program_referral_points",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    if_not_exists=True,
    )
    op.create_table(
        "loyalty_rewards",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("reward_type", sa.String(length=24), nullable=False),
        sa.Column("value", sa.Numeric(10, 3), server_default="0", nullable=False),
        sa.Column("points_cost", sa.Integer(), nullable=False),
        sa.Column(
            "min_order_subtotal", sa.Numeric(10, 3), server_default="0", nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "reward_type IN ('fixed_discount', 'free_delivery')",
            name="ck_loyalty_rewards_type",
        ),
        sa.CheckConstraint("points_cost > 0", name="ck_loyalty_rewards_cost_positive"),
        sa.CheckConstraint("value >= 0", name="ck_loyalty_rewards_value_nonnegative"),
        sa.CheckConstraint(
            "min_order_subtotal >= 0",
            name="ck_loyalty_rewards_min_order_nonnegative",
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_loyalty_rewards_store_active ON loyalty_rewards (store_id, is_active)")
    op.create_table(
        "loyalty_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("tier_id", sa.Uuid(), nullable=True),
        sa.Column("points_balance", sa.Integer(), server_default="0", nullable=False),
        sa.Column("lifetime_points", sa.Integer(), server_default="0", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "points_balance >= 0", name="ck_loyalty_accounts_balance_nonnegative"
        ),
        sa.CheckConstraint(
            "lifetime_points >= 0", name="ck_loyalty_accounts_lifetime_nonnegative"
        ),
        sa.CheckConstraint("version >= 1", name="ck_loyalty_accounts_version_positive"),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tier_id"], ["loyalty_tiers.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_id", name="uq_loyalty_accounts_customer"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_loyalty_accounts_tier ON loyalty_accounts (tier_id)")
    op.create_table(
        "loyalty_ledger_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=True),
        sa.Column("reward_id", sa.Uuid(), nullable=True),
        sa.Column("entry_type", sa.String(length=16), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("balance_after", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_entry_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "entry_type IN ('earn', 'redeem', 'expire', 'reverse', 'adjust')",
            name="ck_loyalty_ledger_entry_type",
        ),
        sa.CheckConstraint("points <> 0", name="ck_loyalty_ledger_points_nonzero"),
        sa.CheckConstraint(
            "balance_after >= 0", name="ck_loyalty_ledger_balance_nonnegative"
        ),
        sa.CheckConstraint(
            "(entry_type = 'redeem' AND points < 0) "
            "OR (entry_type = 'expire' AND points < 0) "
            "OR (entry_type IN ('earn') AND points > 0) "
            "OR entry_type IN ('reverse', 'adjust')",
            name="ck_loyalty_ledger_sign",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["loyalty_accounts.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["reward_id"], ["loyalty_rewards.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_entry_id"],
            ["loyalty_ledger_entries.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_loyalty_ledger_idempotency_key"
        ),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_loyalty_ledger_account_created ON loyalty_ledger_entries (account_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_loyalty_ledger_order ON loyalty_ledger_entries (order_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_loyalty_ledger_expiry ON loyalty_ledger_entries (expires_at)")
    op.create_table(
        "referral_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "code ~ '^[A-Z0-9]{6,16}$'", name="ck_referral_codes_format"
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_referral_codes_code"),
        sa.UniqueConstraint("customer_id", name="uq_referral_codes_customer"),
    if_not_exists=True,
    )
    op.create_table(
        "referrals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code_id", sa.Uuid(), nullable=False),
        sa.Column("referrer_customer_id", sa.Uuid(), nullable=False),
        sa.Column("referred_customer_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column("qualifying_order_id", sa.Uuid(), nullable=True),
        sa.Column(
            "referrer_reward_points", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "referred_reward_points", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("qualified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rewarded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'qualified', 'rewarded', 'reversed', 'rejected')",
            name="ck_referrals_status",
        ),
        sa.CheckConstraint(
            "referrer_customer_id <> referred_customer_id",
            name="ck_referrals_no_self_referral",
        ),
        sa.CheckConstraint(
            "referrer_reward_points >= 0 AND referred_reward_points >= 0",
            name="ck_referrals_points_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["code_id"], ["referral_codes.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["referrer_customer_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["referred_customer_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["qualifying_order_id"], ["orders.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "referred_customer_id", name="uq_referrals_referred_customer"
        ),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_referrals_referrer_status ON referrals (referrer_customer_id, status)")

    # --------------------------------------------------------------- promotions
    op.create_table(
        "promotions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("promotion_type", sa.String(length=24), nullable=False),
        sa.Column(
            "applies_to", sa.String(length=16), server_default="order", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=16), server_default="draft", nullable=False
        ),
        sa.Column(
            "currency", sa.String(length=3), server_default="JOD", nullable=False
        ),
        sa.Column("code", sa.String(length=40), nullable=True),
        sa.Column("percent_off", sa.Numeric(5, 2), nullable=True),
        sa.Column("amount_off", sa.Numeric(10, 3), nullable=True),
        sa.Column("max_discount_amount", sa.Numeric(10, 3), nullable=True),
        sa.Column(
            "min_order_subtotal", sa.Numeric(10, 3), server_default="0", nullable=False
        ),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("weekday_mask", sa.Integer(), server_default="127", nullable=False),
        sa.Column("daily_start_time", sa.Time(), nullable=True),
        sa.Column("daily_end_time", sa.Time(), nullable=True),
        sa.Column("total_redemption_limit", sa.Integer(), nullable=True),
        sa.Column("per_customer_limit", sa.Integer(), nullable=True),
        sa.Column(
            "first_order_only", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column(
            "new_customer_only", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("min_loyalty_tier_rank", sa.Integer(), nullable=True),
        sa.Column("priority", sa.Integer(), server_default="100", nullable=False),
        sa.Column("stackable", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("exclusion_group", sa.String(length=64), nullable=True),
        sa.Column("auto_apply", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "promotion_type IN ('percent', 'fixed', 'free_delivery', "
            "'delivery_percent', 'delivery_fixed')",
            name="ck_promotions_type",
        ),
        sa.CheckConstraint(
            "applies_to IN ('order', 'item', 'category', 'delivery')",
            name="ck_promotions_scope",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'scheduled', 'active', 'paused', 'ended')",
            name="ck_promotions_status",
        ),
        sa.CheckConstraint(
            "(applies_to = 'delivery') = (promotion_type IN "
            "('free_delivery', 'delivery_percent', 'delivery_fixed'))",
            name="ck_promotions_scope_type_consistency",
        ),
        sa.CheckConstraint(
            "(promotion_type IN ('percent', 'delivery_percent') "
            "AND percent_off IS NOT NULL AND percent_off > 0 AND percent_off <= 100) "
            "OR (promotion_type IN ('fixed', 'delivery_fixed') "
            "AND amount_off IS NOT NULL AND amount_off > 0) "
            "OR (promotion_type = 'free_delivery' AND percent_off IS NULL "
            "AND amount_off IS NULL)",
            name="ck_promotions_discount_shape",
        ),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_promotions_currency"),
        sa.CheckConstraint(
            "min_order_subtotal >= 0", name="ck_promotions_min_order_nonnegative"
        ),
        sa.CheckConstraint(
            "max_discount_amount IS NULL OR max_discount_amount > 0",
            name="ck_promotions_max_discount_positive",
        ),
        sa.CheckConstraint(
            "total_redemption_limit IS NULL OR total_redemption_limit >= 0",
            name="ck_promotions_total_limit_nonnegative",
        ),
        sa.CheckConstraint(
            "per_customer_limit IS NULL OR per_customer_limit >= 0",
            name="ck_promotions_customer_limit_nonnegative",
        ),
        sa.CheckConstraint(
            "weekday_mask BETWEEN 0 AND 127", name="ck_promotions_weekday_mask"
        ),
        sa.CheckConstraint(
            "(daily_start_time IS NULL) = (daily_end_time IS NULL)",
            name="ck_promotions_daily_window_pair",
        ),
        sa.CheckConstraint(
            "starts_at IS NULL OR ends_at IS NULL OR ends_at > starts_at",
            name="ck_promotions_dates_ordered",
        ),
        sa.CheckConstraint(
            "code IS NULL OR code ~ '^[A-Z0-9][A-Z0-9_-]{2,39}$'",
            name="ck_promotions_code_format",
        ),
        sa.CheckConstraint("version >= 1", name="ck_promotions_version_positive"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_promotions_code"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_promotions_store_status ON promotions (store_id, status)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_promotions_window ON promotions (status, starts_at, ends_at)")
    op.create_table(
        "promotion_branches",
        sa.Column("promotion_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["promotion_id"], ["promotions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("promotion_id", "branch_id"),
    if_not_exists=True,
    )
    op.create_table(
        "promotion_items",
        sa.Column("promotion_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["promotion_id"], ["promotions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("promotion_id", "item_id"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_promotion_items_item ON promotion_items (item_id)")
    op.create_table(
        "promotion_categories",
        sa.Column("promotion_id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["promotion_id"], ["promotions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("promotion_id", "category_id"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_promotion_categories_category ON promotion_categories (category_id)")
    op.create_table(
        "promotion_redemptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("promotion_id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("code_used", sa.String(length=40), nullable=True),
        sa.Column("discount_amount", sa.Numeric(10, 3), nullable=False),
        sa.Column(
            "delivery_discount", sa.Numeric(10, 3), server_default="0", nullable=False
        ),
        sa.Column(
            "status", sa.String(length=16), server_default="applied", nullable=False
        ),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversal_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('applied', 'reversed')", name="ck_promotion_redemptions_status"
        ),
        sa.CheckConstraint(
            "discount_amount >= 0", name="ck_promotion_redemptions_amount_nonnegative"
        ),
        sa.CheckConstraint(
            "delivery_discount >= 0",
            name="ck_promotion_redemptions_delivery_nonnegative",
        ),
        sa.CheckConstraint(
            "reversed_at IS NULL OR status = 'reversed'",
            name="ck_promotion_redemptions_reversal_state",
        ),
        sa.ForeignKeyConstraint(
            ["promotion_id"], ["promotions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "promotion_id", "order_id", name="uq_promotion_redemptions_order"
        ),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_promotion_redemptions_customer ON promotion_redemptions (customer_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_promotion_redemptions_promotion ON promotion_redemptions (promotion_id, created_at)")

    # -------------------------------------------------------- delivery pricing
    op.create_table(
        "delivery_pricing_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column(
            "scope_key", sa.String(length=16), server_default="global", nullable=False
        ),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column(
            "currency", sa.String(length=3), server_default="JOD", nullable=False
        ),
        sa.Column("base_fee", sa.Numeric(10, 3), nullable=False),
        sa.Column(
            "included_distance_m", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("per_km_fee", sa.Numeric(10, 3), server_default="0", nullable=False),
        sa.Column("min_fee", sa.Numeric(10, 3), server_default="0", nullable=False),
        sa.Column("max_fee", sa.Numeric(10, 3), nullable=True),
        sa.Column("free_delivery_threshold", sa.Numeric(10, 3), nullable=True),
        sa.Column("fuel_reference_price_per_litre", sa.Numeric(9, 4), nullable=True),
        sa.Column("fuel_surcharge_per_km", sa.Numeric(9, 4), nullable=True),
        sa.Column("fuel_surcharge_cap", sa.Numeric(10, 3), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default="draft", nullable=False
        ),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'paused', 'archived')",
            name="ck_delivery_pricing_policies_status",
        ),
        sa.CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_delivery_pricing_policies_currency",
        ),
        sa.CheckConstraint(
            "base_fee >= 0 AND per_km_fee >= 0 AND min_fee >= 0",
            name="ck_delivery_pricing_policies_fees_nonnegative",
        ),
        sa.CheckConstraint(
            "included_distance_m >= 0",
            name="ck_delivery_pricing_policies_included_nonnegative",
        ),
        sa.CheckConstraint(
            "max_fee IS NULL OR max_fee >= min_fee",
            name="ck_delivery_pricing_policies_max_gte_min",
        ),
        sa.CheckConstraint(
            "free_delivery_threshold IS NULL OR free_delivery_threshold >= 0",
            name="ck_delivery_pricing_policies_free_threshold",
        ),
        sa.CheckConstraint(
            "fuel_reference_price_per_litre IS NULL "
            "OR fuel_reference_price_per_litre > 0",
            name="ck_delivery_pricing_policies_fuel_reference_positive",
        ),
        sa.CheckConstraint(
            "fuel_surcharge_per_km IS NULL OR fuel_surcharge_per_km >= 0",
            name="ck_delivery_pricing_policies_fuel_surcharge_nonnegative",
        ),
        sa.CheckConstraint(
            "fuel_surcharge_per_km IS NULL "
            "OR fuel_reference_price_per_litre IS NOT NULL",
            name="ck_delivery_pricing_policies_fuel_reference_required",
        ),
        sa.CheckConstraint(
            "fuel_surcharge_cap IS NULL OR fuel_surcharge_cap >= 0",
            name="ck_delivery_pricing_policies_fuel_cap_nonnegative",
        ),
        sa.CheckConstraint(
            "version >= 1", name="ck_delivery_pricing_policies_version_positive"
        ),
        sa.CheckConstraint(
            "branch_id IS NULL OR store_id IS NOT NULL",
            name="ck_delivery_pricing_policies_branch_requires_store",
        ),
        sa.CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL "
            "OR effective_to > effective_from",
            name="ck_delivery_pricing_policies_effective_window",
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    if_not_exists=True,
    )
    _conn = op.get_bind()
    _existing_indexes = {
        row[0]
        for row in _conn.execute(
            sa.text(
                "SELECT indexname FROM pg_indexes WHERE tablename = 'delivery_pricing_policies'"
            )
        ).fetchall()
    }
    if "uq_delivery_pricing_active_branch" not in _existing_indexes:
        op.create_index(
            "uq_delivery_pricing_active_branch",
            "delivery_pricing_policies",
            ["branch_id"],
            unique=True,
            postgresql_where=sa.text("status = 'active' AND branch_id IS NOT NULL"),
        )
    if "uq_delivery_pricing_active_store" not in _existing_indexes:
        op.create_index(
            "uq_delivery_pricing_active_store",
            "delivery_pricing_policies",
            ["store_id"],
            unique=True,
            postgresql_where=sa.text(
                "status = 'active' AND branch_id IS NULL AND store_id IS NOT NULL"
            ),
        )
    if "uq_delivery_pricing_active_global" not in _existing_indexes:
        op.create_index(
            "uq_delivery_pricing_active_global",
            "delivery_pricing_policies",
            ["scope_key"],
            unique=True,
            postgresql_where=sa.text(
                "status = 'active' AND branch_id IS NULL AND store_id IS NULL"
            ),
        )
    op.execute("CREATE INDEX IF NOT EXISTS ix_delivery_pricing_store_status ON delivery_pricing_policies (store_id, status)")
    op.create_table(
        "delivery_zones",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "boundary",
            Geometry(geometry_type="POLYGON", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column(
            "fee_multiplier", sa.Numeric(5, 3), server_default="1", nullable=False
        ),
        sa.Column("min_fee", sa.Numeric(10, 3), nullable=True),
        sa.Column("max_fee", sa.Numeric(10, 3), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("fee_multiplier > 0", name="ck_delivery_zones_multiplier"),
        sa.CheckConstraint(
            "min_fee IS NULL OR min_fee >= 0",
            name="ck_delivery_zones_min_fee_nonnegative",
        ),
        sa.CheckConstraint(
            "max_fee IS NULL OR min_fee IS NULL OR max_fee >= min_fee",
            name="ck_delivery_zones_max_gte_min",
        ),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("branch_id", "name", name="uq_delivery_zones_branch_name"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_delivery_zones_boundary_gist ON delivery_zones USING gist (boundary)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_delivery_zones_branch_active ON delivery_zones (branch_id, is_active)")
    op.create_table(
        "delivery_fuel_prices",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "fuel_type", sa.String(length=24), server_default="diesel", nullable=False
        ),
        sa.Column("price_per_litre", sa.Numeric(9, 4), nullable=False),
        sa.Column("previous_price_per_litre", sa.Numeric(9, 4), nullable=True),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("price_per_litre > 0", name="ck_fuel_price_positive"),
        sa.CheckConstraint(
            "fuel_type IN ('diesel', 'gasoline_95', 'gasoline_90')",
            name="ck_fuel_price_type",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_fuel_prices_type_effective ON delivery_fuel_prices (fuel_type, effective_from)")
    op.create_table(
        "delivery_fee_quotes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=True),
        sa.Column("branch_id", sa.Uuid(), nullable=True),
        sa.Column("customer_id", sa.Uuid(), nullable=True),
        sa.Column("policy_id", sa.Uuid(), nullable=True),
        sa.Column("zone_id", sa.Uuid(), nullable=True),
        sa.Column("fuel_price_id", sa.Uuid(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("distance_m", sa.Integer(), nullable=True),
        sa.Column("fee_total", sa.Numeric(10, 3), nullable=True),
        sa.Column(
            "status", sa.String(length=16), server_default="quoted", nullable=False
        ),
        sa.Column("failure_reason", sa.String(length=300), nullable=True),
        sa.Column("breakdown", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('quoted', 'ordered', 'failed')",
            name="ck_delivery_fee_quotes_status",
        ),
        sa.CheckConstraint(
            "distance_m IS NULL OR distance_m >= 0",
            name="ck_delivery_fee_quotes_distance_nonnegative",
        ),
        sa.CheckConstraint(
            "fee_total IS NULL OR fee_total >= 0",
            name="ck_delivery_fee_quotes_fee_nonnegative",
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["customer_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["policy_id"], ["delivery_pricing_policies.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["zone_id"], ["delivery_zones.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["fuel_price_id"], ["delivery_fuel_prices.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    if_not_exists=True,
    )
    op.execute("CREATE INDEX IF NOT EXISTS ix_delivery_fee_quotes_branch_created ON delivery_fee_quotes (branch_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_delivery_fee_quotes_status_created ON delivery_fee_quotes (status, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_delivery_fee_quotes_order ON delivery_fee_quotes (order_id)")

    # ------------------------------------------------------- order integration
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS promotion_discount NUMERIC(10, 3) DEFAULT \'0\' NOT NULL')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_discount NUMERIC(10, 3) DEFAULT \'0\' NOT NULL')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS loyalty_discount NUMERIC(10, 3) DEFAULT \'0\' NOT NULL')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS discount_total NUMERIC(10, 3) DEFAULT \'0\' NOT NULL')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS loyalty_points_redeemed INTEGER DEFAULT \'0\' NOT NULL')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS coupon_code VARCHAR(40)')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_distance_m INTEGER')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_pricing_policy_id UUID')
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'fk_orders_delivery_pricing_policy'
                  AND conrelid = 'orders'::regclass
            ) THEN
                ALTER TABLE orders
                ADD CONSTRAINT fk_orders_delivery_pricing_policy
                FOREIGN KEY (delivery_pricing_policy_id)
                REFERENCES delivery_pricing_policies (id) ON DELETE RESTRICT;
            END IF;
        END $$;
    """)
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS delivery_fee_breakdown JSONB')
    op.execute('ALTER TABLE orders ADD COLUMN IF NOT EXISTS promotion_snapshot JSONB')
    _checks_pyld = [
        ("ck_orders_discount_total_consistent", "orders", "discount_total = promotion_discount + loyalty_discount"),
        ("ck_orders_discounts_nonnegative", "orders", "promotion_discount >= 0 AND loyalty_discount >= 0 AND delivery_discount >= 0 AND discount_total >= 0"),
        ("ck_orders_discount_within_subtotal", "orders", "discount_total <= subtotal"),
        ("ck_orders_total_consistent", "orders", "total = subtotal - discount_total + delivery_fee"),
        ("ck_orders_loyalty_points_nonnegative", "orders", "loyalty_points_redeemed >= 0"),
        ("ck_orders_delivery_distance_nonnegative", "orders", "delivery_distance_m IS NULL OR delivery_distance_m >= 0"),
    ]
    _checks_pyld_sql: list[str] = [
        f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = '{_name}' AND conrelid = '{_table}'::regclass
                ) THEN
                    ALTER TABLE {_table} ADD CONSTRAINT {_name} CHECK ({_cond});
                END IF;
            END $$;
        """
        for _name, _table, _cond in _checks_pyld
    ]
    for _statement in _checks_pyld_sql:
        op.execute(_statement)
    op.execute('ALTER TABLE order_items ADD COLUMN IF NOT EXISTS discount_amount NUMERIC(10, 3) DEFAULT \'0\' NOT NULL')
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_order_items_discount_within_line'
                  AND conrelid = 'order_items'::regclass
            ) THEN
                ALTER TABLE order_items
                ADD CONSTRAINT ck_order_items_discount_within_line
                CHECK (discount_amount >= 0 AND discount_amount <= line_total);
            END IF;
        END $$;
    """)

    # ------------------------------------------------------- append-only guards
    # ``sofra_core`` keeps this project's tables out of the older application's
    # ``public`` schema on the shared test database; unset keeps ``public``.
    _SCHEMA = os.getenv("SOFRA_DB_SCHEMA") or "sofra_core"
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {_SCHEMA}.loyalty_ledger_reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'loyalty_ledger_entries is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_ledger_append_only ON {_SCHEMA}.loyalty_ledger_entries"
    )
    op.execute(
        f"CREATE TRIGGER trg_loyalty_ledger_append_only "
        f"BEFORE UPDATE OR DELETE ON {_SCHEMA}.loyalty_ledger_entries "
        f"FOR EACH ROW EXECUTE FUNCTION {_SCHEMA}.loyalty_ledger_reject_mutation()"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_ledger_no_truncate ON {_SCHEMA}.loyalty_ledger_entries"
    )
    op.execute(
        f"CREATE TRIGGER trg_loyalty_ledger_no_truncate "
        f"BEFORE TRUNCATE ON {_SCHEMA}.loyalty_ledger_entries "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {_SCHEMA}.loyalty_ledger_reject_mutation()"
    )
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION {_SCHEMA}.delivery_fuel_price_reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'delivery_fuel_prices is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_delivery_fuel_prices_append_only ON {_SCHEMA}.delivery_fuel_prices"
    )
    op.execute(
        f"CREATE TRIGGER trg_delivery_fuel_prices_append_only "
        f"BEFORE UPDATE OR DELETE ON {_SCHEMA}.delivery_fuel_prices "
        f"FOR EACH ROW EXECUTE FUNCTION {_SCHEMA}.delivery_fuel_price_reject_mutation()"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_delivery_fuel_prices_no_truncate ON {_SCHEMA}.delivery_fuel_prices"
    )
    op.execute(
        f"CREATE TRIGGER trg_delivery_fuel_prices_no_truncate "
        f"BEFORE TRUNCATE ON {_SCHEMA}.delivery_fuel_prices "
        f"FOR EACH STATEMENT EXECUTE FUNCTION "
        f"{_SCHEMA}.delivery_fuel_price_reject_mutation()"
    )

    # -------------------------------------------------------------------- seeds
    _execute_seed(
        "INSERT INTO loyalty_program_settings (id, updated_at) "
        "VALUES (1, now()) ON CONFLICT (id) DO NOTHING",
        {},
    )
    tiers = (
        ("bronze", "Bronze", 0, 0),
        ("silver", "Silver", 1, 500),
        ("gold", "Gold", 2, 2000),
        ("platinum", "Platinum", 3, 5000),
    )
    for key, name, rank, minimum in tiers:
        _execute_seed(
            "INSERT INTO loyalty_tiers "
            "(id, key, name, rank, min_lifetime_points) "
            "VALUES (:id, :key, :name, :rank, :minimum) "
            "ON CONFLICT (key) DO NOTHING",
            {
                "id": str(uuid.uuid5(_NAMESPACE, f"loyalty-tier:{key}")),
                "key": key,
                "name": name,
                "rank": rank,
                "minimum": minimum,
            },
        )
    for key, description in NEW_PERMISSIONS.items():
        _execute_seed(
            "INSERT INTO permissions (id, key, description, is_active) "
            "VALUES (:id, :key, :description, true) "
            "ON CONFLICT (key) DO NOTHING",
            {
                "id": _permission_id(key),
                "key": key,
                "description": description,
            },
        )
    for role_key, permission_keys in NEW_GRANTS.items():
        for permission_key in permission_keys:
            _execute_seed(
                "INSERT INTO store_role_permissions "
                "(store_role_id, permission_id) "
                "SELECT sr.id, p.id FROM store_roles sr "
                "JOIN permissions p ON p.key = :permission_key "
                "WHERE sr.key = :role_key "
                "ON CONFLICT DO NOTHING",
                {"role_key": role_key, "permission_key": permission_key},
            )


def _assert_downgrade_safe() -> None:
    """Refuse to drop this migration when it would discard business data.

    Offline SQL scripts cannot inspect a live database, so those guards apply
    only to online downgrades. Shared permission rows are intentionally not
    deleted: their ownership cannot be inferred here and Phase C seeds the same
    keys.
    """
    if context.is_offline_mode():
        return

    connection = op.get_bind()
    persisted = connection.scalar(
        sa.text(
            "SELECT (SELECT count(*) FROM loyalty_ledger_entries) "
            "+ (SELECT count(*) FROM loyalty_accounts) "
            "+ (SELECT count(*) FROM loyalty_rewards) "
            "+ (SELECT count(*) FROM referrals) "
            "+ (SELECT count(*) FROM referral_codes) "
            "+ (SELECT count(*) FROM promotion_redemptions) "
            "+ (SELECT count(*) FROM promotions) "
            "+ (SELECT count(*) FROM delivery_fee_quotes) "
            "+ (SELECT count(*) FROM delivery_fuel_prices) "
            "+ (SELECT count(*) FROM delivery_zones) "
            "+ (SELECT count(*) FROM delivery_pricing_policies)"
        )
    )
    if persisted:
        raise RuntimeError(
            "Refusing to drop loyalty, promotion or delivery records: this "
            "downgrade would discard business data."
        )

    order_data = connection.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM orders WHERE "
            "promotion_discount <> 0 OR delivery_discount <> 0 "
            "OR loyalty_discount <> 0 OR discount_total <> 0 "
            "OR loyalty_points_redeemed <> 0 OR coupon_code IS NOT NULL "
            "OR delivery_distance_m IS NOT NULL "
            "OR delivery_pricing_policy_id IS NOT NULL "
            "OR delivery_fee_breakdown IS NOT NULL "
            "OR promotion_snapshot IS NOT NULL) "
            "OR EXISTS (SELECT 1 FROM order_items WHERE discount_amount <> 0)"
        )
    )
    if order_data:
        raise RuntimeError(
            "Refusing to remove order/order-item snapshot columns that contain "
            "non-default business values."
        )


def downgrade() -> None:
    _assert_downgrade_safe()
    op.drop_constraint(
        "ck_order_items_discount_within_line", "order_items", type_="check"
    )
    op.drop_column("order_items", "discount_amount")
    for constraint in (
        "ck_orders_delivery_distance_nonnegative",
        "ck_orders_loyalty_points_nonnegative",
        "ck_orders_total_consistent",
        "ck_orders_discount_within_subtotal",
        "ck_orders_discounts_nonnegative",
        "ck_orders_discount_total_consistent",
    ):
        op.drop_constraint(constraint, "orders", type_="check")
    op.drop_column("orders", "promotion_snapshot")
    op.drop_column("orders", "delivery_fee_breakdown")
    op.drop_column("orders", "delivery_pricing_policy_id")
    op.drop_column("orders", "delivery_distance_m")
    op.drop_column("orders", "coupon_code")
    op.drop_column("orders", "loyalty_points_redeemed")
    op.drop_column("orders", "discount_total")
    op.drop_column("orders", "loyalty_discount")
    op.drop_column("orders", "delivery_discount")
    op.drop_column("orders", "promotion_discount")

    _SCHEMA = os.getenv("SOFRA_DB_SCHEMA") or "sofra_core"
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_delivery_fuel_prices_no_truncate "
        f"ON {_SCHEMA}.delivery_fuel_prices"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_delivery_fuel_prices_append_only "
        f"ON {_SCHEMA}.delivery_fuel_prices"
    )
    op.execute(f"DROP FUNCTION IF EXISTS {_SCHEMA}.delivery_fuel_price_reject_mutation()")
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_ledger_no_truncate "
        f"ON {_SCHEMA}.loyalty_ledger_entries"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_ledger_append_only "
        f"ON {_SCHEMA}.loyalty_ledger_entries"
    )
    op.execute("DROP FUNCTION IF EXISTS public.loyalty_ledger_reject_mutation()")

    op.drop_index("ix_delivery_fee_quotes_order", table_name="delivery_fee_quotes")
    op.drop_index(
        "ix_delivery_fee_quotes_status_created", table_name="delivery_fee_quotes"
    )
    op.drop_index(
        "ix_delivery_fee_quotes_branch_created", table_name="delivery_fee_quotes"
    )
    op.drop_table("delivery_fee_quotes")
    op.drop_index("ix_fuel_prices_type_effective", table_name="delivery_fuel_prices")
    op.drop_table("delivery_fuel_prices")
    op.drop_index("ix_delivery_zones_branch_active", table_name="delivery_zones")
    op.drop_index("ix_delivery_zones_boundary_gist", table_name="delivery_zones")
    op.drop_table("delivery_zones")
    op.drop_index(
        "ix_delivery_pricing_store_status", table_name="delivery_pricing_policies"
    )
    op.drop_index(
        "uq_delivery_pricing_active_global", table_name="delivery_pricing_policies"
    )
    op.drop_index(
        "uq_delivery_pricing_active_store", table_name="delivery_pricing_policies"
    )
    op.drop_index(
        "uq_delivery_pricing_active_branch", table_name="delivery_pricing_policies"
    )
    op.drop_table("delivery_pricing_policies")
    op.drop_index(
        "ix_promotion_redemptions_promotion", table_name="promotion_redemptions"
    )
    op.drop_index(
        "ix_promotion_redemptions_customer", table_name="promotion_redemptions"
    )
    op.drop_table("promotion_redemptions")
    op.drop_index("ix_promotion_categories_category", table_name="promotion_categories")
    op.drop_table("promotion_categories")
    op.drop_index("ix_promotion_items_item", table_name="promotion_items")
    op.drop_table("promotion_items")
    op.drop_table("promotion_branches")
    op.drop_index("ix_promotions_window", table_name="promotions")
    op.drop_index("ix_promotions_store_status", table_name="promotions")
    op.drop_table("promotions")
    op.drop_index("ix_referrals_referrer_status", table_name="referrals")
    op.drop_table("referrals")
    op.drop_table("referral_codes")
    op.drop_index("ix_loyalty_ledger_expiry", table_name="loyalty_ledger_entries")
    op.drop_index("ix_loyalty_ledger_order", table_name="loyalty_ledger_entries")
    op.drop_index(
        "ix_loyalty_ledger_account_created", table_name="loyalty_ledger_entries"
    )
    op.drop_table("loyalty_ledger_entries")
    op.drop_index("ix_loyalty_accounts_tier", table_name="loyalty_accounts")
    op.drop_table("loyalty_accounts")
    op.drop_index("ix_loyalty_rewards_store_active", table_name="loyalty_rewards")
    op.drop_table("loyalty_rewards")
    op.drop_table("loyalty_program_settings")
    op.drop_table("loyalty_tiers")
