"""Idempotency: a retry books once, a changed payload is a conflict."""

from __future__ import annotations

import pytest

from app.services.finance.ledger import (
    IdempotencyConflict,
    Ledger,
    MissingIdempotencyKey,
    credit,
    debit,
)


def _sale(ledger: Ledger, *, amount: str = "100.000", metadata=None):
    return ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", amount), credit("merchant.payable", amount)],
        metadata=metadata,
    )


def test_replay_with_same_payload_books_once(ledger: Ledger) -> None:
    first = _sale(ledger)
    second = _sale(ledger)

    assert second.id == first.id
    assert second.sequence == first.sequence
    assert len(ledger.transactions()) == 1
    assert ledger.get(first.id) == first


def test_replay_with_different_amount_is_a_conflict(ledger: Ledger) -> None:
    _sale(ledger, amount="100.000")
    with pytest.raises(IdempotencyConflict):
        _sale(ledger, amount="99.000")
    assert len(ledger.transactions()) == 1


def test_replay_with_different_metadata_is_a_conflict(ledger: Ledger) -> None:
    _sale(ledger, metadata={"intent": "pi_1"})
    with pytest.raises(IdempotencyConflict):
        _sale(ledger, metadata={"intent": "pi_2"})


def test_replay_with_different_reference_is_a_conflict(ledger: Ledger) -> None:
    _sale(ledger)
    with pytest.raises(IdempotencyConflict):
        ledger.post(
            reference="SALE-OTHER",
            idempotency_key="sale-1",
            postings=[debit("cash", "100.000"), credit("merchant.payable", "100.000")],
        )


def test_replay_ignores_the_clock(ledger: Ledger) -> None:
    """A retry may re-stamp its time; the key binds intent, not the clock."""
    from datetime import datetime, timezone

    first = _sale(ledger)
    second = ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", "100.000"), credit("merchant.payable", "100.000")],
        occurred_at=datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc),
    )
    assert second.id == first.id


def test_blank_key_is_refused(ledger: Ledger) -> None:
    with pytest.raises(MissingIdempotencyKey):
        ledger.post(
            reference="SALE-1",
            idempotency_key="  ",
            postings=[debit("cash", "1.000"), credit("merchant.payable", "1.000")],
        )
    assert ledger.transactions() == ()


def test_distinct_keys_book_separately(ledger: Ledger) -> None:
    first = ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", "10.000"), credit("merchant.payable", "10.000")],
    )
    second = ledger.post(
        reference="SALE-2",
        idempotency_key="sale-2",
        postings=[debit("cash", "10.000"), credit("merchant.payable", "10.000")],
    )
    assert (first.sequence, second.sequence) == (1, 2)
    assert ledger.raw_balance("cash") == 20

def test_key_is_permanent_even_after_reversal(ledger: Ledger) -> None:
    sale = _sale(ledger)
    ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")
    with pytest.raises(IdempotencyConflict):
        _sale(ledger, amount="50.000")
