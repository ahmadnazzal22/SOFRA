"""Reversals: linked, capped, one-way, and never an edit of the original."""

from __future__ import annotations

import pytest

from app.services.finance.ledger import (
    AlreadyReversed,
    EntrySide,
    IdempotencyConflict,
    Ledger,
    LedgerError,
    OverReversal,
    ReversalDirectionError,
    ReversalOfReversal,
    UnbalancedJournal,
    credit,
    debit,
)


def _sale(ledger: Ledger, *, amount: str = "100.000"):
    return ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", amount), credit("merchant.payable", amount)],
    )


def test_full_reversal_mirrors_every_line(ledger: Ledger) -> None:
    sale = _sale(ledger)
    reversal = ledger.reverse(
        sale.id, idempotency_key="rev-1", reason="customer refund"
    )

    assert reversal.is_reversal
    assert reversal.reversal_of == sale.id
    assert reversal.reason == "customer refund"
    assert reversal.reference == "reversal:SALE-1"
    sides = {(item.account_code, item.side) for item in reversal.postings}
    assert sides == {
        ("cash", EntrySide.CREDIT),
        ("merchant.payable", EntrySide.DEBIT),
    }
    assert ledger.balance("cash") == 0
    assert ledger.balance("merchant.payable") == 0
    assert ledger.is_reversed(sale.id)
    assert ledger.outstanding(sale.id) == 0


def test_second_full_reversal_is_refused(ledger: Ledger) -> None:
    sale = _sale(ledger)
    ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")
    with pytest.raises(AlreadyReversed):
        ledger.reverse(sale.id, idempotency_key="rev-2", reason="refund again")


def test_reversal_cannot_be_reversed(ledger: Ledger) -> None:
    sale = _sale(ledger)
    reversal = ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")
    with pytest.raises(ReversalOfReversal):
        ledger.reverse(reversal.id, idempotency_key="rev-2", reason="undo reversal")


def test_partial_reversal_leaves_the_remainder_open(ledger: Ledger) -> None:
    sale = _sale(ledger)
    reversal = ledger.reverse(
        sale.id,
        idempotency_key="rev-part-1",
        reason="partial refund",
        postings=[credit("cash", "40.000"), debit("merchant.payable", "40.000")],
    )
    assert reversal.total_debit == 40
    assert ledger.outstanding(sale.id) == 60
    assert ledger.balance("cash") == 60
    assert not ledger.is_reversed(sale.id)

    ledger.reverse(sale.id, idempotency_key="rev-part-2", reason="rest of refund")
    assert ledger.outstanding(sale.id) == 0
    assert ledger.balance("cash") == 0


def test_over_reversal_is_refused(ledger: Ledger) -> None:
    sale = _sale(ledger)
    with pytest.raises(OverReversal):
        ledger.reverse(
            sale.id,
            idempotency_key="rev-1",
            reason="too much",
            postings=[
                credit("cash", "120.000"),
                debit("merchant.payable", "120.000"),
            ],
        )
    assert ledger.transactions() == (sale,)


def test_partial_reversal_cannot_exceed_the_remainder(ledger: Ledger) -> None:
    sale = _sale(ledger)
    ledger.reverse(
        sale.id,
        idempotency_key="rev-part-1",
        reason="partial",
        postings=[credit("cash", "80.000"), debit("merchant.payable", "80.000")],
    )
    with pytest.raises(OverReversal):
        ledger.reverse(
            sale.id,
            idempotency_key="rev-part-2",
            reason="too much",
            postings=[credit("cash", "30.000"), debit("merchant.payable", "30.000")],
        )


def test_reversal_must_mirror_an_account_on_the_original(ledger: Ledger) -> None:
    sale = _sale(ledger)
    with pytest.raises(ReversalDirectionError):
        ledger.reverse(
            sale.id,
            idempotency_key="rev-1",
            reason="wrong account",
            postings=[
                credit("psp.clearance", "10.000"),
                debit("merchant.payable", "10.000"),
            ],
        )


def test_reversal_must_use_the_opposite_side(ledger: Ledger) -> None:
    sale = _sale(ledger)
    with pytest.raises(ReversalDirectionError):
        ledger.reverse(
            sale.id,
            idempotency_key="rev-1",
            reason="wrong side",
            postings=[debit("cash", "10.000"), credit("merchant.payable", "10.000")],
        )


def test_explicit_reversal_must_balance(ledger: Ledger) -> None:
    sale = _sale(ledger)
    with pytest.raises(UnbalancedJournal):
        ledger.reverse(
            sale.id,
            idempotency_key="rev-1",
            reason="unbalanced",
            postings=[
                credit("cash", "10.000"),
                debit("merchant.payable", "9.000"),
            ],
        )


def test_reversal_requires_a_reason(ledger: Ledger) -> None:
    sale = _sale(ledger)
    with pytest.raises(LedgerError):
        ledger.reverse(sale.id, idempotency_key="rev-1", reason="   ")


def test_reversal_replay_is_idempotent(ledger: Ledger) -> None:
    sale = _sale(ledger)
    first = ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")
    second = ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")

    assert second.id == first.id
    assert len(ledger.transactions()) == 2


def test_reversal_replay_with_a_different_reason_conflicts(ledger: Ledger) -> None:
    sale = _sale(ledger)
    ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")
    with pytest.raises(IdempotencyConflict):
        ledger.reverse(sale.id, idempotency_key="rev-1", reason="another reason")


def test_original_is_never_modified(ledger: Ledger) -> None:
    sale = _sale(ledger)
    snapshot = tuple(sale.postings)
    ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")

    stored = ledger.get(sale.id)
    assert stored == sale
    assert stored.postings == snapshot
    assert stored.reason is None
    assert stored.reversal_of is None
    assert stored.sequence == 1


def test_trial_balance_stays_balanced_across_reversals(ledger: Ledger) -> None:
    sale = _sale(ledger)
    ledger.reverse(
        sale.id,
        idempotency_key="rev-part",
        reason="partial",
        postings=[credit("cash", "25.000"), debit("merchant.payable", "25.000")],
    )
    balance = ledger.trial_balance()
    assert balance.is_balanced
    assert balance.total_debit == balance.total_credit == 125
