"""Add the persistent financial core: ledger, payments, refunds, settlements,
COD, courier earnings, discount allocation, income/expense and audit tables.

Revision ID: e20261121fin
Revises: d20261120pyld

No data is seeded and no existing table is modified. The chart of accounts is
seeded only by an explicit, admin-authorized operation after accountant review.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "e20261121fin"
down_revision = "d20261120pyld"
branch_labels = None
depends_on = None

MONEY = sa.Numeric(18, 3)
UUID = sa.Uuid()
TS = sa.DateTime(timezone=True)

FINANCE_PERMISSIONS = (
    ("finance.ledger.read", "View ledger, journal entries and statements"),
    ("finance.journal.post", "Post a balanced journal entry"),
    ("finance.journal.reverse", "Reverse a posted journal entry"),
    ("finance.payment.manage", "Create, retry and reconcile payments"),
    ("finance.refund.approve", "Approve refund requests"),
    ("finance.settlement.approve", "Approve and execute settlement payouts"),
    ("finance.cod.reconcile", "Reconcile courier cash"),
    ("finance.report.read", "View financial reports and exports"),
    ("finance.admin", "Manage chart, periods and financial policy"),
)

# Migration-time snapshot of the least-privilege store-role grants. The
# application matrix in ``app.services.finance.permissions`` must stay equal to
# this literal; tests assert both the code matrix and the resulting DB rows.
FINANCE_ROLE_GRANTS = {
    "owner": (
        "finance.ledger.read",
        "finance.report.read",
        "finance.payment.manage",
        "finance.refund.approve",
        "finance.cod.reconcile",
    ),
    "manager": (
        "finance.ledger.read",
        "finance.report.read",
        "finance.payment.manage",
        "finance.cod.reconcile",
    ),
    "order_staff": (),
    "menu_staff": (),
}

APPEND_ONLY_TABLES = (
    "finance_journal_entries",
    "finance_journal_lines",
    "finance_ledger_audit",
    "finance_payment_status_events",
    "finance_audit_log",
)

# Drop order for the finance core. Shared catalogue tables (permissions,
# store_role_permissions, stores, users, orders) are never owned by this
# revision and are deliberately absent.
FINANCE_TABLES = (
    "finance_audit_log",
    "finance_income_expense",
    "finance_discount_allocations",
    "finance_courier_earnings",
    "finance_cod_reconciliations",
    "finance_cash_handovers",
    "finance_cod_collections",
    "finance_settlement_lines",
    "finance_settlements",
    "finance_commissions",
    "finance_commission_rules",
    "finance_chargebacks",
    "finance_refunds",
    "finance_webhook_events",
    "finance_payment_status_events",
    "finance_payment_attempts",
    "finance_payment_intents",
    "finance_periods",
    "finance_ledger_audit",
    "finance_journal_lines",
    "finance_journal_entries",
    "finance_chart_accounts",
)


def _assert_downgrade_safe() -> None:
    """Refuse a destructive downgrade while any finance row is persisted."""
    if context.is_offline_mode():
        raise RuntimeError(
            "Finance downgrade requires a live connection for the data guard."
        )
    bind = op.get_bind()
    for table in FINANCE_TABLES:
        # SQLAlchemy quotes the identifier; no SQL string interpolation.
        probe = sa.select(sa.literal(1)).select_from(sa.table(table)).limit(1)
        if bind.scalar(probe) is not None:
            raise RuntimeError(
                f"Refusing to remove persisted finance data: {table} is not empty."
            )


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", UUID, primary_key=True),
    ]


def _money(name: str) -> sa.Column:
    return sa.Column(name, MONEY, nullable=False)


def _ts(name: str, nullable: bool = False, server: bool = False) -> sa.Column:
    return sa.Column(
        name,
        TS,
        nullable=nullable,
        server_default=sa.text("now()") if server else None,
    )


def _text(name: str, length: int = 120, nullable: bool = False) -> sa.Column:
    return sa.Column(name, sa.String(length=length), nullable=nullable)


def _ref(name: str, target: str, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name,
        UUID,
        sa.ForeignKey(target, ondelete="RESTRICT"),
        nullable=nullable,
    )


def upgrade() -> None:
    op.create_table(
        "finance_chart_accounts",
        *_base(),
        _text("code", 64),
        _text("name", 200),
        _text("account_type", 16),
        _text("currency", 3),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        _ts("created_at", server=True),
        sa.UniqueConstraint("code", name="uq_finance_chart_code"),
        sa.CheckConstraint(
            "account_type IN ('asset','liability','equity','revenue','expense')",
            name="ck_finance_chart_type",
        ),
        sa.CheckConstraint("length(code) BETWEEN 2 AND 64", name="ck_finance_chart_code"),
        sa.CheckConstraint("length(currency) = 3", name="ck_finance_chart_currency"),
    )

    op.create_table(
        "finance_journal_entries",
        *_base(),
        sa.Column("sequence", sa.Integer(), nullable=False),
        _text("reference", 128),
        _text("currency", 3),
        _text("idempotency_key", 200),
        _text("fingerprint", 64),
        _ts("occurred_at"),
        _ts("recorded_at"),
        _text("actor", 120),
        _text("source_type", 40),
        _text("source_id", 80, nullable=True),
        _text("reason", 512, nullable=True),
        _ref("reversal_of", "finance_journal_entries.id", nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.UniqueConstraint("idempotency_key", name="uq_finance_journal_idempotency"),
        sa.UniqueConstraint("sequence", name="uq_finance_journal_sequence"),
    )
    op.create_index("ix_finance_journal_occurred", "finance_journal_entries", ["occurred_at"])
    op.create_index(
        "ix_finance_journal_source", "finance_journal_entries", ["source_type", "source_id"]
    )

    op.create_table(
        "finance_journal_lines",
        *_base(),
        _ref("transaction_id", "finance_journal_entries.id"),
        sa.Column("line_number", sa.Integer(), nullable=False),
        _text("account_code", 64),
        _text("side", 8),
        _money("amount"),
        _text("memo", 200, nullable=True),
        sa.CheckConstraint("side IN ('debit','credit')", name="ck_finance_line_side"),
        sa.CheckConstraint("amount > 0", name="ck_finance_line_positive"),
        sa.UniqueConstraint(
            "transaction_id", "line_number", name="uq_finance_line_number"
        ),
    )
    op.create_index(
        "ix_finance_line_account", "finance_journal_lines", ["account_code", "transaction_id"]
    )

    op.create_table(
        "finance_ledger_audit",
        *_base(),
        sa.Column("sequence", sa.Integer(), nullable=False),
        _text("action", 16),
        sa.Column("transaction_id", UUID, nullable=False),
        _text("actor", 120),
        _ts("occurred_at"),
        sa.Column("detail_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.UniqueConstraint("sequence", name="uq_finance_audit_sequence"),
        sa.CheckConstraint(
            "action IN ('POSTED','REVERSED')", name="ck_finance_audit_action"
        ),
    )

    op.create_table(
        "finance_periods",
        *_base(),
        _text("name", 64),
        _ts("starts_at"),
        _ts("ends_at"),
        _text("status", 8),
        _ts("closed_at", nullable=True),
        _text("closed_by", 120, nullable=True),
        sa.Column("closing_journal_id", UUID, nullable=True),
        sa.UniqueConstraint("name", name="uq_finance_period_name"),
        sa.CheckConstraint("starts_at < ends_at", name="ck_finance_period_range"),
        sa.CheckConstraint(
            "status IN ('open','closed')", name="ck_finance_period_status"
        ),
    )

    op.create_table(
        "finance_payment_intents",
        *_base(),
        _ref("order_id", "orders.id"),
        _ref("customer_id", "users.id"),
        _ref("store_id", "stores.id", nullable=True),
        _money("amount"),
        _text("currency", 3),
        _text("method", 16),
        _text("status", 20),
        _text("provider_code", 40, nullable=True),
        _text("provider_reference", 160, nullable=True),
        _text("idempotency_key", 200),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        _ts("created_at", server=True),
        _ts("updated_at", server=True),
        sa.UniqueConstraint("idempotency_key", name="uq_finance_payment_idempotency"),
        sa.CheckConstraint("amount > 0", name="ck_finance_payment_amount"),
    )
    op.create_index("ix_finance_payment_order", "finance_payment_intents", ["order_id"])
    op.create_index(
        "ix_finance_payment_customer", "finance_payment_intents", ["customer_id", "created_at"]
    )

    op.create_table(
        "finance_payment_attempts",
        *_base(),
        _ref("intent_id", "finance_payment_intents.id"),
        _text("status", 20),
        _text("provider_reference", 160, nullable=True),
        _text("failure_code", 80, nullable=True),
        sa.Column("detail_json", sa.JSON(), nullable=False, server_default="{}"),
        _ts("created_at", server=True),
    )
    op.create_index(
        "ix_finance_attempt_intent", "finance_payment_attempts", ["intent_id", "created_at"]
    )

    op.create_table(
        "finance_payment_status_events",
        *_base(),
        _ref("intent_id", "finance_payment_intents.id"),
        _text("from_status", 20, nullable=True),
        _text("to_status", 20),
        _text("actor", 120),
        _text("reason", 256, nullable=True),
        _ts("created_at", server=True),
    )
    op.create_index(
        "ix_finance_payment_event", "finance_payment_status_events", ["intent_id", "created_at"]
    )

    op.create_table(
        "finance_webhook_events",
        *_base(),
        _text("provider_code", 40),
        _text("event_id", 200),
        _ref("payment_intent_id", "finance_payment_intents.id", nullable=True),
        sa.Column("sequence", sa.BigInteger(), nullable=True),
        _text("payload_hash", 64),
        sa.Column("signature_verified", sa.Boolean(), nullable=False),
        _text("status", 20),
        _text("error", 256, nullable=True),
        _ts("received_at", server=True),
        _ts("processed_at", nullable=True),
        sa.UniqueConstraint(
            "provider_code", "event_id", name="uq_finance_webhook_event"
        ),
    )
    op.create_index(
        "ix_finance_webhook_intent",
        "finance_webhook_events",
        ["provider_code", "payment_intent_id", "sequence"],
    )

    op.create_table(
        "finance_refunds",
        *_base(),
        _ref("payment_intent_id", "finance_payment_intents.id"),
        _ref("order_id", "orders.id"),
        _money("amount"),
        _text("currency", 3),
        _text("status", 20),
        _text("reason", 512),
        _text("commission_policy", 12),
        _text("requested_by", 120),
        _text("approved_by", 120, nullable=True),
        _ts("approved_at", nullable=True),
        _text("provider_reference", 160, nullable=True),
        _text("failure_code", 80, nullable=True),
        _text("idempotency_key", 200),
        sa.Column("journal_entry_id", UUID, nullable=True),
        _ts("created_at", server=True),
        _ts("updated_at", server=True),
        sa.UniqueConstraint("idempotency_key", name="uq_finance_refund_idempotency"),
        sa.CheckConstraint("amount > 0", name="ck_finance_refund_amount"),
        sa.CheckConstraint(
            "commission_policy IN ('reverse','keep')",
            name="ck_finance_refund_commission_policy",
        ),
    )
    op.create_index("ix_finance_refund_payment", "finance_refunds", ["payment_intent_id"])

    op.create_table(
        "finance_chargebacks",
        *_base(),
        _ref("payment_intent_id", "finance_payment_intents.id"),
        _text("provider_case_id", 160),
        _money("amount"),
        _text("currency", 3),
        _text("status", 20),
        _text("reason", 512, nullable=True),
        sa.Column("journal_entry_id", UUID, nullable=True),
        _ts("opened_at", server=True),
        _ts("resolved_at", nullable=True),
        sa.UniqueConstraint("provider_case_id", name="uq_finance_chargeback_case"),
    )

    op.create_table(
        "finance_commission_rules",
        *_base(),
        _ref("store_id", "stores.id", nullable=True),
        _ref("branch_id", "branches.id", nullable=True),
        _text("basis", 20),
        sa.Column("rate", sa.Numeric(9, 6), nullable=False),
        _text("currency", 3),
        _ts("effective_from"),
        _ts("effective_to", nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        _text("note", 512),
        _text("created_by", 120),
        _ts("created_at", server=True),
        sa.CheckConstraint("rate >= 0 AND rate <= 1", name="ck_finance_commission_rate"),
        sa.CheckConstraint(
            "basis IN ('order_total','item_subtotal')", name="ck_finance_commission_basis"
        ),
    )

    op.create_table(
        "finance_commissions",
        *_base(),
        _ref("order_id", "orders.id"),
        _ref("rule_id", "finance_commission_rules.id"),
        _ref("store_id", "stores.id"),
        _ref("branch_id", "branches.id", nullable=True),
        _money("gross_amount"),
        _money("commission_amount"),
        _money("restaurant_net"),
        _text("currency", 3),
        _text("status", 16),
        sa.Column("journal_entry_id", UUID, nullable=True),
        sa.Column("reversal_journal_id", UUID, nullable=True),
        _ts("created_at", server=True),
        sa.UniqueConstraint("order_id", name="uq_finance_commission_order"),
    )
    op.create_index(
        "ix_finance_commission_store", "finance_commissions", ["store_id", "created_at"]
    )

    op.create_table(
        "finance_settlements",
        *_base(),
        _ref("store_id", "stores.id"),
        _ts("starts_at"),
        _ts("ends_at"),
        _text("status", 16),
        _money("total_sales"),
        _money("total_commission"),
        _money("total_refunds"),
        _money("total_discounts_restaurant"),
        _money("net_due"),
        _text("currency", 3),
        _text("idempotency_key", 200),
        _text("approved_by", 120, nullable=True),
        _ts("approved_at", nullable=True),
        _ts("paid_at", nullable=True),
        _text("failure_reason", 512, nullable=True),
        _text("payout_reference", 160, nullable=True),
        sa.Column("journal_entry_id", UUID, nullable=True),
        _ts("created_at", server=True),
        sa.UniqueConstraint("idempotency_key", name="uq_finance_settlement_idempotency"),
        sa.CheckConstraint("starts_at < ends_at", name="ck_finance_settlement_range"),
    )
    op.create_index(
        "ix_finance_settlement_store", "finance_settlements", ["store_id", "starts_at"]
    )

    op.create_table(
        "finance_settlement_lines",
        *_base(),
        _ref("settlement_id", "finance_settlements.id"),
        sa.Column("order_id", UUID, nullable=True),
        sa.Column("source_id", sa.String(length=80), nullable=True),
        _text("kind", 24),
        _money("amount"),
        _text("memo", 200, nullable=True),
        sa.CheckConstraint(
            "kind IN ('sale','refund','commission','discount_restaurant','adjustment')",
            name="ck_finance_settlement_kind",
        ),
    )
    op.create_index(
        "ix_finance_settlement_lines_parent", "finance_settlement_lines", ["settlement_id"]
    )

    op.create_table(
        "finance_cod_collections",
        *_base(),
        _ref("order_id", "orders.id"),
        _ref("courier_id", "users.id"),
        _money("expected_amount"),
        _money("collected_amount"),
        _text("currency", 3),
        _text("status", 16),
        _ts("collected_at"),
        sa.Column("journal_entry_id", UUID, nullable=True),
        _ts("created_at", server=True),
        sa.UniqueConstraint("order_id", name="uq_finance_cod_order"),
        sa.CheckConstraint("expected_amount >= 0", name="ck_finance_cod_expected"),
        sa.CheckConstraint("collected_amount >= 0", name="ck_finance_cod_collected"),
    )
    op.create_index(
        "ix_finance_cod_courier", "finance_cod_collections", ["courier_id", "collected_at"]
    )

    op.create_table(
        "finance_cash_handovers",
        *_base(),
        _ref("courier_id", "users.id"),
        sa.Column("collection_ids_json", sa.JSON(), nullable=False, server_default="[]"),
        _money("expected_amount"),
        _money("handed_amount"),
        _text("currency", 3),
        _text("status", 16),
        _ts("handed_at"),
        _text("idempotency_key", 200),
        _text("reviewed_by", 120, nullable=True),
        sa.Column("journal_entry_id", UUID, nullable=True),
        sa.CheckConstraint("handed_amount >= 0", name="ck_finance_handover_amount"),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_finance_handover_idempotency"
        ),
    )
    op.create_index(
        "ix_finance_handover_courier", "finance_cash_handovers", ["courier_id", "handed_at"]
    )

    op.create_table(
        "finance_cod_reconciliations",
        *_base(),
        _ref("courier_id", "users.id"),
        _ts("starts_at"),
        _ts("ends_at"),
        _money("expected_amount"),
        _money("collected_amount"),
        _money("handed_amount"),
        _money("shortage"),
        _money("overage"),
        _text("currency", 3),
        _text("variance_policy", 24),
        _text("status", 16),
        _text("notes", 512, nullable=True),
        _text("idempotency_key", 200),
        sa.Column("collection_ids_json", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("handover_ids_json", sa.JSON(), nullable=False, server_default="[]"),
        _text("source_fingerprint", 64),
        _text("created_by", 120, nullable=True),
        _text("approved_by", 120, nullable=True),
        _text("reviewed_by", 120, nullable=True),
        _ts("reviewed_at", nullable=True),
        _text("rejection_reason", 512, nullable=True),
        sa.Column("journal_entry_id", UUID, nullable=True),
        _ts("created_at", server=True),
        sa.CheckConstraint("starts_at < ends_at", name="ck_finance_cod_range"),
        sa.CheckConstraint(
            "variance_policy IN ('post_on_approval','investigate_only')",
            name="ck_finance_cod_variance_policy",
        ),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','cancelled')",
            name="ck_finance_cod_reconciliation_status",
        ),
        sa.CheckConstraint("shortage >= 0", name="ck_finance_cod_shortage"),
        sa.CheckConstraint("overage >= 0", name="ck_finance_cod_overage"),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_finance_cod_reconciliation_idempotency"
        ),
    )

    op.create_table(
        "finance_courier_earnings",
        *_base(),
        _ref("courier_id", "users.id"),
        _ref("order_id", "orders.id", nullable=True),
        _text("delivery_ref", 120),
        _money("fee_total"),
        _money("courier_share"),
        _money("platform_share"),
        _money("incentive"),
        _money("deduction"),
        _text("currency", 3),
        _text("status", 16),
        sa.Column("journal_entry_id", UUID, nullable=True),
        _ts("created_at", server=True),
        sa.UniqueConstraint("delivery_ref", name="uq_finance_earning_delivery"),
    )
    op.create_index(
        "ix_finance_earning_courier", "finance_courier_earnings", ["courier_id", "created_at"]
    )

    op.create_table(
        "finance_discount_allocations",
        *_base(),
        _ref("order_id", "orders.id"),
        _text("source_type", 24),
        _text("source_id", 120),
        _money("amount"),
        _text("borne_by", 16),
        _text("currency", 3),
        sa.Column("journal_entry_id", UUID, nullable=True),
        _ts("created_at", server=True),
        sa.CheckConstraint(
            "borne_by IN ('customer','restaurant','platform')",
            name="ck_finance_discount_bearer",
        ),
        sa.CheckConstraint("amount > 0", name="ck_finance_discount_amount"),
        sa.UniqueConstraint(
            "order_id", "source_type", "source_id", name="uq_finance_discount_source"
        ),
    )
    op.create_index("ix_finance_discount_order", "finance_discount_allocations", ["order_id"])

    op.create_table(
        "finance_income_expense",
        *_base(),
        _text("kind", 10),
        _text("category", 64),
        _text("description", 512),
        _money("amount"),
        _text("currency", 3),
        _text("funding", 12),
        _text("account_code", 64),
        _ts("occurred_at"),
        _text("status", 10),
        _text("reference", 160, nullable=True),
        _text("attachment_ref", 512, nullable=True),
        _text("idempotency_key", 200),
        _text("created_by", 120),
        _text("approved_by", 120, nullable=True),
        _ts("approved_at", nullable=True),
        sa.Column("journal_entry_id", UUID, nullable=True),
        sa.Column("reversal_journal_id", UUID, nullable=True),
        _ts("created_at", server=True),
        sa.CheckConstraint("kind IN ('revenue','expense')", name="ck_finance_ie_kind"),
        sa.CheckConstraint("amount > 0", name="ck_finance_ie_amount"),
        sa.CheckConstraint(
            "status IN ('draft','approved','posted','reversed')", name="ck_finance_ie_status"
        ),
        sa.CheckConstraint(
            "funding IN ('cash','payable','receivable')", name="ck_finance_ie_funding"
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_finance_ie_idempotency"),
    )
    op.create_index("ix_finance_ie_date", "finance_income_expense", ["kind", "occurred_at"])

    op.create_table(
        "finance_audit_log",
        *_base(),
        _text("action", 64),
        _text("entity_type", 48),
        _text("entity_id", 80),
        _text("actor", 120),
        _text("reason", 512, nullable=True),
        sa.Column("detail_json", sa.JSON(), nullable=False, server_default="{}"),
        _ts("occurred_at", server=True),
    )
    op.create_index(
        "ix_finance_audit_entity", "finance_audit_log", ["entity_type", "entity_id"]
    )

    # Database-level append-only guard for the immutable financial records.
    op.execute(
        """
        CREATE FUNCTION finance_reject_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only (% not permitted)',
                TG_TABLE_NAME, TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_immutable
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION finance_reject_mutation();
            """
        )

    # Additional permissions are added without touching the approved 14-key
    # catalogue seed; global admins bypass store permissions by design.
    for key, description in FINANCE_PERMISSIONS:
        op.execute(
            sa.text(
                "INSERT INTO permissions (id, key, description, is_active) "
                "VALUES (gen_random_uuid(), :key, :description, true) "
                "ON CONFLICT (key) DO NOTHING"
            ).bindparams(key=key, description=description)
        )

    # Grant the scoped keys to existing store roles. Stores created later are
    # provisioned by provision_store_roles(), which applies the same matrix.
    for role_key, permission_keys in FINANCE_ROLE_GRANTS.items():
        for permission_key in permission_keys:
            op.execute(
                sa.text(
                    "INSERT INTO store_role_permissions (store_role_id, permission_id) "
                    "SELECT sr.id, p.id FROM store_roles sr "
                    "JOIN permissions p ON p.key = :permission_key "
                    "WHERE sr.key = :role_key "
                    "ON CONFLICT DO NOTHING"
                ).bindparams(role_key=role_key, permission_key=permission_key)
            )


def downgrade() -> None:
    # Fail closed before touching anything if finance data is still persisted.
    _assert_downgrade_safe()
    for table in APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable ON {table}")
    op.execute("DROP FUNCTION IF EXISTS finance_reject_mutation()")
    # Permission keys and their grants are shared catalogue state. Upgrade used
    # ON CONFLICT DO NOTHING, so this revision cannot know which rows predated
    # it; deleting them here would be asymmetric and destructive. They are kept.
    for name in FINANCE_TABLES:
        op.drop_table(name)
