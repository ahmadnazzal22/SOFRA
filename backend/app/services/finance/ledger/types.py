"""Accounting primitives for the ledger kernel.

Each enum carries accounting meaning only. Nothing here knows about orders,
promotions, loyalty, delivery pricing or any other business feature.
"""

from __future__ import annotations

from enum import Enum


class EntrySide(str, Enum):
    """The side of a journal entry an amount is recorded on."""

    DEBIT = "debit"
    CREDIT = "credit"

    @property
    def opposite(self) -> "EntrySide":
        """The side that cancels this one.

        A reversal records the same magnitude on the opposite side, which is
        what makes a reversed transaction net to zero without editing it.
        """
        if self is EntrySide.DEBIT:
            return EntrySide.CREDIT
        return EntrySide.DEBIT


class AccountType(str, Enum):
    """The five fundamental account types of double-entry bookkeeping."""

    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    REVENUE = "revenue"
    EXPENSE = "expense"

    @property
    def normal_side(self) -> EntrySide:
        """Side on which a positive balance for this type is reported.

        Assets and expenses increase with debits; liabilities, equity and
        revenue increase with credits. Reporting a balance "in its normal side"
        is what makes a payable read as a positive amount owed.
        """
        if self in (AccountType.ASSET, AccountType.EXPENSE):
            return EntrySide.DEBIT
        return EntrySide.CREDIT
