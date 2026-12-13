"""Auditability: every accepted posting and reversal leaves an ordered record."""

from __future__ import annotations

import pytest

from app.services.finance.ledger import (
    AUDIT_ACTION_POSTED,
    AUDIT_ACTION_REVERSED,
    Ledger,
    UnknownAccount,
    credit,
    debit,
)


def _sale(ledger: Ledger):
    return ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", "100.000"), credit("merchant.payable", "100.000")],
    )


def test_posting_writes_one_audit_event(ledger: Ledger) -> None:
    sale = _sale(ledger)
    trail = ledger.audit_trail()

    assert len(trail) == 1
    event = trail[0]
    assert event.sequence == 1
    assert event.action == AUDIT_ACTION_POSTED
    assert event.transaction_id == sale.id
    assert event.actor == "test.actor"
    assert event.detail["total"] == "100.000"
    assert event.detail["lines"] == "2"


def test_reversal_writes_a_linked_audit_event(ledger: Ledger) -> None:
    sale = _sale(ledger)
    reversal = ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")
    trail = ledger.audit_trail()

    assert [event.action for event in trail] == [
        AUDIT_ACTION_POSTED,
        AUDIT_ACTION_REVERSED,
    ]
    assert trail[1].transaction_id == reversal.id
    assert trail[1].detail["original_id"] == str(sale.id)
    assert trail[1].detail["original_reference"] == "SALE-1"
    assert trail[1].detail["reason"] == "refund"


def test_rejected_posting_writes_no_event(ledger: Ledger) -> None:
    with pytest.raises(UnknownAccount):
        ledger.post(
            reference="BAD-1",
            idempotency_key="bad-1",
            postings=[
                debit("missing.account", "1.000"),
                credit("merchant.payable", "1.000"),
            ],
        )
    assert ledger.audit_trail() == ()


def test_replay_does_not_duplicate_the_event(ledger: Ledger) -> None:
    _sale(ledger)
    _sale(ledger)
    assert len(ledger.audit_trail()) == 1


def test_audit_sequence_is_strictly_increasing(ledger: Ledger) -> None:
    _sale(ledger)
    second = ledger.post(
        reference="SALE-2",
        idempotency_key="sale-2",
        postings=[debit("cash", "5.000"), credit("merchant.payable", "5.000")],
    )
    ledger.reverse(second.id, idempotency_key="rev-2", reason="refund")

    sequences = [event.sequence for event in ledger.audit_trail()]
    assert sequences == [1, 2, 3]


def test_audit_event_serialises_for_logging(ledger: Ledger) -> None:
    sale = _sale(ledger)
    payload = ledger.audit_trail()[0].as_dict()

    assert payload["action"] == AUDIT_ACTION_POSTED
    assert payload["transaction_id"] == str(sale.id)
    assert payload["actor"] == "test.actor"
    assert payload["detail"] == {
        "reference": "SALE-1",
        "total": "100.000",
        "lines": "2",
    }
    assert isinstance(payload["occurred_at"], str)


def test_actor_is_recorded_from_the_ledger(chart) -> None:
    from app.services.finance.ledger import InMemoryLedgerStore, Ledger

    ledger = Ledger(chart=chart, store=InMemoryLedgerStore(), actor="ops.user.7")
    _sale(ledger)
    assert ledger.audit_trail()[0].actor == "ops.user.7"
