"""Ledger kernel: append-only, idempotent, double-entry, Decimal-only.

Public surface:

>>> from app.services.finance.ledger import Ledger, Account, AccountType, debit
>>> from app.services.finance.ledger.chart import *  # noqa: F403

The kernel is a library. It has no routes, no permissions, no database session
and no dependency on orders, promotions, loyalty or delivery pricing. Money
arithmetic comes from the shared foundation :mod:`app.services.money`.
"""

from __future__ import annotations

from app.services.finance.ledger.accounts import Account, ChartOfAccounts
from app.services.finance.ledger.audit import (
    AUDIT_ACTION_POSTED,
    AUDIT_ACTION_REVERSED,
    AUDIT_ACTIONS,
    LedgerAuditEvent,
)
from app.services.finance.ledger.entries import (
    JournalTransaction,
    Posting,
    credit,
    debit,
)
from app.services.finance.ledger.errors import (
    AccountCurrencyMismatch,
    AlreadyReversed,
    DuplicateAccount,
    DuplicateSequence,
    DuplicateTransactionId,
    EmptyJournal,
    IdempotencyConflict,
    ImmutableRecord,
    InvalidAccountCode,
    InvalidEntrySide,
    InvalidMetadata,
    LedgerError,
    LedgerIntegrityError,
    MissingIdempotencyKey,
    NaiveTimestamp,
    NonPositivePosting,
    OverReversal,
    ReversalDirectionError,
    ReversalOfReversal,
    TransactionNotFound,
    UnbalancedJournal,
    UnknownAccount,
)
from app.services.finance.ledger.frozen import freeze_metadata
from app.services.finance.ledger.reports import (
    StatementLine,
    TrialBalance,
    TrialBalanceRow,
)
from app.services.finance.ledger.service import Ledger
from app.services.finance.ledger.store import InMemoryLedgerStore, LedgerStore
from app.services.finance.ledger.types import AccountType, EntrySide

__all__ = [
    "AUDIT_ACTIONS",
    "AUDIT_ACTION_POSTED",
    "AUDIT_ACTION_REVERSED",
    "Account",
    "AccountCurrencyMismatch",
    "AccountType",
    "AlreadyReversed",
    "ChartOfAccounts",
    "DuplicateAccount",
    "DuplicateSequence",
    "DuplicateTransactionId",
    "EmptyJournal",
    "EntrySide",
    "IdempotencyConflict",
    "ImmutableRecord",
    "InMemoryLedgerStore",
    "InvalidAccountCode",
    "InvalidEntrySide",
    "InvalidMetadata",
    "JournalTransaction",
    "Ledger",
    "LedgerAuditEvent",
    "LedgerError",
    "LedgerIntegrityError",
    "LedgerStore",
    "MissingIdempotencyKey",
    "NaiveTimestamp",
    "NonPositivePosting",
    "OverReversal",
    "Posting",
    "ReversalDirectionError",
    "ReversalOfReversal",
    "StatementLine",
    "TransactionNotFound",
    "TrialBalance",
    "TrialBalanceRow",
    "UnbalancedJournal",
    "UnknownAccount",
    "credit",
    "debit",
    "freeze_metadata",
]
