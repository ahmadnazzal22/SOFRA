"""The ledger must inherit the shared monetary foundation exactly."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.services import money as shared_money
from app.services.finance.ledger import (
    EntrySide,
    JournalTransaction,
    Ledger,
    NonPositivePosting,
    Posting,
    credit,
    debit,
)
from app.services.finance.ledger import entries as entries_module
from app.services.money import MoneyError

NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)


def _transaction(postings, *, currency: str = "JOD") -> JournalTransaction:
    return JournalTransaction(
        id=uuid.uuid4(),
        sequence=1,
        currency=currency,
        reference="T-1",
        idempotency_key="k-1",
        postings=tuple(postings),
        occurred_at=NOW,
        recorded_at=NOW,
    )


def test_kernel_reuses_the_shared_money_module() -> None:
    """money.py is the single monetary foundation, not a copy of it."""
    assert entries_module.to_minor_units is shared_money.to_minor_units
    assert entries_module.decimal_value is shared_money.decimal_value


def test_float_amount_is_refused() -> None:
    with pytest.raises(MoneyError, match="float"):
        Posting("cash", EntrySide.DEBIT, 1.5)  # type: ignore[arg-type]


def test_boolean_amount_is_refused() -> None:
    with pytest.raises(MoneyError, match="boolean"):
        Posting("cash", EntrySide.DEBIT, True)  # type: ignore[arg-type]


def test_numeric_string_is_accepted() -> None:
    posting = Posting("cash", EntrySide.DEBIT, "12.345")
    assert posting.amount == Decimal("12.345")


def test_zero_amount_is_refused() -> None:
    with pytest.raises(NonPositivePosting):
        Posting("cash", EntrySide.DEBIT, "0.000")


def test_negative_amount_is_refused() -> None:
    with pytest.raises(NonPositivePosting):
        Posting("cash", EntrySide.DEBIT, "-1.000")


def test_sub_minor_unit_precision_is_refused_not_rounded() -> None:
    with pytest.raises(MoneyError, match="precision"):
        _transaction([debit("cash", "0.0001"), credit("merchant.payable", "0.0001")])


def test_exact_minor_unit_amount_is_accepted() -> None:
    transaction = _transaction(
        [debit("cash", "0.001"), credit("merchant.payable", "0.001")]
    )
    assert transaction.total_debit == Decimal("0.001")


def test_trailing_zeros_compare_exactly() -> None:
    transaction = _transaction(
        [debit("cash", "10.5"), credit("merchant.payable", "10.500")]
    )
    assert transaction.total_debit == transaction.total_credit == Decimal("10.5")


def test_unsupported_currency_is_refused(ledger: Ledger) -> None:
    with pytest.raises(MoneyError):
        ledger.post(
            reference="SALE-1",
            currency="USD",
            idempotency_key="sale-1",
            postings=[debit("cash", "10"), credit("merchant.payable", "10")],
        )


def test_sixty_thirds_precision_survives_summation() -> None:
    """Three-decimal JOD amounts can be summed without drift."""
    total = sum((Decimal("0.001") for _ in range(1000)), start=Decimal(0))
    assert total == Decimal("1.000")
