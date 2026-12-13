"""Final loyalty-review decisions and admin phone-reveal permission.

This additive revision completes the owner-approved final closure:

* Loyalty reviews can record exactly one explicit ``KEEP_POINTS`` or
  ``REVERSE_POINTS`` decision. The decision, actor, time, reason and evidence are
  immutable. A ``REVERSE_POINTS`` decision may append one linked loyalty-ledger
  reversal; no financial movement is initiated here.
* Decision authority is not implied by the global admin role. An empty
  owner-designation table must contain the actor before a decision is accepted.
* The exact permission key ``admin.users.phone.reveal`` is seeded into the
  permission catalogue with **no grants**. An explicit per-admin grant table is
  created; no role or store role receives the key automatically.

No shared database is contacted by this revision and no existing row is
backfilled, activated or assigned a new permission.

Revision ID: o20261127loyaltyreviewreveal
Revises: n20261127fundingreview
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects.postgresql import JSONB

revision = "o20261127loyaltyreviewreveal"
down_revision = "n20261127fundingreview"
branch_labels = None
depends_on = None

_NAMESPACE = uuid.UUID("6f1c2f5e-6b0b-4f5a-9d1e-2b5a7c9e8f10")
_PHONE_REVEAL_KEY = "admin.users.phone.reveal"
_PHONE_REVEAL_DESCRIPTION = (
    "Reveal a full admin-managed phone number with an operational reason"
)


def _permission_id(key: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"sofra-permission:{key}"))


def _execute_seed(sql: str, params: dict[str, str]) -> None:
    """Run a seed statement online or render literals for offline SQL."""
    statement = sa.text(sql)
    if context.is_offline_mode():
        for name, value in params.items():
            statement = statement.bindparams(
                sa.bindparam(name, value, literal_execute=True)
            )
        op.execute(statement)
    else:
        op.get_bind().execute(statement, params)


def _assert_downgrade_safe() -> None:
    if context.is_offline_mode():
        return
    bind = op.get_bind()
    safety_checks = (
        (
            "loyalty_review_decisions",
            sa.text("SELECT 1 FROM loyalty_review_decisions LIMIT 1"),
        ),
        (
            "loyalty_review_decision_authorizations",
            sa.text("SELECT 1 FROM loyalty_review_decision_authorizations LIMIT 1"),
        ),
        (
            "admin_permission_grants",
            sa.text("SELECT 1 FROM admin_permission_grants LIMIT 1"),
        ),
    )
    for table, statement in safety_checks:
        if bind.scalar(statement):
            raise RuntimeError(
                f"Refusing to drop {table}: append-only authorization or decision "
                "history must be preserved."
            )


def upgrade() -> None:
    op.create_table(
        "loyalty_review_decision_authorizations",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_loyalty_review_decision_authorizations_reason",
        ),
    )

    op.create_table(
        "loyalty_review_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "case_id",
            sa.Uuid(),
            sa.ForeignKey("loyalty_review_cases.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "customer_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "evidence",
            sa.JSON().with_variant(JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "actor_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "event_id",
            sa.Uuid(),
            sa.ForeignKey("loyalty_review_events.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "reversal_entry_id",
            sa.Uuid(),
            sa.ForeignKey("loyalty_ledger_entries.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('KEEP_POINTS', 'REVERSE_POINTS')",
            name="ck_loyalty_review_decisions_decision",
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0", name="ck_loyalty_review_decisions_reason"
        ),
        sa.UniqueConstraint("case_id", name="uq_loyalty_review_decisions_case"),
    )

    op.create_table(
        "admin_permission_grants",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "permission_id",
            sa.Uuid(),
            sa.ForeignKey("permissions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "granted_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("grant_reason", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(btrim(grant_reason)) > 0",
            name="ck_admin_permission_grants_reason",
        ),
        sa.UniqueConstraint(
            "user_id", "permission_id", name="uq_admin_permission_grants"
        ),
    )
    op.create_index(
        "ix_admin_permission_grants_permission",
        "admin_permission_grants",
        ["permission_id"],
    )

    # Seed the approved key only. No role, membership or user row is granted.
    _execute_seed(
        "INSERT INTO permissions (id, key, description, is_active) "
        "VALUES (:id, :key, :description, true) "
        "ON CONFLICT (key) DO NOTHING",
        {
            "id": _permission_id(_PHONE_REVEAL_KEY),
            "key": _PHONE_REVEAL_KEY,
            "description": _PHONE_REVEAL_DESCRIPTION,
        },
    )

    op.execute(
        "ALTER TABLE loyalty_review_cases "
        "DROP CONSTRAINT ck_loyalty_review_cases_pending_only"
    )
    op.execute(
        "ALTER TABLE loyalty_review_cases ADD CONSTRAINT "
        "ck_loyalty_review_cases_status "
        "CHECK (status IN ('pending', 'keep_points', 'reversed_points'))"
    )
    op.execute(
        "ALTER TABLE loyalty_review_events "
        "DROP CONSTRAINT ck_loyalty_review_events_type"
    )
    op.execute(
        "ALTER TABLE loyalty_review_events ADD CONSTRAINT "
        "ck_loyalty_review_events_type "
        "CHECK (event_type IN ('opened', 'keep_points', 'reverse_points'))"
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.loyalty_review_case_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'UPDATE'
               AND OLD.status = 'pending'
               AND NEW.status IN ('keep_points', 'reversed_points')
               AND NEW.id = OLD.id
               AND NEW.order_id = OLD.order_id
               AND NEW.customer_id = OLD.customer_id
               AND NEW.original_reason = OLD.original_reason
               AND NEW.evidence = OLD.evidence
               AND NEW.opened_by_user_id IS NOT DISTINCT FROM OLD.opened_by_user_id
               AND NEW.created_at = OLD.created_at
            THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'loyalty_review_cases is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )


def downgrade() -> None:
    _assert_downgrade_safe()
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.loyalty_review_case_reject_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'loyalty_review_cases is append-only'
                USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        "ALTER TABLE loyalty_review_events "
        "DROP CONSTRAINT ck_loyalty_review_events_type"
    )
    op.execute(
        "ALTER TABLE loyalty_review_events ADD CONSTRAINT "
        "ck_loyalty_review_events_type CHECK (event_type = 'opened')"
    )
    op.execute(
        "ALTER TABLE loyalty_review_cases "
        "DROP CONSTRAINT ck_loyalty_review_cases_status"
    )
    op.execute(
        "ALTER TABLE loyalty_review_cases ADD CONSTRAINT "
        "ck_loyalty_review_cases_pending_only "
        "CHECK (status = 'pending')"
    )
    op.drop_index(
        "ix_admin_permission_grants_permission", table_name="admin_permission_grants"
    )
    op.drop_table("admin_permission_grants")
    op.drop_table("loyalty_review_decisions")
    op.drop_table("loyalty_review_decision_authorizations")
    # The catalogue key is deliberately retained: ownership cannot be inferred
    # safely at downgrade time, and deleting it could orphan external grants.
