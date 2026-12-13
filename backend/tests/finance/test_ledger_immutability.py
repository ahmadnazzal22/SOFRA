"""Posted records are immutable, and the store exposes no way to rewrite them."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from app.services.finance.ledger import (
    Account,
    AccountType,
    ChartOfAccounts,
    ImmutableRecord,
    JournalTransaction,
    Ledger,
    credit,
    debit,
)


def _sale(ledger: Ledger) -> JournalTransaction:
    return ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", "100.000"), credit("merchant.payable", "100.000")],
        metadata={"intent": "pi_1"},
    )


def test_posting_is_frozen() -> None:
    posting = debit("cash", "1.000")
    with pytest.raises(FrozenInstanceError):
        posting.amount = Decimal("2.000")  # type: ignore[misc]


def test_transaction_is_frozen(ledger: Ledger) -> None:
    transaction = _sale(ledger)
    with pytest.raises(FrozenInstanceError):
        transaction.reference = "EDITED"  # type: ignore[misc]


def test_metadata_cannot_be_mutated(ledger: Ledger) -> None:
    transaction = _sale(ledger)
    with pytest.raises(TypeError):
        transaction.metadata["intent"] = "other"  # type: ignore[index]


def test_postings_are_a_tuple(ledger: Ledger) -> None:
    transaction = _sale(ledger)
    assert isinstance(transaction.postings, tuple)


def test_store_returns_tuples(ledger: Ledger) -> None:
    _sale(ledger)
    assert isinstance(ledger.transactions(), tuple)
    assert isinstance(ledger.audit_trail(), tuple)


def test_store_has_no_mutation_api(ledger: Ledger) -> None:
    store = ledger.store
    for forbidden in ("update", "delete", "remove", "replace", "truncate"):
        assert not hasattr(store, forbidden)


def test_stored_transaction_is_the_same_object(ledger: Ledger) -> None:
    """Nothing rewrites or re-copies an accepted transaction."""
    transaction = _sale(ledger)
    assert ledger.get(transaction.id) is transaction


def test_account_is_immutable() -> None:
    account = Account("cash", "Cash", AccountType.ASSET)
    with pytest.raises(ImmutableRecord):
        account._code = "bank"  # type: ignore[attr-defined]


def test_chart_is_immutable_and_branching(chart: ChartOfAccounts) -> None:
    before = len(chart)
    extended = chart.with_account(
        Account("merchant.payable.M1", "Merchant 1 payable", AccountType.LIABILITY)
    )
    assert len(chart) == before
    assert len(extended) == before + 1
    with pytest.raises(ImmutableRecord):
        chart._accounts = {}  # type: ignore[attr-defined]


def test_audit_event_is_frozen(ledger: Ledger) -> None:
    _sale(ledger)
    event = ledger.audit_trail()[0]
    with pytest.raises(FrozenInstanceError):
        event.actor = "someone"  # type: ignore[misc]
