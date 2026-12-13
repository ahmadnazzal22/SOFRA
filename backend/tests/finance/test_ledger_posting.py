"""Posting rules: balanced, chart-bound, and explicitly rejected otherwise."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services.finance.ledger import (
    Account,
    AccountType,
    ChartOfAccounts,
    DuplicateAccount,
    EmptyJournal,
    EntrySide,
    InvalidAccountCode,
    JournalTransaction,
    Ledger,
    UnbalancedJournal,
    UnknownAccount,
    credit,
    debit,
)
from app.services.finance.ledger.accounts import validate_account_code

NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)


def _raw(postings):
    return JournalTransaction(
        id=uuid.uuid4(),
        sequence=1,
        currency="JOD",
        reference="T-1",
        idempotency_key="k-1",
        postings=tuple(postings),
        occurred_at=NOW,
        recorded_at=NOW,
    )


def test_balanced_journal_is_recorded(ledger: Ledger) -> None:
    transaction = ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", "100.000"), credit("merchant.payable", "100.000")],
    )
    assert transaction.sequence == 1
    assert transaction.line_count == 2
    assert transaction.total_debit == Decimal("100.000")
    assert transaction.total_credit == Decimal("100.000")
    assert not transaction.is_reversal


def test_unbalanced_journal_is_refused(ledger: Ledger) -> None:
    with pytest.raises(UnbalancedJournal):
        ledger.post(
            reference="SALE-1",
            idempotency_key="sale-1",
            postings=[debit("cash", "10.000"), credit("merchant.payable", "9.000")],
        )
    assert ledger.transactions() == ()


def test_single_line_journal_is_refused() -> None:
    with pytest.raises(EmptyJournal):
        _raw([debit("cash", "10.000")])


def test_multi_line_journal_is_accepted(ledger: Ledger) -> None:
    transaction = ledger.post(
        reference="SPLIT-1",
        idempotency_key="split-1",
        postings=[
            debit("cash", "60.000"),
            debit("psp.clearance", "40.000"),
            credit("merchant.payable", "100.000"),
        ],
    )
    assert transaction.line_count == 3
    assert transaction.total_debit == Decimal("100.000")


def test_unknown_account_is_refused(ledger: Ledger) -> None:
    with pytest.raises(UnknownAccount):
        ledger.post(
            reference="SALE-1",
            idempotency_key="sale-1",
            postings=[
                debit("nowhere.account", "10.000"),
                credit("merchant.payable", "10.000"),
            ],
        )
    assert ledger.transactions() == ()


def test_account_currency_must_match_the_journal(chart: ChartOfAccounts) -> None:
    """A JOD journal cannot post to a differently denominated account.

    Only JOD is enabled in the shared money module today, so this guard is
    exercised with a chart whose account was built for another currency by
    bypassing construction: the check is on the account's declared currency.
    """
    from app.services.finance.ledger.errors import AccountCurrencyMismatch as Error

    class ForeignAccount(Account):
        @property
        def currency(self) -> str:  # pragma: no cover - deliberate stub
            return "USD"

    account = ForeignAccount("cash", "Cash", AccountType.ASSET)
    ledger = Ledger(chart=chart.with_account(account), actor="test.actor")
    with pytest.raises(Error):
        ledger.post(
            reference="SALE-1",
            idempotency_key="sale-1",
            postings=[debit("cash", "10.000"), credit("merchant.payable", "10.000")],
        )


def test_metadata_is_recorded(ledger: Ledger) -> None:
    transaction = ledger.post(
        reference="SALE-1",
        idempotency_key="sale-1",
        postings=[debit("cash", "10.000"), credit("merchant.payable", "10.000")],
        metadata={"intent": "pi_123", "trace": "abc"},
    )
    assert transaction.metadata["intent"] == "pi_123"
    assert transaction.metadata["trace"] == "abc"


def test_reference_and_key_bounds(ledger: Ledger) -> None:
    with pytest.raises(Exception):
        ledger.post(
            reference="   ",
            idempotency_key="sale-1",
            postings=[debit("cash", "1.000"), credit("merchant.payable", "1.000")],
        )
    with pytest.raises(Exception):
        ledger.post(
            reference="SALE-1",
            idempotency_key="x" * 201,
            postings=[debit("cash", "1.000"), credit("merchant.payable", "1.000")],
        )


def test_account_code_rules() -> None:
    assert validate_account_code(" merchant.payable ") == "merchant.payable"
    assert validate_account_code("psp.clearance") == "psp.clearance"
    assert validate_account_code("CASH") == "cash"
    with pytest.raises(InvalidAccountCode):
        validate_account_code("has space")
    with pytest.raises(InvalidAccountCode):
        validate_account_code("1cash")
    with pytest.raises(InvalidAccountCode):
        validate_account_code("")


def test_chart_rejects_duplicate_codes() -> None:
    with pytest.raises(DuplicateAccount):
        ChartOfAccounts.from_accounts(
            [
                Account("cash", "Cash", AccountType.ASSET),
                Account("cash", "Cash again", AccountType.ASSET),
            ]
        )


def test_posting_side_accepts_its_string_form() -> None:
    posting = debit("cash", "1.000")
    assert posting.side is EntrySide.DEBIT
    assert credit("cash", "1.000").side is EntrySide.CREDIT
    assert posting.signed_amount == Decimal("1.000")
    assert credit("cash", "1.000").signed_amount == Decimal("-1.000")


def test_duplicate_lines_for_one_account_are_allowed(ledger: Ledger) -> None:
    transaction = ledger.post(
        reference="SALE-2",
        idempotency_key="sale-2",
        postings=[
            debit("cash", "5.000", "part one"),
            debit("cash", "5.000", "part two"),
            credit("merchant.payable", "10.000"),
        ],
    )
    assert transaction.line_count == 3
    assert ledger.raw_balance("cash") == Decimal("10.000")
