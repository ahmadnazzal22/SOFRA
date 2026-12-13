"""Read models must prove their arithmetic, not merely display it."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.finance.ledger import (
    EntrySide,
    InMemoryLedgerStore,
    JournalTransaction,
    Ledger,
    LedgerError,
    LedgerIntegrityError,
    credit,
    debit,
)

T1 = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)
T2 = T1 + timedelta(hours=1)


def _sale(ledger: Ledger, *, amount: str = "100.000", key: str = "sale-1"):
    return ledger.post(
        reference=f"SALE-{key}",
        idempotency_key=key,
        occurred_at=T1,
        postings=[debit("cash", amount), credit("merchant.payable", amount)],
    )


def test_trial_balance_nets_to_zero(ledger: Ledger) -> None:
    _sale(ledger)
    balance = ledger.trial_balance()

    assert balance.is_balanced
    assert balance.difference == 0
    assert balance.total_debit == Decimal("100.000")
    assert balance.total_credit == Decimal("100.000")
    assert {row.account_code for row in balance.rows} == {
        "cash",
        "merchant.payable",
    }
    cash_row = next(row for row in balance.rows if row.account_code == "cash")
    assert cash_row.net == Decimal("100.000")


def test_balances_use_each_accounts_normal_side(ledger: Ledger) -> None:
    _sale(ledger)

    assert ledger.balance("cash") == Decimal("100.000")
    assert ledger.raw_balance("cash") == Decimal("100.000")
    assert ledger.balance("merchant.payable") == Decimal("100.000")
    assert ledger.raw_balance("merchant.payable") == Decimal("-100.000")


def test_revenue_and_expense_journals_stay_balanced(ledger: Ledger) -> None:
    ledger.post(
        reference="FEE-1",
        idempotency_key="fee-1",
        postings=[
            debit("platform.fees", "5.000"),
            credit("cash", "5.000"),
        ],
    )
    balance = ledger.trial_balance()

    assert balance.is_balanced
    assert ledger.balance("platform.fees") == Decimal("5.000")
    assert ledger.balance("cash") == Decimal("-5.000")


def test_statement_shows_running_balance(ledger: Ledger) -> None:
    sale = _sale(ledger)
    ledger.reverse(
        sale.id,
        idempotency_key="rev-part",
        reason="partial refund",
        postings=[credit("cash", "40.000"), debit("merchant.payable", "40.000")],
    )
    lines = ledger.statement("cash")

    assert [line.side for line in lines] == [EntrySide.DEBIT, EntrySide.CREDIT]
    assert [line.running_balance for line in lines] == [
        Decimal("100.000"),
        Decimal("60.000"),
    ]
    assert lines[0].transaction_id == sale.id


def test_as_of_filters_by_occurred_at(ledger: Ledger) -> None:
    _sale(ledger, amount="100.000", key="sale-1")
    ledger.post(
        reference="SALE-2",
        idempotency_key="sale-2",
        occurred_at=T2,
        postings=[debit("cash", "50.000"), credit("merchant.payable", "50.000")],
    )

    assert ledger.raw_balance("cash", as_of=T1) == Decimal("100.000")
    assert ledger.raw_balance("cash") == Decimal("150.000")
    assert ledger.trial_balance(as_of=T1).total_debit == Decimal("100.000")


def test_as_of_must_be_timezone_aware(ledger: Ledger) -> None:
    _sale(ledger)
    with pytest.raises(LedgerError):
        ledger.raw_balance("cash", as_of=datetime(2026, 11, 20, 9, 0))


def test_trial_balance_of_an_empty_ledger(ledger: Ledger) -> None:
    balance = ledger.trial_balance()
    assert balance.rows == ()
    assert balance.total_debit == 0
    assert balance.total_credit == 0
    assert balance.is_balanced


def test_outstanding_and_reversed_total(ledger: Ledger) -> None:
    sale = _sale(ledger)
    assert ledger.outstanding(sale.id) == Decimal("100.000")
    assert ledger.reversed_total(sale.id) == 0
    assert not ledger.is_reversed(sale.id)

    ledger.reverse(
        sale.id,
        idempotency_key="rev-part",
        reason="partial",
        postings=[credit("cash", "30.000"), debit("merchant.payable", "30.000")],
    )
    assert ledger.outstanding(sale.id) == Decimal("70.000")
    assert ledger.reversed_total(sale.id) == Decimal("30.000")


def test_foreign_account_on_a_stored_reversal_is_detected(
    ledger: Ledger, store: InMemoryLedgerStore
) -> None:
    """Defence in depth: a reversal that bypassed validation is not trusted."""
    sale = _sale(ledger)
    rogue = JournalTransaction(
        id=uuid.uuid4(),
        sequence=store.next_sequence(),
        currency="JOD",
        reference="reversal:SALE-sale-1",
        idempotency_key="rogue-reversal",
        postings=(credit("psp.clearance", "10.000"), debit("cash", "10.000")),
        occurred_at=T1,
        recorded_at=T1,
        reversal_of=sale.id,
        reason="rogue",
    )
    store.append(rogue)

    with pytest.raises(LedgerIntegrityError):
        ledger.reverse(sale.id, idempotency_key="rev-1", reason="refund")
