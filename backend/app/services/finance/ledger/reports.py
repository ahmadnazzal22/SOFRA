"""Reporting views over the ledger: balances, trial balance and statements.

These are pure read models computed from the append-only entries. They never
write, and a trial balance that does not net to zero raises
:class:`LedgerIntegrityError` rather than reporting figures it cannot prove.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.services.finance.ledger.types import EntrySide


@dataclass(frozen=True, slots=True)
class TrialBalanceRow:
    """Totals for one account, presented in raw debit/credit columns."""

    account_code: str
    account_name: str
    debit: Decimal
    credit: Decimal

    @property
    def net(self) -> Decimal:
        """Debit-positive net movement for the account."""
        return self.debit - self.credit


@dataclass(frozen=True, slots=True)
class TrialBalance:
    """Every account that moved, with column totals that must agree."""

    currency: str
    rows: tuple[TrialBalanceRow, ...]
    total_debit: Decimal
    total_credit: Decimal
    as_of: datetime | None = None

    @property
    def difference(self) -> Decimal:
        return self.total_debit - self.total_credit

    @property
    def is_balanced(self) -> bool:
        return self.difference == 0


@dataclass(frozen=True, slots=True)
class StatementLine:
    """One movement on an account statement, with a running balance."""

    sequence: int
    transaction_id: uuid.UUID
    occurred_at: datetime
    reference: str
    side: EntrySide
    amount: Decimal
    running_balance: Decimal
