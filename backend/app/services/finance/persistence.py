"""SQL persistence for the existing append-only ledger kernel.

The kernel is unchanged: this module only implements its ``LedgerStore``
protocol on top of SQLAlchemy. Balances are never cached here; they are derived
from the stored lines. All calls share the caller's ``Session`` so a business
event and its journal commit atomically.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.finance import (
    FinanceChartAccount,
    FinanceJournalEntry,
    FinanceJournalLine,
    FinanceLedgerAudit,
)
from app.services.finance.ledger.accounts import Account, ChartOfAccounts
from app.services.finance.ledger.audit import (
    AUDIT_ACTION_POSTED,
    AUDIT_ACTION_REVERSED,
    LedgerAuditEvent,
)
from app.services.finance.ledger.entries import JournalTransaction, Posting
from app.services.finance.ledger.errors import DuplicateSequence
from app.services.finance.ledger.types import AccountType, EntrySide


def _aware(value: datetime) -> datetime:
    """SQLite strips timezone information; restore UTC without altering instant."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class SqlLedgerStore:
    """LedgerStore backed by the finance tables in the caller's transaction."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # -- chart ------------------------------------------------------------
    def chart(self) -> ChartOfAccounts:
        rows = self._session.scalars(
            select(FinanceChartAccount).where(FinanceChartAccount.is_active.is_(True))
        )
        return ChartOfAccounts.from_accounts(
            Account(
                code=row.code,
                name=row.name,
                account_type=AccountType(row.account_type),
                currency=row.currency,
            )
            for row in rows
        )

    # -- journal ----------------------------------------------------------
    def next_sequence(self) -> int:
        value = self._session.scalar(
            select(func.coalesce(func.max(FinanceJournalEntry.sequence), 0) + 1)
        )
        return int(value or 1)

    def append(self, transaction: JournalTransaction) -> None:
        existing_id = self._session.get(FinanceJournalEntry, transaction.id)
        if existing_id is not None:
            return  # idempotent replay within the same session
        self._session.add(
            FinanceJournalEntry(
                id=transaction.id,
                sequence=transaction.sequence,
                reference=transaction.reference,
                currency=transaction.currency,
                idempotency_key=transaction.idempotency_key,
                fingerprint=_fingerprint(transaction),
                occurred_at=transaction.occurred_at,
                recorded_at=transaction.recorded_at,
                actor=transaction.metadata.get("actor", "system"),
                source_type=transaction.metadata.get("source_type", "manual"),
                source_id=transaction.metadata.get("source_id") or None,
                reason=transaction.reason,
                reversal_of=transaction.reversal_of,
                metadata_json=dict(transaction.metadata),
            )
        )
        for number, posting in enumerate(transaction.postings, start=1):
            self._session.add(
                FinanceJournalLine(
                    id=uuid.uuid4(),
                    transaction_id=transaction.id,
                    line_number=number,
                    account_code=posting.account_code,
                    side=posting.side.value,
                    amount=posting.amount,
                    memo=posting.memo,
                )
            )
        self._session.flush()

    def get(self, transaction_id: uuid.UUID) -> JournalTransaction | None:
        row = self._session.get(FinanceJournalEntry, transaction_id)
        if row is None:
            return None
        return self._to_transaction(row)

    def find_by_idempotency_key(self, key: str) -> JournalTransaction | None:
        row = self._session.scalar(
            select(FinanceJournalEntry).where(
                FinanceJournalEntry.idempotency_key == key
            )
        )
        return self._to_transaction(row) if row is not None else None

    def transactions(self) -> tuple[JournalTransaction, ...]:
        # Materialize before mapping: _to_transaction issues a nested query on
        # the same session, and consuming the outer cursor lazily resets it on
        # single-connection (e.g. SQLite) engines.
        rows = list(
            self._session.scalars(
                select(FinanceJournalEntry).order_by(FinanceJournalEntry.sequence)
            )
        )
        return tuple(self._to_transaction(row) for row in rows)

    def transactions_reversing(
        self, transaction_id: uuid.UUID
    ) -> tuple[JournalTransaction, ...]:
        rows = list(
            self._session.scalars(
                select(FinanceJournalEntry)
                .where(FinanceJournalEntry.reversal_of == transaction_id)
                .order_by(FinanceJournalEntry.sequence)
            )
        )
        return tuple(self._to_transaction(row) for row in rows)

    # -- audit ------------------------------------------------------------
    def next_audit_sequence(self) -> int:
        value = self._session.scalar(
            select(func.coalesce(func.max(FinanceLedgerAudit.sequence), 0) + 1)
        )
        return int(value or 1)

    def append_audit(self, event: LedgerAuditEvent) -> None:
        if event.action not in {AUDIT_ACTION_POSTED, AUDIT_ACTION_REVERSED}:
            raise DuplicateSequence(f"Unknown audit action {event.action!r}.")
        self._session.add(
            FinanceLedgerAudit(
                sequence=event.sequence,
                action=(
                    "POSTED" if event.action == AUDIT_ACTION_POSTED else "REVERSED"
                ),
                transaction_id=event.transaction_id,
                actor=event.actor,
                occurred_at=event.occurred_at,
                detail_json=dict(event.detail),
            )
        )
        self._session.flush()

    def audit_events(self) -> tuple[LedgerAuditEvent, ...]:
        rows = self._session.scalars(
            select(FinanceLedgerAudit).order_by(FinanceLedgerAudit.sequence)
        )
        result: list[LedgerAuditEvent] = []
        for row in rows:
            action = (
                AUDIT_ACTION_POSTED if row.action == "POSTED" else AUDIT_ACTION_REVERSED
            )
            result.append(
                LedgerAuditEvent(
                    sequence=row.sequence,
                    action=action,
                    transaction_id=row.transaction_id,
                    actor=row.actor,
                    occurred_at=_aware(row.occurred_at),
                    detail={k: str(v) for k, v in row.detail_json.items()},
                )
            )
        return tuple(result)

    # -- mapping ----------------------------------------------------------
    def _to_transaction(self, row: FinanceJournalEntry) -> JournalTransaction:
        lines = list(
            self._session.scalars(
                select(FinanceJournalLine)
                .where(FinanceJournalLine.transaction_id == row.id)
                .order_by(FinanceJournalLine.line_number)
            )
        )
        postings = tuple(
            Posting(
                account_code=line.account_code,
                side=EntrySide(line.side),
                amount=line.amount,
                memo=line.memo,
            )
            for line in lines
        )
        return JournalTransaction(
            id=row.id,
            sequence=row.sequence,
            currency=row.currency,
            reference=row.reference,
            idempotency_key=row.idempotency_key,
            postings=postings,
            occurred_at=_aware(row.occurred_at),
            recorded_at=_aware(row.recorded_at),
            metadata={k: str(v) for k, v in row.metadata_json.items()},
            reversal_of=row.reversal_of,
            reason=row.reason,
        )


def _fingerprint(transaction: JournalTransaction) -> str:
    """Stable representation for idempotency conflict detection."""
    import hashlib

    payload = "\n".join(
        [
            transaction.reference,
            transaction.currency,
            "|".join(
                f"{p.account_code}:{p.side.value}:{p.amount}"
                for p in transaction.postings
            ),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
