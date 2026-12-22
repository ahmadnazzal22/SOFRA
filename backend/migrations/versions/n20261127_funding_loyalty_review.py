"""Delivery-campaign funding metadata and pending loyalty review cases.

This additive revision closes the OpenCode-owned metadata half of the approved
delivery-discount decision:

* ``promotions`` gains a nullable funding source and two nullable percentages.
  Legacy delivery rows stay untouched and NULL; the service and engine reject
  them instead of backfilling or assuming a funder.
* ``loyalty_review_cases`` and ``loyalty_review_events`` record a pending admin
  review opened by a customer cancellation. They preserve the original reason
  and references, have no decision vocabulary and never move points.

No fund is posted, no permission is seeded, no legacy row is backfilled and no
shared database is contacted by this revision.

Revision ID: n20261127fundingreview
Revises: m20261126schedulercontrol
"""

from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects.postgresql import JSONB

revision = "n20261127fundingreview"
down_revision = "m20261126schedulercontrol"
branch_labels = None
depends_on = None

_FUNDING_COLUMNS = (
    "funding_source",
    "sofra_funding_percent",
    "restaurant_funding_percent",
)

_FUNDING_CONSTRAINTS = (
    (
        "ck_promotions_funding_source",
        "funding_source IS NULL OR funding_source IN "
        "('SOFRA', 'Restaurant', 'Shared')",
    ),
    (
        "ck_promotions_funding_shape",
        "funding_source IS NULL OR promotion_type IN "
        "('free_delivery', 'delivery_percent', 'delivery_fixed')",
    ),
    (
        "ck_promotions_funding_percent_pair",
        "(funding_source IS NULL) = (sofra_funding_percent IS NULL) "
        "AND (sofra_funding_percent IS NULL) = "
        "(restaurant_funding_percent IS NULL)",
    ),
    (
        "ck_promotions_funding_totals",
        "sofra_funding_percent IS NULL OR "
        "(sofra_funding_percent >= 0 AND sofra_funding_percent <= 100 "
        "AND restaurant_funding_percent >= 0 "
        "AND restaurant_funding_percent <= 100 "
        "AND sofra_funding_percent + restaurant_funding_percent = 100)",
    ),
    (
        "ck_promotions_funding_sofra_shape",
        "funding_source IS DISTINCT FROM 'SOFRA' OR "
        "(sofra_funding_percent = 100 AND restaurant_funding_percent = 0)",
    ),
    (
        "ck_promotions_funding_restaurant_shape",
        "funding_source IS DISTINCT FROM 'Restaurant' OR "
        "(sofra_funding_percent = 0 AND restaurant_funding_percent = 100)",
    ),
    (
        "ck_promotions_funding_shared_positive",
        "funding_source IS DISTINCT FROM 'Shared' OR "
        "(sofra_funding_percent > 0 AND restaurant_funding_percent > 0)",
    ),
)


_SCHEMA = os.getenv("SOFRA_DB_SCHEMA") or None
# Functions/triggers need a concrete schema: SQL DDL cannot be unqualified here
# because the shared test database owns a legacy ``public`` schema.
_OBJECT_SCHEMA = _SCHEMA or "sofra_core"

def _assert_downgrade_safe() -> None:
    """Never destroy review history or funding used by a redeemed campaign."""
    if context.is_offline_mode():
        return
    bind = op.get_bind()
    review_rows = bind.scalar(
        sa.text("SELECT 1 FROM loyalty_review_cases LIMIT 1")
    )
    if review_rows:
        raise RuntimeError(
            "Refusing to drop loyalty review cases; preserve the append-only "
            "record before downgrading."
        )
    funded_redemptions = bind.scalar(
        sa.text(
            "SELECT 1 FROM promotion_redemptions r "
            "JOIN promotions p ON p.id = r.promotion_id "
            "WHERE p.funding_source IS NOT NULL LIMIT 1"
        )
    )
    if funded_redemptions:
        raise RuntimeError(
            "Refusing to drop funding metadata used by redeemed promotions."
        )


