"""Persistent financial model for KORSERA.

Every money-bearing row carries a source reference and can be reconstructed from
the append-only ledger. No row here stores a "current balance" as a source of
truth: balances are derived from ``finance_journal_lines``.

Policy values (commission rate, refund commission treatment, discount bearer,
COD variance treatment) are explicit columns supplied by an authorized caller.
There are deliberately no business-policy defaults.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

MONEY = Numeric(18, 3)


class FinanceChartAccount(Base):
    __tablename__ = "finance_chart_accounts"
    __table_args__ = (
        CheckConstraint(
            "account_type IN ('asset','liability','equity','revenue','expense')",
            name="ck_finance_chart_type",
        ),
        CheckConstraint("length(code) BETWEEN 2 AND 64", name="ck_finance_chart_code"),
        CheckConstraint("length(currency) = 3", name="ck_finance_chart_currency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceJournalEntry(Base):
    """One balanced double-entry transaction (header)."""

    __tablename__ = "finance_journal_entries"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_finance_journal_idempotency"),
        UniqueConstraint("sequence", name="uq_finance_journal_sequence"),
        Index("ix_finance_journal_occurred", "occurred_at"),
        Index("ix_finance_journal_source", "source_type", "source_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    reference: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    reversal_of: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        # Migration e20261121fin creates this FK with ON DELETE RESTRICT;
        # keeping the models in sync avoids autogenerate churn.
        ForeignKey("finance_journal_entries.id", ondelete="RESTRICT"),
        nullable=True,
    )
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class FinanceJournalLine(Base):
    __tablename__ = "finance_journal_lines"
    __table_args__ = (
        CheckConstraint("side IN ('debit','credit')", name="ck_finance_line_side"),
        CheckConstraint("amount > 0", name="ck_finance_line_positive"),
        UniqueConstraint(
            "transaction_id", "line_number", name="uq_finance_line_number"
        ),
        Index("ix_finance_line_account", "account_code", "transaction_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_journal_entries.id", ondelete="RESTRICT"),
        nullable=False,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    account_code: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    memo: Mapped[str | None] = mapped_column(String(200), nullable=True)


class FinanceLedgerAudit(Base):
    """Append-only mirror of the kernel's audit events."""

    __tablename__ = "finance_ledger_audit"
    __table_args__ = (
        UniqueConstraint("sequence", name="uq_finance_audit_sequence"),
        CheckConstraint(
            "action IN ('POSTED','REVERSED')", name="ck_finance_audit_action"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    detail_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class FinancePeriod(Base):
    __tablename__ = "finance_periods"
    __table_args__ = (
        CheckConstraint("starts_at < ends_at", name="ck_finance_period_range"),
        CheckConstraint("status IN ('open','closed')", name="ck_finance_period_status"),
        UniqueConstraint("name", name="uq_finance_period_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="open")
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    closing_journal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )


class FinancePaymentIntent(Base):
    __tablename__ = "finance_payment_intents"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_finance_payment_idempotency"),
        CheckConstraint("amount > 0", name="ck_finance_payment_amount"),
        Index("ix_finance_payment_order", "order_id"),
        Index("ix_finance_payment_customer", "customer_id", "created_at"),
        Index("ix_finance_payment_expiry", "expires_at", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("stores.id", ondelete="RESTRICT"), nullable=True
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    method: Mapped[str] = mapped_column(
        String(16), nullable=False, default="online"
    )  # online | cod
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )  # pending|authorized|captured|failed|expired|refunded|partially_refunded
    provider_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    provider_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Payment intent lifetime is policy (15 minutes), not a provider outcome. An
    # expired intent may still be captured by a late verified provider event.
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc) + timedelta(minutes=15),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinancePaymentAttempt(Base):
    __tablename__ = "finance_payment_attempts"
    __table_args__ = (Index("ix_finance_attempt_intent", "intent_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    intent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_payment_intents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    detail_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinancePaymentStatusEvent(Base):
    """Immutable status history: append-only by service convention."""

    __tablename__ = "finance_payment_status_events"
    __table_args__ = (Index("ix_finance_payment_event", "intent_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    intent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_payment_intents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceWebhookEvent(Base):
    __tablename__ = "finance_webhook_events"
    __table_args__ = (
        UniqueConstraint("provider_code", "event_id", name="uq_finance_webhook_event"),
        # Declared here too so Base.metadata matches the Alembic DDL exactly.
        Index(
            "ix_finance_webhook_intent",
            "provider_code",
            "payment_intent_id",
            "sequence",
        ),
        # Durable failure queue: an operator can list failed events and retry
        # only the ones still eligible without scanning the whole table.
        Index("ix_finance_webhook_retry", "status", "next_attempt_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    provider_code: Mapped[str] = mapped_column(String(40), nullable=False)
    event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    payment_intent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_payment_intents.id", ondelete="RESTRICT"),
    )
    sequence: Mapped[int | None] = mapped_column(BigInteger)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    signature_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="received"
    )  # received|processed|ignored|failed
    error: Mapped[str | None] = mapped_column(String(256), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The signed raw body is retained so a failed delivery can be retried with
    # the same signature verification and provider-time checks as the original.
    raw_body: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    signature_header: Mapped[str | None] = mapped_column(String(512), nullable=True)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class FinanceRefund(Base):
    __tablename__ = "finance_refunds"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_finance_refund_idempotency"),
        CheckConstraint("amount > 0", name="ck_finance_refund_amount"),
        CheckConstraint(
            "commission_policy IN ('reverse','keep')",
            name="ck_finance_refund_commission_policy",
        ),
        Index("ix_finance_refund_payment", "payment_intent_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    payment_intent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_payment_intents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="requested"
    )  # requested|approved|processing|succeeded|failed
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    commission_policy: Mapped[str] = mapped_column(String(12), nullable=False)
    requested_by: Mapped[str] = mapped_column(String(120), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    provider_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    failure_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceChargeback(Base):
    __tablename__ = "finance_chargebacks"
    __table_args__ = (
        UniqueConstraint("provider_case_id", name="uq_finance_chargeback_case"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    payment_intent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_payment_intents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    provider_case_id: Mapped[str] = mapped_column(String(160), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class FinanceCommissionRule(Base):
    """Explicit, versioned commission policy. Never seeded with a default rate."""

    __tablename__ = "finance_commission_rules"
    __table_args__ = (
        CheckConstraint("rate >= 0 AND rate <= 1", name="ck_finance_commission_rate"),
        CheckConstraint(
            "basis IN ('order_total','item_subtotal')",
            name="ck_finance_commission_basis",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("stores.id", ondelete="RESTRICT"), nullable=True
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("branches.id", ondelete="RESTRICT"),
        nullable=True,
    )
    basis: Mapped[str] = mapped_column(String(20), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    effective_to: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    note: Mapped[str] = mapped_column(String(512), nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceCommission(Base):
    __tablename__ = "finance_commissions"
    __table_args__ = (
        # One active accrual per order prevents double commission counting.
        UniqueConstraint("order_id", name="uq_finance_commission_order"),
        Index("ix_finance_commission_store", "store_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    rule_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_commission_rules.id", ondelete="RESTRICT"),
        nullable=False,
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("branches.id", ondelete="RESTRICT"),
        nullable=True,
    )
    gross_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    commission_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    restaurant_net: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="accrued"
    )  # accrued|reversed
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reversal_journal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceSettlement(Base):
    __tablename__ = "finance_settlements"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_finance_settlement_idempotency"),
        CheckConstraint("starts_at < ends_at", name="ck_finance_settlement_range"),
        Index("ix_finance_settlement_store", "store_id", "starts_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    store_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("stores.id", ondelete="RESTRICT"), nullable=False
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft"
    )  # draft|approved|paid|failed|reversed
    total_sales: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    total_commission: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    total_refunds: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    total_discounts_restaurant: Mapped[Decimal] = mapped_column(
        MONEY, nullable=False, default=0
    )
    net_due: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    failure_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    payout_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceSettlementLine(Base):
    __tablename__ = "finance_settlement_lines"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('sale','refund','commission','discount_restaurant','adjustment')",
            name="ck_finance_settlement_kind",
        ),
        Index("ix_finance_settlement_lines_parent", "settlement_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    settlement_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("finance_settlements.id", ondelete="RESTRICT"),
        nullable=False,
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    source_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    memo: Mapped[str | None] = mapped_column(String(200), nullable=True)


class FinanceCodCollection(Base):
    __tablename__ = "finance_cod_collections"
    __table_args__ = (
        # One collection per order: repeated webhooks/retries cannot create two.
        UniqueConstraint("order_id", name="uq_finance_cod_order"),
        CheckConstraint("expected_amount >= 0", name="ck_finance_cod_expected"),
        CheckConstraint("collected_amount >= 0", name="ck_finance_cod_collected"),
        Index("ix_finance_cod_courier", "courier_id", "collected_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    expected_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    collected_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="collected")
    collected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceCashHandover(Base):
    __tablename__ = "finance_cash_handovers"
    __table_args__ = (
        CheckConstraint("handed_amount >= 0", name="ck_finance_handover_amount"),
        UniqueConstraint("idempotency_key", name="uq_finance_handover_idempotency"),
        Index("ix_finance_handover_courier", "courier_id", "handed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    collection_ids_json: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list
    )
    expected_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    handed_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    handed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )


class FinanceCodReconciliation(Base):
    __tablename__ = "finance_cod_reconciliations"
    __table_args__ = (
        CheckConstraint(
            "variance_policy IN ('post_on_approval','investigate_only')",
            name="ck_finance_cod_variance_policy",
        ),
        CheckConstraint("starts_at < ends_at", name="ck_finance_cod_range"),
        CheckConstraint(
            "status IN ('pending','approved','rejected','cancelled')",
            name="ck_finance_cod_reconciliation_status",
        ),
        CheckConstraint("shortage >= 0", name="ck_finance_cod_shortage"),
        CheckConstraint("overage >= 0", name="ck_finance_cod_overage"),
        UniqueConstraint(
            "idempotency_key", name="uq_finance_cod_reconciliation_idempotency"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expected_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    collected_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    handed_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    shortage: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    overage: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    variance_policy: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    notes: Mapped[str | None] = mapped_column(String(512), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    collection_ids_json: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list
    )
    handover_ids_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    source_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceCourierEarning(Base):
    __tablename__ = "finance_courier_earnings"
    __table_args__ = (
        # One earning record per delivery/task prevents duplicate payouts.
        UniqueConstraint("delivery_ref", name="uq_finance_earning_delivery"),
        Index("ix_finance_earning_courier", "courier_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=True
    )
    delivery_ref: Mapped[str] = mapped_column(String(120), nullable=False)
    fee_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    courier_share: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    platform_share: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    incentive: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    deduction: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="accrued")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceDiscountAllocation(Base):
    """A discount's accounting leg. `borne_by` is mandatory, never defaulted."""

    __tablename__ = "finance_discount_allocations"
    __table_args__ = (
        CheckConstraint(
            "borne_by IN ('customer','restaurant','platform')",
            name="ck_finance_discount_bearer",
        ),
        CheckConstraint("amount > 0", name="ck_finance_discount_amount"),
        UniqueConstraint(
            "order_id", "source_type", "source_id", name="uq_finance_discount_source"
        ),
        Index("ix_finance_discount_order", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_id: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    borne_by: Mapped[str] = mapped_column(String(16), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceIncomeExpense(Base):
    """Manual revenue/expense entries with approval and attachment reference."""

    __tablename__ = "finance_income_expense"
    __table_args__ = (
        CheckConstraint("kind IN ('revenue','expense')", name="ck_finance_ie_kind"),
        CheckConstraint("amount > 0", name="ck_finance_ie_amount"),
        CheckConstraint(
            "status IN ('draft','approved','posted','reversed')",
            name="ck_finance_ie_status",
        ),
        CheckConstraint(
            "funding IN ('cash','payable','receivable')",
            name="ck_finance_ie_funding",
        ),
        UniqueConstraint("idempotency_key", name="uq_finance_ie_idempotency"),
        Index("ix_finance_ie_date", "kind", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(String(512), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="JOD")
    funding: Mapped[str] = mapped_column(String(12), nullable=False)
    account_code: Mapped[str] = mapped_column(String(64), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    attachment_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    reversal_journal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceAuditLog(Base):
    """Financial action audit. Append-only in the Postgres migration."""

    __tablename__ = "finance_audit_log"
    __table_args__ = (Index("ix_finance_audit_entity", "entity_type", "entity_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(80), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    detail_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceSchedulerControl(Base):
    """Deployment-wide control row for one finance background scheduler.

    ``state_version`` is bumped on every accepted change, so a worker can prove
    which control state it actually observed, and two concurrent operators can
    be serialised with an expected-version check instead of last-write-wins.
    The row is not a money record; it only decides whether *scheduled* sweeps
    may start. It never overrides provider verification.
    """

    __tablename__ = "finance_scheduler_control"
    __table_args__ = (
        CheckConstraint(
            "state IN ('running','paused')", name="ck_finance_scheduler_state"
        ),
        CheckConstraint("state_version > 0", name="ck_finance_scheduler_version"),
    )

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="running", server_default="running"
    )
    state_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    updated_by: Mapped[str] = mapped_column(
        String(120), nullable=False, default="system", server_default="system"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FinanceSchedulerWorker(Base):
    """Heartbeat of one process that runs the finance reconciliation scheduler.

    A heartbeat proves which control version a worker last observed, so an
    operator can see convergence across API workers and distinguish a stale
    (crashed or partitioned) worker from one that is honouring a pause.
    """

    __tablename__ = "finance_scheduler_workers"
    __table_args__ = (
        Index("ix_finance_scheduler_worker_heartbeat", "heartbeat_at"),
        CheckConstraint(
            "state IN ('running','paused','stopped')",
            name="ck_finance_scheduler_worker_state",
        ),
    )

    worker_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    hostname: Mapped[str] = mapped_column(String(120), nullable=False)
    pid: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    heartbeat_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    state: Mapped[str] = mapped_column(
        String(16), nullable=False, default="running", server_default="running"
    )
    observed_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    last_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_run_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_run_duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
