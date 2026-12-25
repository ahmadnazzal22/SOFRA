"""Real PostgreSQL lifecycle/concurrency evidence for the finance core.

This module reuses the throwaway PostgreSQL cluster from
``test_rbac_idor_postgres.py``. It exercises complete money lifecycles through
``FinanceService`` and verifies the resulting ledger with independent SQL, not
with the service's own report helpers. No shared database is contacted.
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from typing import Any

import pytest
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, IntegrityError
from test_rbac_idor_postgres import (  # noqa: E402
    NOW,
    _new_store,
    _new_user,
    ephemeral_pg,  # noqa: F401 - pytest fixture re-export used by parameter name
)

from app.models.finance import (
    FinanceAuditLog,
    FinanceCashHandover,
    FinanceCodReconciliation,
    FinanceCommission,
    FinanceCourierEarning,
    FinanceJournalEntry,
    FinanceLedgerAudit,
    FinancePaymentIntent,
    FinanceRefund,
    FinanceSettlement,
    FinanceWebhookEvent,
)
from app.models.identity import Role
from app.models.orders import Order
from app.services.finance.ledger.entries import credit, debit
from app.services.finance.policy import (
    AuthorizationError,
    Conflict,
    CourierSplit,
    InvalidState,
)
from app.services.finance.service import FinanceService


@dataclass
class LifecycleEnv:
    factory: Any
    store_id: uuid.UUID
    branch_id: uuid.UUID
    customer_id: uuid.UUID
    courier_id: uuid.UUID
    other_courier_id: uuid.UUID

    def order(
        self,
        *,
        total: str = "10.000",
        payment_status: str = "unpaid",
    ) -> uuid.UUID:
        with self.factory() as db:
            order_id = _order(
                db,
                store_id=self.store_id,
                branch_id=self.branch_id,
                customer_id=self.customer_id,
                total=total,
                payment_status=payment_status,
            )
            db.commit()
            return order_id


@pytest.fixture
def lifecycle(ephemeral_pg: Any) -> LifecycleEnv:  # noqa: F811 - pytest fixture re-export
    _engine, factory = ephemeral_pg
    with factory() as db:
        for key in ("customer", "courier", "admin"):
            db.execute(
                insert(Role)
                .values(key=key, name=key.title())
                .on_conflict_do_nothing(index_elements=["key"])
            )
        db.flush()
        customer, _ = _new_user(db, "customer")
        courier, _ = _new_user(db, "courier")
        other_courier, _ = _new_user(db, "courier")
        store_id, branch_id = _new_store(db, "Lifecycle Store")
        db.commit()
    return LifecycleEnv(
        factory=factory,
        store_id=store_id,
        branch_id=branch_id,
        customer_id=customer.id,
        courier_id=courier.id,
        other_courier_id=other_courier.id,
    )


def _order(
    db: Any,
    *,
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    customer_id: uuid.UUID,
    total: str,
    payment_status: str = "unpaid",
) -> uuid.UUID:
    amount = Decimal(total)
    order = Order(
        customer_id=customer_id,
        branch_id=branch_id,
        store_id=store_id,
        status="delivered",
        payment_status=payment_status,
        currency="JOD",
        subtotal=amount,
        delivery_fee=Decimal("0.000"),
        total=amount,
        promotion_discount=Decimal("0.000"),
        delivery_discount=Decimal("0.000"),
        loyalty_discount=Decimal("0.000"),
        discount_total=Decimal("0.000"),
        loyalty_points_redeemed=0,
        delivery_address="Amman",
        latitude=Decimal("31.9454000"),
        longitude=Decimal("35.9284000"),
        delivery_location=WKTElement("POINT(35.9284 31.9454)", 4326),
        delivery_fee_source="postgres-lifecycle-test",
        is_test_order=True,
        idempotency_key=f"pg-life-order-{uuid.uuid4()}",
        request_hash=f"pg-life-hash-{uuid.uuid4()}",
    )
    db.add(order)
    db.flush()
    return order.id


def _captured_intent(
    db: Any,
    env: LifecycleEnv,
    order_id: uuid.UUID,
    *,
    total: str,
    provider_code: str = "manual",
) -> uuid.UUID:
    service = FinanceService(db, actor="pg-lifecycle")
    intent = service.create_payment_intent(
        order_id=order_id,
        idempotency_key=f"pg-life-intent-{uuid.uuid4()}",
        amount=Decimal(total),
        method="online",
        provider_code=provider_code,
    )
    service.mark_payment_captured(intent.id, f"pg-capture-{uuid.uuid4()}")
    db.flush()
    return intent.id


def _sql_journal_state(
    db: Any, *, idempotency_key: str | None = None
) -> dict[str, Any]:
    row = db.execute(
        text(
            """
            SELECT
                COUNT(DISTINCT j.id) AS entries,
                COALESCE(SUM(l.amount) FILTER (WHERE l.side = 'debit'), 0) AS debit,
                COALESCE(SUM(l.amount) FILTER (WHERE l.side = 'credit'), 0) AS credit,
                COALESCE(SUM(
                    CASE WHEN l.side = 'debit' THEN l.amount ELSE -l.amount END
                ), 0) AS net
            FROM finance_journal_entries j
            JOIN finance_journal_lines l ON l.transaction_id = j.id
            WHERE CAST(:idempotency_key AS text) IS NULL
               OR j.idempotency_key LIKE CAST(:idempotency_key AS text)
            """
        ),
        {"idempotency_key": idempotency_key},
    ).one()
    return {
        "entries": int(row.entries),
        "debit": Decimal(row.debit),
        "credit": Decimal(row.credit),
        "net": Decimal(row.net),
    }


def _sql_source_net(db: Any, *, source_id: uuid.UUID | str) -> tuple[Decimal, int]:
    row = db.execute(
        text(
            """
            SELECT
                COALESCE(SUM(
                    CASE WHEN l.side = 'debit' THEN l.amount ELSE -l.amount END
                ), 0) AS net,
                COUNT(DISTINCT j.id) AS entries
            FROM finance_journal_entries j
            JOIN finance_journal_lines l ON l.transaction_id = j.id
            WHERE j.source_id = :source_id
            """
        ),
        {"source_id": str(source_id)},
    ).one()
    return Decimal(row.net), int(row.entries)


def _expect_sql_rejected(db: Any, statement: str, params: dict[str, Any]) -> None:
    try:
        db.execute(text(statement), params)
        db.commit()
    except DBAPIError:
        db.rollback()
        return
    pytest.fail(f"PostgreSQL accepted a forbidden mutation: {statement}")


def test_postgres_ledger_sql_matches_service_and_is_append_only(
    lifecycle: LifecycleEnv,
) -> None:
    key = f"pg-sql-{uuid.uuid4()}"
    with lifecycle.factory() as db:
        service = FinanceService(db, actor="pg-ledger-test")
        entry = service.post_journal(
            reference="postgres ledger sql proof",
            postings=[
                debit("cash.korsera", "12.500", "independent sql debit"),
                credit("revenue.other", "12.500", "independent sql credit"),
            ],
            idempotency_key=key,
            source_type="manual",
        )
        db.commit()
        entry_id = entry.id

    with lifecycle.factory() as db:
        state = _sql_journal_state(db, idempotency_key=key)
        assert state == {
            "entries": 1,
            "debit": Decimal("12.500"),
            "credit": Decimal("12.500"),
            "net": Decimal("0.000"),
        }
        audit = db.scalar(
            select(FinanceLedgerAudit).where(
                FinanceLedgerAudit.transaction_id == entry_id
            )
        )
        assert audit is not None
        assert audit.action == "POSTED"
        assert audit.actor == "pg-ledger-test"

        service = FinanceService(db, actor="pg-ledger-test")
        service.reverse_journal(
            entry_id,
            idempotency_key=f"pg-sql-reverse-{uuid.uuid4()}",
            reason="postgres append-only proof",
        )
        db.commit()

    with lifecycle.factory() as db:
        rows = db.execute(
            text(
                """
                SELECT
                    COUNT(DISTINCT j.id) AS entries,
                    COALESCE(SUM(
                        CASE WHEN l.side = 'debit' THEN l.amount ELSE -l.amount END
                    ), 0) AS net
                FROM finance_journal_entries j
                JOIN finance_journal_lines l ON l.transaction_id = j.id
                WHERE j.idempotency_key = :key
                   OR j.reversal_of = :entry_id
                """
            ),
            {"key": key, "entry_id": entry_id},
        ).one()
        assert int(rows.entries) == 2
        assert Decimal(rows.net) == Decimal("0.000")

        _expect_sql_rejected(
            db,
            "UPDATE finance_journal_lines SET amount = amount "
            "WHERE transaction_id = :entry_id",
            {"entry_id": entry_id},
        )
        _expect_sql_rejected(
            db,
            "DELETE FROM finance_journal_lines WHERE transaction_id = :entry_id",
            {"entry_id": entry_id},
        )
        _expect_sql_rejected(
            db,
            "DELETE FROM finance_ledger_audit WHERE transaction_id = :entry_id",
            {"entry_id": entry_id},
        )


def test_postgres_transaction_rollback_and_row_locking_are_real(
    lifecycle: LifecycleEnv,
) -> None:
    key = f"pg-rollback-{uuid.uuid4()}"
    with lifecycle.factory() as db:
        FinanceService(db, actor="pg-rollback").post_journal(
            reference="rollback proof",
            postings=[
                debit("cash.korsera", "1.000"),
                credit("revenue.other", "1.000"),
            ],
            idempotency_key=key,
            source_type="manual",
        )
        db.rollback()

    with lifecycle.factory() as db:
        assert _sql_journal_state(db, idempotency_key=key)["entries"] == 0

    with lifecycle.factory() as db:
        entry = FinanceService(db, actor="pg-lock").post_journal(
            reference="lock proof",
            postings=[
                debit("cash.korsera", "2.000"),
                credit("revenue.other", "2.000"),
            ],
            idempotency_key=f"pg-lock-{uuid.uuid4()}",
            source_type="manual",
        )
        db.commit()
        entry_id = entry.id

    locker = lifecycle.factory()
    waiter = lifecycle.factory()
    try:
        locked = locker.execute(
            text("SELECT id FROM finance_journal_entries WHERE id = :id FOR UPDATE"),
            {"id": entry_id},
        ).one()
        assert uuid.UUID(str(locked.id)) == entry_id
        with pytest.raises(DBAPIError):
            waiter.execute(
                text(
                    "SELECT id FROM finance_journal_entries "
                    "WHERE id = :id FOR UPDATE NOWAIT"
                ),
                {"id": entry_id},
            )
        waiter.rollback()
    finally:
        locker.rollback()
        locker.close()
        waiter.close()


def test_postgres_concurrent_same_key_posts_exactly_one_journal(
    lifecycle: LifecycleEnv,
) -> None:
    key = f"pg-race-{uuid.uuid4()}"
    barrier = Barrier(2)

    def post_once() -> str:
        with lifecycle.factory() as db:
            barrier.wait(timeout=15)
            try:
                FinanceService(db, actor="pg-race").post_journal(
                    reference="concurrent idempotency proof",
                    postings=[
                        debit("cash.korsera", "3.000"),
                        credit("revenue.other", "3.000"),
                    ],
                    idempotency_key=key,
                    source_type="manual",
                )
                db.commit()
                return "ok"
            except (Conflict, IntegrityError, InvalidState, DBAPIError):
                db.rollback()
                return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: post_once(), range(2)))

    assert "ok" in outcomes, outcomes
    with lifecycle.factory() as db:
        state = _sql_journal_state(db, idempotency_key=key)
    assert state["entries"] == 1
    assert state["net"] == Decimal("0.000")


def test_postgres_refund_with_commission_reversal_is_balanced(
    lifecycle: LifecycleEnv, refund_provider
) -> None:
    with lifecycle.factory() as db:
        order_id = _order(
            db,
            store_id=lifecycle.store_id,
            branch_id=lifecycle.branch_id,
            customer_id=lifecycle.customer_id,
            total="20.000",
            payment_status="paid",
        )
        intent_id = _captured_intent(
            db, lifecycle, order_id, total="20.000", provider_code="paytabs"
        )
        service = FinanceService(db, actor="pg-refund")
        rule = service.create_commission_rule(
            basis="order_total",
            rate=Decimal("0.100"),
            note="PG lifecycle test rate",
            store_id=lifecycle.store_id,
        )
        commission = service.accrue_commission(order_id, rule_id=rule.id)
        refund = service.request_refund(
            payment_intent_id=intent_id,
            amount=Decimal("6.000"),
            reason="postgres refund proof",
            idempotency_key=f"pg-refund-{uuid.uuid4()}",
            commission_policy="reverse",
            requested_by="pg-refund",
        )
        service.approve_refund(refund.id)
        service.submit_refund(refund.id)
        db.commit()
        assert len(refund_provider.calls) == 1
        commission_id = commission.id
        refund_id = refund.id

    with lifecycle.factory() as db:
        stored_refund = db.get(FinanceRefund, refund_id)
        stored_commission = db.get(FinanceCommission, commission_id)
        intent = db.get(FinancePaymentIntent, intent_id)
        assert stored_refund is not None and stored_refund.status == "succeeded"
        # A partial refund reverses the commission proportionally; the accrual
        # stays open for the remaining gross amount and links to the reversal.
        assert stored_commission is not None and stored_commission.status == "accrued"
        assert stored_commission.reversal_journal_id is not None
        assert intent is not None and intent.status == "partially_refunded"

        net, entries = _sql_source_net(db, source_id=refund_id)
        assert entries == 1
        assert net == Decimal("0.000")

        reversal = db.scalar(
            select(FinanceJournalEntry).where(
                FinanceJournalEntry.source_type == "reversal",
                FinanceJournalEntry.source_id
                == str(stored_commission.journal_entry_id),
            )
        )
        assert reversal is not None
        reversal_net, _ = _sql_source_net(
            db, source_id=str(stored_commission.journal_entry_id)
        )
        assert reversal_net == Decimal("0.000")

        # Re-submitting or reconciling a succeeded refund creates no ledger effect.
        before = db.scalar(select(func.count()).select_from(FinanceJournalEntry))
        replay_service = FinanceService(db, actor="pg-refund")
        assert replay_service.submit_refund(refund_id).status == "succeeded"
        assert replay_service.reconcile_refund(refund_id).status == "succeeded"
        db.commit()
        after = db.scalar(select(func.count()).select_from(FinanceJournalEntry))
        assert before == after


def test_postgres_commission_settlement_and_payout_is_balanced(
    lifecycle: LifecycleEnv,
) -> None:
    with lifecycle.factory() as db:
        order_id = _order(
            db,
            store_id=lifecycle.store_id,
            branch_id=lifecycle.branch_id,
            customer_id=lifecycle.customer_id,
            total="25.000",
            payment_status="paid",
        )
        service = FinanceService(db, actor="pg-settlement")
        rule = service.create_commission_rule(
            basis="order_total",
            rate=Decimal("0.100"),
            note="PG settlement test rate",
            store_id=lifecycle.store_id,
        )
        service.accrue_commission(order_id, rule_id=rule.id)
        service.allocate_discount(
            order_id=order_id,
            source_type="promotion",
            source_id=f"pg-discount-{uuid.uuid4()}",
            amount=Decimal("2.000"),
            borne_by="restaurant",
        )
        settlement = service.create_settlement(
            store_id=lifecycle.store_id,
            starts_at=NOW - timedelta(days=1),
            ends_at=NOW + timedelta(days=1),
            idempotency_key=f"pg-settlement-{uuid.uuid4()}",
        )
        service.approve_settlement(settlement.id)
        service.pay_settlement(settlement.id, "pg-payout-001")
        db.commit()
        settlement_id = settlement.id

    with lifecycle.factory() as db:
        stored = db.get(FinanceSettlement, settlement_id)
        assert stored is not None
        assert stored.status == "paid"
        assert stored.total_sales == Decimal("25.000")
        assert stored.total_commission == Decimal("2.500")
        assert stored.total_discounts_restaurant == Decimal("2.000")
        assert stored.net_due == Decimal("20.500")

        net, entries = _sql_source_net(db, source_id=settlement_id)
        assert entries == 1
        assert net == Decimal("0.000")
        lines = list(
            db.execute(
                text(
                    "SELECT kind, amount FROM finance_settlement_lines "
                    "WHERE settlement_id = :id ORDER BY kind"
                ),
                {"id": settlement_id},
            )
        )
        assert {row.kind for row in lines} == {
            "sale",
            "commission",
            "discount_restaurant",
        }

        before = db.scalar(select(func.count()).select_from(FinanceJournalEntry))
        FinanceService(db, actor="pg-settlement").pay_settlement(
            settlement_id, "pg-payout-001"
        )
        db.commit()
        after = db.scalar(select(func.count()).select_from(FinanceJournalEntry))
        assert before == after


def test_postgres_cod_variance_policies_post_only_when_authorized(
    lifecycle: LifecycleEnv,
) -> None:
    with lifecycle.factory() as db:
        service = FinanceService(db, actor="pg-cod-maker")
        order_post = _order(
            db,
            store_id=lifecycle.store_id,
            branch_id=lifecycle.branch_id,
            customer_id=lifecycle.customer_id,
            total="10.000",
        )
        collection_post = service.record_cod_collection(
            order_id=order_post,
            courier_id=lifecycle.courier_id,
            collected_amount=Decimal("9.500"),
            collected_at=NOW - timedelta(hours=1),
        )
        handover_post = service.record_handover(
            courier_id=lifecycle.courier_id,
            collection_ids=[collection_post.id],
            handed_amount=Decimal("9.000"),
            handed_at=NOW - timedelta(minutes=30),
            idempotency_key=f"pg-handover-{uuid.uuid4()}",
        )
        reconciliation_post = service.reconcile_cod(
            courier_id=lifecycle.courier_id,
            starts_at=NOW - timedelta(hours=2),
            ends_at=NOW,
            variance_policy="post_on_approval",
            idempotency_key=f"pg-cod-post-{uuid.uuid4()}",
        )
        with pytest.raises(AuthorizationError):
            service.approve_cod_reconciliation(
                reconciliation_post.id, actor="pg-cod-maker"
            )
        service.approve_cod_reconciliation(
            reconciliation_post.id, actor="pg-cod-checker"
        )
        db.commit()
        post_id = reconciliation_post.id
        handover_post_id = handover_post.id

        order_ignore = _order(
            db,
            store_id=lifecycle.store_id,
            branch_id=lifecycle.branch_id,
            customer_id=lifecycle.customer_id,
            total="10.000",
        )
        collection_ignore = service.record_cod_collection(
            order_id=order_ignore,
            courier_id=lifecycle.other_courier_id,
            collected_amount=Decimal("10.000"),
            collected_at=NOW - timedelta(hours=1),
        )
        service.record_handover(
            courier_id=lifecycle.other_courier_id,
            collection_ids=[collection_ignore.id],
            handed_amount=Decimal("10.000"),
            handed_at=NOW - timedelta(minutes=30),
            idempotency_key=f"pg-handover-{uuid.uuid4()}",
        )
        reconciliation_ignore = service.reconcile_cod(
            courier_id=lifecycle.other_courier_id,
            starts_at=NOW - timedelta(hours=2),
            ends_at=NOW,
            variance_policy="investigate_only",
            idempotency_key=f"pg-cod-ignore-{uuid.uuid4()}",
        )
        service.approve_cod_reconciliation(
            reconciliation_ignore.id, actor="pg-cod-checker"
        )
        db.commit()
        ignore_id = reconciliation_ignore.id

    with lifecycle.factory() as db:
        posted = db.get(FinanceCodReconciliation, post_id)
        ignored = db.get(FinanceCodReconciliation, ignore_id)
        assert posted is not None and posted.status == "approved"
        assert ignored is not None and ignored.status == "approved"

        posted_journal = db.scalar(
            select(FinanceJournalEntry).where(
                FinanceJournalEntry.source_id == str(post_id)
            )
        )
        assert posted_journal is not None
        postings = list(
            db.execute(
                text(
                    "SELECT account_code, side, amount FROM finance_journal_lines "
                    "WHERE transaction_id = :id ORDER BY line_number"
                ),
                {"id": posted_journal.id},
            )
        )
        assert any(row.account_code == "expense.cod_shortage" for row in postings)

        assert (
            db.scalar(
                select(func.count())
                .select_from(FinanceJournalEntry)
                .where(FinanceJournalEntry.source_id == str(ignore_id))
            )
            == 0
        )
        net, _ = _sql_source_net(db, source_id=post_id)
        assert net == Decimal("0.000")

        handover = db.get(FinanceCashHandover, handover_post_id)
        assert handover is not None


def test_postgres_cod_approval_revalidates_source_fingerprint(
    lifecycle: LifecycleEnv,
) -> None:
    with lifecycle.factory() as db:
        service = FinanceService(db, actor="pg-cod-maker")
        order_id = _order(
            db,
            store_id=lifecycle.store_id,
            branch_id=lifecycle.branch_id,
            customer_id=lifecycle.customer_id,
            total="10.000",
        )
        collection = service.record_cod_collection(
            order_id=order_id,
            courier_id=lifecycle.courier_id,
            collected_amount=Decimal("10.000"),
            collected_at=NOW - timedelta(hours=1),
        )
        handover = service.record_handover(
            courier_id=lifecycle.courier_id,
            collection_ids=[collection.id],
            handed_amount=Decimal("10.000"),
            handed_at=NOW - timedelta(minutes=30),
            idempotency_key=f"pg-fingerprint-{uuid.uuid4()}",
        )
        reconciliation = service.reconcile_cod(
            courier_id=lifecycle.courier_id,
            starts_at=NOW - timedelta(hours=2),
            ends_at=NOW,
            variance_policy="investigate_only",
            idempotency_key=f"pg-fingerprint-{uuid.uuid4()}",
        )
        db.commit()
        handover_id, reconciliation_id = handover.id, reconciliation.id

    with lifecycle.factory() as db:
        altered = db.get(FinanceCashHandover, handover_id)
        assert altered is not None
        altered.handed_amount = Decimal("9.000")
        db.commit()

    with lifecycle.factory() as db:
        with pytest.raises(InvalidState):
            FinanceService(db, actor="pg-cod-checker").approve_cod_reconciliation(
                reconciliation_id, actor="pg-cod-checker"
            )
        db.rollback()

    with lifecycle.factory() as db:
        restored = db.get(FinanceCashHandover, handover_id)
        assert restored is not None
        restored.handed_amount = Decimal("10.000")
        db.commit()

    with lifecycle.factory() as db:
        approved = FinanceService(
            db, actor="pg-cod-checker"
        ).approve_cod_reconciliation(reconciliation_id, actor="pg-cod-checker")
        db.commit()
        assert approved.status == "approved"


def test_postgres_courier_earnings_and_payout_is_balanced(
    lifecycle: LifecycleEnv,
) -> None:
    with lifecycle.factory() as db:
        service = FinanceService(db, actor="pg-courier")
        earning = service.record_courier_earning(
            courier_id=lifecycle.courier_id,
            delivery_ref=f"pg-delivery-{uuid.uuid4()}",
            fee_total=Decimal("5.000"),
            split=CourierSplit(
                courier_share=Decimal("4.000"),
                incentive=Decimal("0.500"),
                deduction=Decimal("0.250"),
            ),
        )
        paid = service.pay_courier_earnings(
            courier_id=lifecycle.courier_id, earning_ids=[earning.id]
        )
        db.commit()
        earning_id = earning.id

    with lifecycle.factory() as db:
        stored = db.get(FinanceCourierEarning, earning_id)
        assert stored is not None and stored.status == "paid"
        assert stored.platform_share == Decimal("1.250")
        assert paid[0].courier_share + paid[0].incentive - paid[0].deduction == Decimal(
            "4.250"
        )

        earning_net, earning_entries = _sql_source_net(db, source_id=earning_id)
        assert earning_entries == 1
        assert earning_net == Decimal("0.000")
        payout_net, payout_entries = _sql_source_net(db, source_id=lifecycle.courier_id)
        assert payout_entries == 1
        assert payout_net == Decimal("0.000")

        before = db.scalar(select(func.count()).select_from(FinanceJournalEntry))
        FinanceService(db, actor="pg-courier").pay_courier_earnings(
            courier_id=lifecycle.courier_id, earning_ids=[earning_id]
        )
        db.commit()
        after = db.scalar(select(func.count()).select_from(FinanceJournalEntry))
        assert before == after


def test_postgres_migration_and_finance_tables_are_present(
    lifecycle: LifecycleEnv,
) -> None:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "public"
    with lifecycle.factory() as db:
        tables = set(
            db.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = :schema AND table_name LIKE 'finance_%'"
                ),
                {"schema": schema},
            ).scalars()
        )
        assert {
            "finance_journal_entries",
            "finance_journal_lines",
            "finance_ledger_audit",
            "finance_payment_intents",
            "finance_refunds",
            "finance_commissions",
            "finance_settlements",
            "finance_cod_reconciliations",
            "finance_courier_earnings",
            "finance_webhook_events",
            "finance_audit_log",
        } <= tables
        assert db.scalar(select(func.count()).select_from(FinanceWebhookEvent)) >= 0
        assert db.scalar(select(func.count()).select_from(FinanceAuditLog)) > 0
        assert db.scalar(select(func.count()).select_from(FinanceJournalEntry)) > 0
        assert (
            db.execute(text("SELECT current_database()")).scalar_one() == "sofra_test"
        )
        assert (
            db.execute(text("SELECT version()"))
            .scalar_one()
            .startswith("PostgreSQL 18.7")
        )
        assert (
            db.execute(
                text(
                    "SELECT COUNT(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND client_port = 55620"
                )
            ).scalar_one()
            == 0
        )