def _has_table(name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return insp.has_table(name, schema=_SCHEMA)



def _has_table(name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return insp.has_table(name, schema=_SCHEMA)


def upgrade() -> None:
    if _has_table("promotions"):
        bind = op.get_bind()
        insp = sa.inspect(bind)
        existing_cols = {c['name'] for c in insp.get_columns('promotions', schema=_SCHEMA)}
        if "funding_source" not in existing_cols:
            op.add_column("promotions", sa.Column("funding_source", sa.String(length=16), nullable=True))
        if "sofra_funding_percent" not in existing_cols:
            op.add_column("promotions", sa.Column("sofra_funding_percent", sa.Numeric(precision=5, scale=2), nullable=True))
        if "restaurant_funding_percent" not in existing_cols:
            op.add_column("promotions", sa.Column("restaurant_funding_percent", sa.Numeric(precision=5, scale=2), nullable=True))
        existing_checks = {c.get('name') for c in insp.get_check_constraints('promotions', schema=_SCHEMA)}
        for name, expression in _FUNDING_CONSTRAINTS:
            if name not in existing_checks:
                op.create_check_constraint(name, "promotions", expression)

    if not _has_table("loyalty_review_cases"):
        op.create_table(
            "loyalty_review_cases",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("order_id", sa.Uuid(), sa.ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
            sa.Column("original_reason", sa.Text(), nullable=False),
            sa.Column("evidence", JSONB(), nullable=False),
            sa.Column("opened_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.CheckConstraint("status = 'pending'", name="ck_loyalty_review_cases_pending_only"),
            sa.UniqueConstraint("order_id", name="uq_loyalty_review_cases_order"),
        )
        op.create_index("ix_loyalty_review_cases_customer_status", "loyalty_review_cases", ["customer_id", "status"])

    if not _has_table("loyalty_review_events"):
        op.create_table(
            "loyalty_review_events",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("case_id", sa.Uuid(), sa.ForeignKey("loyalty_review_cases.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("event_type", sa.String(length=24), nullable=False),
            sa.Column("idempotency_key", sa.String(length=160), nullable=False),
            sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("details", JSONB(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
            sa.CheckConstraint("event_type = 'opened'", name="ck_loyalty_review_events_type"),
            sa.UniqueConstraint("idempotency_key", name="uq_loyalty_review_events_idempotency"),
            sa.UniqueConstraint("case_id", "event_type", name="uq_loyalty_review_events_open"),
        )
        op.create_index("ix_loyalty_review_events_case_created", "loyalty_review_events", ["case_id", "created_at"])

    # Triggers - only if tables exist
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if insp.has_table('loyalty_review_cases', schema=_SCHEMA):
        op.execute(
            f"""
        CREATE OR REPLACE FUNCTION {_OBJECT_SCHEMA}.loyalty_review_case_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            -- Deletes and truncates are never permitted: review history is append-only.
            IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
                RAISE EXCEPTION 'loyalty_review_cases is append-only' USING ERRCODE = 'insufficient_privilege';
            END IF;
            -- The only authorized mutation is the single terminal decision transition
            -- from ``pending`` to ``keep_points`` or ``reversed_points``; a decided
            -- case can never be reopened or rewritten.
            IF TG_OP = 'UPDATE' THEN
                IF OLD.status IN ('keep_points', 'reversed_points')
                   OR NEW.status NOT IN ('keep_points', 'reversed_points') THEN
                    RAISE EXCEPTION 'loyalty_review_cases is append-only' USING ERRCODE = 'insufficient_privilege';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$"""
        )
        op.execute(
            f"DROP TRIGGER IF EXISTS trg_loyalty_review_cases_append_only ON {_OBJECT_SCHEMA}.loyalty_review_cases"
        )
        op.execute(
            f"CREATE TRIGGER trg_loyalty_review_cases_append_only BEFORE UPDATE OR DELETE ON {_OBJECT_SCHEMA}.loyalty_review_cases FOR EACH ROW EXECUTE FUNCTION {_OBJECT_SCHEMA}.loyalty_review_case_reject_mutation()"
        )
        op.execute(
            f"DROP TRIGGER IF EXISTS trg_loyalty_review_cases_no_truncate ON {_OBJECT_SCHEMA}.loyalty_review_cases"
        )
        op.execute(
            f"CREATE TRIGGER trg_loyalty_review_cases_no_truncate BEFORE TRUNCATE ON {_OBJECT_SCHEMA}.loyalty_review_cases FOR EACH STATEMENT EXECUTE FUNCTION {_OBJECT_SCHEMA}.loyalty_review_case_reject_mutation()"
        )
    if insp.has_table('loyalty_review_events', schema=_SCHEMA):
        op.execute(
            f"""
        CREATE OR REPLACE FUNCTION {_OBJECT_SCHEMA}.loyalty_review_event_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'loyalty_review_events is append-only' USING ERRCODE = 'insufficient_privilege';
        END;
        $$"""
        )
        op.execute(
            f"DROP TRIGGER IF EXISTS trg_loyalty_review_events_append_only ON {_OBJECT_SCHEMA}.loyalty_review_events"
        )
        op.execute(
            f"CREATE TRIGGER trg_loyalty_review_events_append_only BEFORE UPDATE OR DELETE ON {_OBJECT_SCHEMA}.loyalty_review_events FOR EACH ROW EXECUTE FUNCTION {_OBJECT_SCHEMA}.loyalty_review_event_reject_mutation()"
        )
        op.execute(
            f"DROP TRIGGER IF EXISTS trg_loyalty_review_events_no_truncate ON {_OBJECT_SCHEMA}.loyalty_review_events"
        )
        op.execute(
            f"CREATE TRIGGER trg_loyalty_review_events_no_truncate BEFORE TRUNCATE ON {_OBJECT_SCHEMA}.loyalty_review_events FOR EACH STATEMENT EXECUTE FUNCTION {_OBJECT_SCHEMA}.loyalty_review_event_reject_mutation()"
        )


def downgrade() -> None:
    _assert_downgrade_safe()
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_review_events_no_truncate "
        f"ON {_OBJECT_SCHEMA}.loyalty_review_events"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_review_events_append_only "
        f"ON {_OBJECT_SCHEMA}.loyalty_review_events"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_review_cases_no_truncate "
        f"ON {_OBJECT_SCHEMA}.loyalty_review_cases"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS trg_loyalty_review_cases_append_only "
        f"ON {_OBJECT_SCHEMA}.loyalty_review_cases"
    )
    op.execute(
        f"DROP FUNCTION IF EXISTS {_OBJECT_SCHEMA}.loyalty_review_event_reject_mutation()"
    )
    op.execute(
        f"DROP FUNCTION IF EXISTS {_OBJECT_SCHEMA}.loyalty_review_case_reject_mutation()"
    )
    op.drop_index(
        "ix_loyalty_review_events_case_created",
        table_name="loyalty_review_events",
    )
    op.drop_table("loyalty_review_events")
    op.drop_index(
        "ix_loyalty_review_cases_customer_status",
        table_name="loyalty_review_cases",
    )
    op.drop_table("loyalty_review_cases")
    for name, _expression in reversed(_FUNDING_CONSTRAINTS):
        op.drop_constraint(name, "promotions", type_="check")
    for column in reversed(_FUNDING_COLUMNS):
        op.drop_column("promotions", column)
