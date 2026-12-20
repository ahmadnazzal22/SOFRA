"""End-to-end tests of the persistent financial core on an isolated database.

These tests exercise the real service against a SQLite fixture. No shared
Postgres database, container or external service is used.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.models.finance import (
    FinanceAuditLog,
    FinanceJournalEntry,
    FinanceRefund,
    FinanceSettlementLine,
    FinanceWebhookEvent,
)
from app.services.finance.ledger.entries import credit, debit
from app.services.finance.policy import (
    AuthorizationError,
    Conflict,
    CourierSplit,
    InvalidState,
    PolicyRequired,
)
from app.services.finance.service import FinanceService
from app.services.finance.webhooks import TEST_ADAPTER, WebhookError
from tests.finance.conftest import FinanceFixture


def test_posting_is_idempotent_and_balanced(finance_db: FinanceFixture) -> None:
    service = finance_db.service
    postings = [debit("cash.korsera", "12.500"), credit("revenue.other", "12.500")]
    first = service.post_journal(
        reference="manual:1",
        postings=postings,
        idempotency_key="manual.1",
        source_type="manual",
    )
    second = service.post_journal(
        reference="manual:1",
        postings=postings,
        idempotency_key="manual.1",
        source_type="manual",
    )
    finance_db.commit()
    assert first.id == second.id
    assert service._ledger().balance("cash.korsera") == Decimal("12.500")
    trial = finance_db.reports.trial_balance()
    assert trial["balanced"] is True
    assert trial["difference"] == "0.000"
    assert sum(1 for row in trial["rows"] if row["account"] == "cash.korsera") == 1
    audit = finance_db.reports.audit_log()
    assert audit["total"] >= 2


def test_posting_rejects_unbalanced_journal(finance_db: FinanceFixture) -> None:
    with pytest.raises(InvalidState):
        finance_db.service.post_journal(
            reference="broken",
            postings=[debit("cash.korsera", "1.000")],
            idempotency_key="broken.1",
            source_type="manual",
        )


def test_closed_period_blocks_new_postings(
    finance_db: FinanceFixture, fixed_now
) -> None:
    service = finance_db.service
    period = service.create_period(
        "2026-06", fixed_now - timedelta(days=1), fixed_now + timedelta(days=1)
    )
    service.close_period(period.id)
    finance_db.commit()
    with pytest.raises(InvalidState, match="closed"):
        service.post_journal(
            reference="late",
            postings=[debit("cash.korsera", "1.000"), credit("revenue.other", "1.000")],
            idempotency_key="late.1",
            source_type="manual",
            occurred_at=fixed_now,
        )


def test_payment_capture_commission_and_full_refund(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="20.000")
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.1", provider_code="paytabs"
    )
    service.mark_payment_captured(intent.id, "capture.1")
    service.create_commission_rule(
        basis="order_total", rate=Decimal("0.100"), note="approved 10% rate"
    )
    commission = service.accrue_commission(order_id)
    request = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("20.000"),
        reason="customer cancelled",
        commission_policy="reverse",
        idempotency_key="refund.1",
    )
    service.approve_refund(request.id)
    refund = service.submit_refund(request.id)
    finance_db.commit()
    assert refund.status == "succeeded"
    assert refund.provider_reference.startswith("paytabs-refund-")
    assert refund_provider.calls[0]["provider_reference"] == "capture.1"
    assert refund_provider.calls[0]["cart_id"] == str(request.id)
    assert commission.status == "reversed"
    ledger = service._ledger()
    assert ledger.balance("cash.psp") == Decimal("0.000")
    assert ledger.balance("liability.customer_advance") == Decimal("0.000")
    assert ledger.balance("revenue.commission") == Decimal("0.000")
    assert ledger.balance("liability.restaurant_payable") == Decimal("0.000")
    assert ledger.trial_balance().is_balanced


def test_partial_refund_reversal_balances(
    finance_db: FinanceFixture, monkeypatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="9.999")
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.2", provider_code="paytabs"
    )
    service.mark_payment_captured(intent.id, "capture.2")
    service.create_commission_rule(
        basis="order_total", rate=Decimal("0.333"), note="approved third"
    )
    service.accrue_commission(order_id)
    refund = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("3.333"),
        reason="partial return",
        commission_policy="reverse",
        idempotency_key="refund.2",
    )
    service.approve_refund(refund.id)
    result = service.submit_refund(refund.id)
    finance_db.commit()
    assert result.status == "succeeded"
    assert result.journal_entry_id is not None
    finance_db.session.refresh(intent)
    assert intent.status == "partially_refunded"
    assert service._ledger().trial_balance().is_balanced


def test_chargeback_is_journaled_and_case_id_is_unique(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="20.000")
    intent = service.create_payment_intent(order_id=order_id, idempotency_key="pay.cb")
    service.mark_payment_captured(intent.id, "capture.cb")

    chargeback = service.record_chargeback(
        payment_intent_id=intent.id,
        provider_case_id="case.cb.1",
        amount=Decimal("4.000"),
        reason="confirmed fraud",
    )
    finance_db.commit()
    assert chargeback.journal_entry_id is not None
    ledger = service._ledger()
    assert ledger.balance("expense.gateway_fees") == Decimal("4.000")
    assert ledger.balance("cash.psp") == Decimal("16.000")
    assert ledger.trial_balance().is_balanced
    with pytest.raises(Conflict, match="already recorded"):
        service.record_chargeback(
            payment_intent_id=intent.id,
            provider_case_id="case.cb.1",
            amount=Decimal("4.000"),
            reason="duplicate file",
        )


def test_settlement_requires_approval_and_pays_once(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    store_id, branch_id = finance_db.store_and_branch()
    order_id = finance_db.order(total="20.000", pair=(store_id, branch_id))
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.settle"
    )
    service.mark_payment_captured(intent.id, "capture.settle")
    service.create_commission_rule(
        basis="order_total", rate=Decimal("0.100"), note="approved settlement rate"
    )
    service.accrue_commission(order_id)

    moment = datetime.now(timezone.utc)
    settlement = service.create_settlement(
        store_id=store_id,
        starts_at=moment - timedelta(days=1),
        ends_at=moment + timedelta(days=1),
        idempotency_key="settlement.1",
    )
    replay = service.create_settlement(
        store_id=store_id,
        starts_at=moment - timedelta(days=1),
        ends_at=moment + timedelta(days=1),
        idempotency_key="settlement.1",
    )
    assert replay.id == settlement.id
    assert settlement.total_sales == Decimal("20.000")
    assert settlement.total_commission == Decimal("2.000")
    assert settlement.net_due == Decimal("18.000")

    with pytest.raises(InvalidState, match="approved"):
        service.pay_settlement(settlement.id, "bank.early")
    service.approve_settlement(settlement.id)
    paid = service.pay_settlement(settlement.id, "bank.1")
    repeated = service.pay_settlement(settlement.id, "bank.1")
    finance_db.commit()
    assert paid.status == repeated.status == "paid"
    assert paid.journal_entry_id is not None
    ledger = service._ledger()
    assert ledger.balance("liability.restaurant_payable") == Decimal("0.000")
    assert ledger.balance("cash.korsera") == Decimal("-18.000")
    assert ledger.trial_balance().is_balanced


def test_payment_provider_fails_closed(finance_db: FinanceFixture, monkeypatch) -> None:
    monkeypatch.delenv("SOFRA_ENVIRONMENT", raising=False)
    order_id = finance_db.order(total="5.000")
    with pytest.raises(PolicyRequired, match="fail closed"):
        finance_db.service.create_payment_intent(
            order_id=order_id, idempotency_key="no.provider"
        )


def test_refund_requires_commission_policy(
    finance_db: FinanceFixture, monkeypatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="5.000")
    intent = service.create_payment_intent(order_id=order_id, idempotency_key="pay.3")
    service.mark_payment_captured(intent.id, "capture.3")
    with pytest.raises(PolicyRequired):
        service.request_refund(  # type: ignore[call-arg]
            payment_intent_id=intent.id,
            amount=Decimal("1.000"),
            reason="no policy supplied",
            idempotency_key="refund.no.policy",
        )


def test_webhook_signature_and_replay(finance_db: FinanceFixture) -> None:
    service = finance_db.service
    body = b'{"id":"evt.1","type":"payment.captured"}'
    secret = "test-webhook-secret"
    timestamp = str(int(datetime.now(timezone.utc).timestamp()))
    signed = timestamp.encode() + b"." + body
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    header = f"t={timestamp},v1={signature}"
    assert service.verify_webhook_signature(raw_body=body, header=header, secret=secret)
    assert not service.verify_webhook_signature(
        raw_body=body + b"x", header=header, secret=secret
    )
    calls: list[dict] = []

    def handler(payload: dict) -> str:
        calls.append(payload)
        return "processed"

    first, created = service.handle_webhook(
        provider_code="test",
        event_id="evt.1",
        raw_body=body,
        signature_header=header,
        secret=secret,
        handler=handler,
    )
    second, replayed = service.handle_webhook(
        provider_code="test",
        event_id="evt.1",
        raw_body=body,
        signature_header=header,
        secret=secret,
        handler=handler,
    )
    finance_db.commit()
    assert created is True and replayed is False
    assert first.id == second.id
    assert len(calls) == 1


def test_cod_and_courier_earnings(finance_db: FinanceFixture, fixed_now) -> None:
    service = finance_db.service
    courier = finance_db.user()
    order_id = finance_db.order(total="7.500")
    collection = service.record_cod_collection(
        order_id=order_id,
        courier_id=courier,
        collected_amount=Decimal("7.500"),
        collected_at=fixed_now,
    )
    handover = service.record_handover(
        courier_id=courier,
        collection_ids=[collection.id],
        handed_amount=Decimal("7.400"),
        handed_at=fixed_now + timedelta(hours=1),
        idempotency_key="handover.1",
    )
    reconciliation = service.reconcile_cod(
        courier_id=courier,
        starts_at=fixed_now - timedelta(hours=1),
        ends_at=fixed_now + timedelta(hours=2),
        variance_policy="investigate_only",
        notes="shortage under review",
        idempotency_key="cod.reconciliation.1",
    )
    approver = FinanceService(finance_db.session, actor="test.approver")
    approver.approve_cod_reconciliation(reconciliation.id)
    earning = service.record_courier_earning(
        courier_id=courier,
        delivery_ref="delivery.1",
        fee_total=Decimal("2.000"),
        split=CourierSplit(courier_share=Decimal("1.500")),
    )
    service.pay_courier_earnings(courier_id=courier, earning_ids=[earning.id])
    finance_db.commit()
    assert collection.status == "collected"
    assert handover.handed_amount == Decimal("7.400")
    assert reconciliation.shortage == Decimal("0.100")
    assert earning.status == "paid"
    statement = finance_db.reports.courier_statement(courier)
    assert statement["paid"] == "1.500"
    assert statement["cash_collected"] == "7.500"
    assert statement["cash_handed"] == "7.400"
    assert service._ledger().trial_balance().is_balanced


def test_discount_bearer_and_income_posting(
    finance_db: FinanceFixture, fixed_now
) -> None:
    service = finance_db.service
    order_id = finance_db.order(total="10.000")
    with pytest.raises(PolicyRequired):
        service.allocate_discount(  # type: ignore[call-arg]
            order_id=order_id,
            source_type="coupon",
            source_id="coupon.1",
            amount=Decimal("1.000"),
        )
    discount = service.allocate_discount(
        order_id=order_id,
        source_type="coupon",
        source_id="coupon.1",
        amount=Decimal("1.000"),
        borne_by="platform",
    )
    income = service.create_income_expense(
        kind="expense",
        category="salaries",
        description="monthly payroll",
        amount=Decimal("100.000"),
        funding="cash",
        occurred_at=fixed_now,
        account_code="expense.salaries",
        idempotency_key="ie.1",
    )
    service.approve_income_expense(income.id)
    service.post_income_expense(income.id)
    finance_db.commit()
    assert discount.journal_entry_id is not None
    assert income.status == "posted"
    assert service._ledger().trial_balance().is_balanced
    assert finance_db.reports.payables()["total"] == "0.000"


def test_cannot_hand_over_another_couriers_cash(
    finance_db: FinanceFixture, fixed_now
) -> None:
    service = finance_db.service
    courier_a, courier_b = finance_db.user(), finance_db.user()
    collection = service.record_cod_collection(
        order_id=finance_db.order(total="1.000"),
        courier_id=courier_a,
        collected_amount=Decimal("1.000"),
        collected_at=fixed_now,
    )
    with pytest.raises(AuthorizationError):
        service.record_handover(
            courier_id=courier_b,
            collection_ids=[collection.id],
            handed_amount=Decimal("1.000"),
            handed_at=fixed_now,
            idempotency_key="handover.cross-courier",
        )


# ---------------------------------------------------------------------------
# Regressions for the closure audit Batch A finance fixes.
# ---------------------------------------------------------------------------
def test_pending_refunds_reserve_capture_capacity(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="20.000")
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.capacity"
    )
    service.mark_payment_captured(intent.id, "capture.capacity")

    first = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("20.000"),
        reason="pending refund reserves the full capture",
        commission_policy="keep",
        idempotency_key="refund.capacity.1",
    )
    with pytest.raises(InvalidState, match="remaining refundable amount"):
        service.request_refund(
            payment_intent_id=intent.id,
            amount=Decimal("0.001"),
            reason="second refund must not stack on the first",
            commission_policy="keep",
            idempotency_key="refund.capacity.2",
        )

    # A failed refund releases the reservation it held.
    first.status = "failed"
    finance_db.session.flush()
    second = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("20.000"),
        reason="capacity released after failure",
        commission_policy="keep",
        idempotency_key="refund.capacity.3",
    )
    assert second.id != first.id


def test_submit_refund_rechecks_capacity_under_race(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="20.000")
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.recheck", provider_code="paytabs"
    )
    service.mark_payment_captured(intent.id, "capture.recheck")
    service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("10.000"),
        reason="already reserves capacity",
        commission_policy="keep",
        idempotency_key="refund.recheck.1",
    )
    # Model an approved row created before the capacity guard existed. Processing
    # must still reject it instead of posting a refund beyond the capture.
    racy = FinanceRefund(
        payment_intent_id=intent.id,
        order_id=order_id,
        amount=Decimal("15.000"),
        currency="JOD",
        status="approved",
        reason="stale approval from a concurrent request",
        commission_policy="keep",
        requested_by="test.admin",
        approved_by="test.admin",
        idempotency_key="refund.recheck.2",
    )
    finance_db.session.add(racy)
    finance_db.session.flush()
    with pytest.raises(InvalidState, match="remaining refundable amount"):
        service.submit_refund(racy.id)
    # The refused submission never reached the provider.
    assert refund_provider.calls == []
    assert racy.status == "approved"


def test_commission_basis_item_subtotal_excludes_delivery(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="20.000", subtotal="15.000")
    service.create_commission_rule(
        basis="item_subtotal", rate=Decimal("0.100"), note="approved item rate"
    )
    commission = service.accrue_commission(order_id)
    finance_db.commit()
    assert commission.gross_amount == Decimal("15.000")
    assert commission.commission_amount == Decimal("1.500")
    assert commission.restaurant_net == Decimal("13.500")


def test_settlement_sale_lines_exclude_unpaid_orders(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    store_id, branch_id = finance_db.store_and_branch()
    paid_order = finance_db.order(total="10.000", pair=(store_id, branch_id))
    finance_db.order(total="7.000", pair=(store_id, branch_id))
    intent = service.create_payment_intent(
        order_id=paid_order, idempotency_key="pay.settle.lines"
    )
    service.mark_payment_captured(intent.id, "capture.settle.lines")
    moment = datetime.now(timezone.utc)
    settlement = service.create_settlement(
        store_id=store_id,
        starts_at=moment - timedelta(days=1),
        ends_at=moment + timedelta(days=1),
        idempotency_key="settlement.lines",
    )
    finance_db.session.flush()
    sale_lines = list(
        finance_db.session.scalars(
            select(FinanceSettlementLine).where(
                FinanceSettlementLine.settlement_id == settlement.id,
                FinanceSettlementLine.kind == "sale",
            )
        )
    )
    assert settlement.total_sales == Decimal("10.000")
    assert [line.order_id for line in sale_lines] == [paid_order]
    assert [line.amount for line in sale_lines] == [Decimal("10.000")]


def test_collection_cannot_be_handed_over_twice(
    finance_db: FinanceFixture, fixed_now: datetime
) -> None:
    service = finance_db.service
    courier = finance_db.user()
    collection = service.record_cod_collection(
        order_id=finance_db.order(total="1.000"),
        courier_id=courier,
        collected_amount=Decimal("1.000"),
        collected_at=fixed_now,
    )
    service.record_handover(
        courier_id=courier,
        collection_ids=[collection.id],
        handed_amount=Decimal("1.000"),
        handed_at=fixed_now + timedelta(hours=1),
        idempotency_key="handover.first",
    )
    with pytest.raises(Conflict, match="already assigned"):
        service.record_handover(
            courier_id=courier,
            collection_ids=[collection.id],
            handed_amount=Decimal("1.000"),
            handed_at=fixed_now + timedelta(hours=2),
            idempotency_key="handover.double",
        )


def test_webhook_adapter_rejects_malformed_json_before_dedupe(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    body = b"{not-json"
    secret = "test-webhook-secret"
    timestamp = str(int(datetime.now(timezone.utc).timestamp()))
    signature = hmac.new(
        secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    header = f"t={timestamp},v1={signature}"
    with pytest.raises(WebhookError) as error:
        service.handle_webhook(
            provider_code="test",
            event_id="evt.malformed.json",
            raw_body=body,
            signature_header=header,
            secret=secret,
            handler=lambda _: "processed",
            adapter=TEST_ADAPTER,
        )
    assert error.value.status_code == 400
    assert "not valid JSON" in error.value.detail
    assert (
        finance_db.session.scalar(
            select(FinanceWebhookEvent).where(
                FinanceWebhookEvent.event_id == "evt.malformed.json"
            )
        )
        is None
    )


def test_payment_status_transition_matrix_blocks_regression(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="2.000")
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.transitions"
    )
    service.mark_payment_captured(intent.id, "capture.transitions")
    with pytest.raises(InvalidState, match="Invalid payment status transition"):
        service._transition(intent, "pending", "regression guard")


def test_failed_refund_releases_capacity_and_replay_posts_once(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="12.000")
    intent = service.create_payment_intent(
        order_id=order_id,
        idempotency_key="pay.refund.lifecycle",
        provider_code="paytabs",
    )
    service.mark_payment_captured(intent.id, "capture.refund.lifecycle")
    journal_count = len(list(finance_db.session.scalars(select(FinanceJournalEntry))))

    failed_request = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("12.000"),
        reason="provider declined the first attempt",
        commission_policy="keep",
        idempotency_key="refund.lifecycle.failed",
    )
    service.approve_refund(failed_request.id)
    failed = service.process_refund(
        failed_request.id, failure_code="provider_declined"
    )
    assert failed.status == "failed"
    assert failed.failure_code == "provider_declined"
    assert len(list(finance_db.session.scalars(select(FinanceJournalEntry)))) == (
        journal_count
    )

    retry = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("12.000"),
        reason="retry after provider decline",
        commission_policy="keep",
        idempotency_key="refund.lifecycle.retry",
    )
    service.approve_refund(retry.id)
    succeeded = service.submit_refund(retry.id)
    finance_db.commit()
    assert succeeded.status == "succeeded"
    assert succeeded.provider_reference.startswith("paytabs-refund-")
    assert len(refund_provider.calls) == 1
    finance_db.session.refresh(intent)
    assert intent.status == "refunded"
    settled_count = len(list(finance_db.session.scalars(select(FinanceJournalEntry))))
    assert settled_count == journal_count + 1
    assert finance_db.reports.trial_balance()["balanced"] is True

    # Re-submitting a settled refund reconciles nothing and never refunds again.
    replay = service.submit_refund(retry.id)
    finance_db.commit()
    assert replay.id == succeeded.id
    assert replay.provider_reference == succeeded.provider_reference
    assert len(refund_provider.calls) == 1

    # The legacy entry point cannot settle a refund from caller evidence.
    with pytest.raises(PolicyRequired, match="verified provider success"):
        service.process_refund(
            failed_request.id, provider_reference="a-different-reference"
        )
    assert len(list(finance_db.session.scalars(select(FinanceJournalEntry)))) == (
        settled_count
    )
    assert finance_db.reports.trial_balance()["difference"] == "0.000"


def test_audit_and_webhook_error_text_are_redacted(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    service.audit(
        "redaction.probe",
        "test",
        "probe",
        reason="notify customer@example.com",
        detail={
            "Authorization": "Bearer secret-token-value-123",
            "customer_email": "customer@example.com",
            "note": "signature=abcdef1234567890",
            "safe": "ok",
        },
    )
    finance_db.session.flush()

    body = b'{"id":"evt.redaction","type":"payment.captured"}'
    timestamp = str(int(datetime.now(timezone.utc).timestamp()))
    signature = hmac.new(
        b"test-webhook-secret", timestamp.encode() + b"." + body, hashlib.sha256
    ).hexdigest()

    def failing_handler(_: Any) -> str:
        raise RuntimeError(
            "Authorization: Bearer secret-token-value-123 "
            "for customer@example.com signature=abcdef1234567890"
        )

    with pytest.raises(RuntimeError):
        service.handle_webhook(
            provider_code="test",
            event_id="evt.redaction",
            raw_body=body,
            signature_header=f"t={timestamp},v1={signature}",
            secret="test-webhook-secret",
            handler=failing_handler,
        )
    finance_db.commit()

    audit = finance_db.session.scalar(
        select(FinanceAuditLog).where(FinanceAuditLog.action == "redaction.probe")
    )
    assert audit is not None
    assert "customer@example.com" not in (audit.reason or "")
    assert audit.detail_json["Authorization"] == "[REDACTED]"
    assert audit.detail_json["customer_email"] == "[REDACTED]"
    assert "abcdef1234567890" not in str(audit.detail_json)
    assert audit.detail_json["safe"] == "ok"

    event = finance_db.session.scalar(
        select(FinanceWebhookEvent).where(
            FinanceWebhookEvent.event_id == "evt.redaction"
        )
    )
    assert event is not None
    assert event.status == "failed"
    assert event.last_error is not None
    assert "secret-token-value-123" not in event.last_error
    assert "customer@example.com" not in event.last_error
    assert "abcdef1234567890" not in event.last_error


def _guard_unbounded_scalars(monkeypatch, session, table_name: str) -> None:
    """Fail if a paginated read loads the whole table just to count it."""
    original = session.scalars

    def guarded(statement, *args, **kwargs):
        sql = str(statement).lower()
        if table_name.lower() in sql and "limit" not in sql:
            raise AssertionError(f"Unbounded scalar read of {table_name}: {sql}")
        return original(statement, *args, **kwargs)

    monkeypatch.setattr(session, "scalars", guarded)


def test_journal_pagination_total_uses_count_query(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = finance_db.service
    service.post_journal(
        reference="journal.pagination",
        postings=[debit("cash.psp", "1.000"), credit("revenue.other", "1.000")],
        idempotency_key="journal.pagination",
        source_type="manual",
    )
    finance_db.commit()
    _guard_unbounded_scalars(
        monkeypatch, finance_db.session, FinanceJournalEntry.__tablename__
    )

    total, rows = finance_db.reports.journal(limit=1, offset=0)
    assert total >= 1
    assert len(rows) == 1


def test_finance_audit_log_pagination_total_uses_count_query(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    finance_db.service.audit("pagination.probe", "probe", "pagination-target")
    finance_db.commit()
    _guard_unbounded_scalars(
        monkeypatch, finance_db.session, FinanceAuditLog.__tablename__
    )

    page = finance_db.reports.audit_log(limit=1, offset=0)
    assert page["total"] >= 1
    assert len(page["rows"]) == 1


def test_refund_idempotency_key_is_bound_to_the_original_request(
    finance_db: FinanceFixture,
) -> None:
    service = finance_db.service
    intent = service.create_payment_intent(
        order_id=finance_db.order(total="10.000"),
        idempotency_key="pay.refund.idempotency",
        provider_code="paytabs",
    )
    service.mark_payment_captured(intent.id, "capture.refund.idempotency")
    first = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("10.000"),
        reason="original request",
        commission_policy="keep",
        idempotency_key="refund.idempotency.bound",
    )
    replay = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("10.000"),
        reason="original request",
        commission_policy="keep",
        idempotency_key="refund.idempotency.bound",
    )
    assert replay.id == first.id

    with pytest.raises(Conflict, match="different refund request"):
        service.request_refund(
            payment_intent_id=intent.id,
            amount=Decimal("5.000"),
            reason="original request",
            commission_policy="keep",
            idempotency_key="refund.idempotency.bound",
        )
    assert len(list(finance_db.session.scalars(select(FinanceRefund)))) == 1
