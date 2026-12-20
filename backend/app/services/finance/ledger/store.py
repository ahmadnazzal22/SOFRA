"""Append-only storage contract for the ledger kernel.

The protocol is the only thing the kernel needs from persistence. The in-memory
implementation exists so the invariants can be tested without a database; the
SQL implementation is described in ``docs/finance/ledger-schema.md`` and is not
written yet.

Neither implementation exposes update or delete: a posted transaction is final,
and a correction is a new reversal transaction.
"""

from __future__ import annotations

import uuid
from typing import Protocol, runtime_checkable

from app.services.finance.ledger.audit import LedgerAuditEvent
from app.services.finance.ledger.entries import JournalTransaction
from app.services.finance.ledger.errors import (
    DuplicateSequence,
    DuplicateTransactionId,
    IdempotencyConflict,
)


@runtime_checkable
class LedgerStore(Protocol):
    """Minimal append-only persistence surface."""

    def next_sequence(self) -> int:
        """Return the sequence number the next transaction will occupy."""

    def append(self, transaction: JournalTransaction) -> None:
        """Persist a transaction, or raise if it duplicates an existing one."""

    def get(self, transaction_id: uuid.UUID) -> JournalTransaction | None:
        """Return one transaction by id, if present."""

    def find_by_idempotency_key(self, key: str) -> JournalTransaction | None:
        """Return the transaction already recorded for this key, if any."""

    def transactions(self) -> tuple[JournalTransaction, ...]:
        """Return every transaction in append order."""

    def transactions_reversing(
        self, transaction_id: uuid.UUID
    ) -> tuple[JournalTransaction, ...]:
        """Return the reversal transactions that point at this transaction."""

    def next_audit_sequence(self) -> int:
        """Return the sequence number the next audit event will occupy."""

    def append_audit(self, event: LedgerAuditEvent) -> None:
        """Persist an audit event."""

    def audit_events(self) -> tuple[LedgerAuditEvent, ...]:
        """Return every audit event in append order."""


class InMemoryLedgerStore:
    """Reference implementation of :class:`LedgerStore` for tests and tooling.

    It enforces the same uniqueness rules the SQL schema will: one row per
    transaction id, one row per idempotency key, and a strictly increasing
    sequence. There is intentionally no method that mutates or removes a stored
    transaction.
    """

    __slots__ = ("_transactions", "_by_id", "_by_key", "_audit")

    def __init__(self) -> None:
        self._transactions: list[JournalTransaction] = []
        self._by_id: dict[uuid.UUID, JournalTransaction] = {}
        self._by_key: dict[str, JournalTransaction] = {}
        self._audit: list[LedgerAuditEvent] = []

    def next_sequence(self) -> int:
        return len(self._transactions) + 1

    def append(self, transaction: JournalTransaction) -> None:
        if transaction.id in self._by_id:
            raise DuplicateTransactionId(
                f"Transaction {transaction.id} was already appended."
            )
        existing = self._by_key.get(transaction.idempotency_key)
        if existing is not None:
            raise IdempotencyConflict(
                f"Idempotency key {transaction.idempotency_key!r} is already "
                f"bound to transaction {existing.id}."
            )
        expected = len(self._transactions) + 1
        if transaction.sequence != expected:
            raise DuplicateSequence(
                f"Expected sequence {expected}, got {transaction.sequence}; "
                "the ledger is append-only."
            )
        self._transactions.append(transaction)
        self._by_id[transaction.id] = transaction
        self._by_key[transaction.idempotency_key] = transaction

    def get(self, transaction_id: uuid.UUID) -> JournalTransaction | None:
        return self._by_id.get(transaction_id)

    def find_by_idempotency_key(self, key: str) -> JournalTransaction | None:
        return self._by_key.get(key)

    def transactions(self) -> tuple[JournalTransaction, ...]:
        return tuple(self._transactions)

    def transactions_reversing(
        self, transaction_id: uuid.UUID
    ) -> tuple[JournalTransaction, ...]:
        return tuple(
            item
            for item in self._transactions
            if item.reversal_of == transaction_id
        )

    def next_audit_sequence(self) -> int:
        return len(self._audit) + 1

    def append_audit(self, event: LedgerAuditEvent) -> None:
        if event.sequence != len(self._audit) + 1:
            raise DuplicateSequence(
                f"Expected audit sequence {len(self._audit) + 1}, "
                f"got {event.sequence}; the audit log is append-only."
            )
        self._audit.append(event)

    def audit_events(self) -> tuple[LedgerAuditEvent, ...]:
        return tuple(self._audit)

    def __len__(self) -> int:
        return len(self._transactions)
