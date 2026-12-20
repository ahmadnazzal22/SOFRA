"""The ledger kernel service.

Responsibilities:

* validate that a journal is balanced and every account exists;
* bind each posting to a permanent idempotency key so a retry cannot double-book;
* append the transaction and an audit event, never editing what is stored;
* cancel a transaction with a linked reversal, fully or partially, capped at what
  remains open.

It knows nothing about orders, promotions, loyalty, delivery pricing or checkout.
Callers pass already-computed amounts; the kernel records and proves them.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from decimal import Decimal
from types import MappingProxyType

from app.services.finance.ledger.accounts import ChartOfAccounts
from app.services.finance.ledger.audit import (
    AUDIT_ACTION_POSTED,
    AUDIT_ACTION_REVERSED,
    LedgerAuditEvent,
)
from app.services.finance.ledger.entries import (
    MAX_IDEMPOTENCY_KEY,
    MAX_REASON,
    JournalTransaction,
    Posting,
)
from app.services.finance.ledger.errors import (
    AccountCurrencyMismatch,
    AlreadyReversed,
    IdempotencyConflict,
    LedgerError,
    LedgerIntegrityError,
    OverReversal,
    ReversalDirectionError,
    ReversalOfReversal,
    TransactionNotFound,
)
from app.services.finance.ledger.reports import (
    StatementLine,
    TrialBalance,
    TrialBalanceRow,
)
from app.services.finance.ledger.store import InMemoryLedgerStore, LedgerStore
from app.services.finance.ledger.types import EntrySide
from app.services.money import (
    DEFAULT_CURRENCY,
    quantize_money,
    to_minor_units,
    zero_money,
)

MAX_REFERENCE = 128
REVERSAL_PREFIX = "reversal:"


def _text(value: object, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise LedgerError(f"{label} must be a string.")
    text = value.strip()
    if not text:
        raise LedgerError(f"{label} must not be blank.")
    if len(text) > limit:
        raise LedgerError(f"{label} must be at most {limit} characters.")
    return text


def _reversal_reference(reference: str) -> str:
    """Deterministic reversal reference, truncated to the reference limit."""
    return f"{REVERSAL_PREFIX}{reference}"[:MAX_REFERENCE]


class Ledger:
    """Append-only double-entry ledger.

    ``actor`` is recorded on every audit event; pass the authenticated principal
    once the API layer is wired. Until then the kernel is a library, and callers
    construct it explicitly.
    """

    def __init__(
        self,
        *,
        chart: ChartOfAccounts,
        store: LedgerStore | None = None,
        actor: str = "system",
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(chart, ChartOfAccounts):
            raise LedgerError("chart must be a ChartOfAccounts.")
        self._chart = chart
        # Explicit None check: an empty store is falsy because it defines
        # ``__len__``, and replacing it would silently detach the caller's store.
        self._store: LedgerStore = (
            store if store is not None else InMemoryLedgerStore()
        )
        self._actor = _text(actor, "actor", 120)
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------------ reads

    @property
    def chart(self) -> ChartOfAccounts:
        return self._chart

    @property
    def store(self) -> LedgerStore:
        return self._store

    def transactions(self) -> tuple[JournalTransaction, ...]:
        return self._store.transactions()

    def audit_trail(self) -> tuple[LedgerAuditEvent, ...]:
        return self._store.audit_events()

    def get(self, transaction_id: uuid.UUID) -> JournalTransaction:
        transaction = self._store.get(transaction_id)
        if transaction is None:
            raise TransactionNotFound(transaction_id)
        return transaction

    # ------------------------------------------------------------------ write

    def post(
        self,
        *,
        reference: str,
        postings: Sequence[Posting],
        idempotency_key: str,
        currency: str = DEFAULT_CURRENCY,
        occurred_at: datetime | None = None,
        metadata: dict[str, str] | None = None,
    ) -> JournalTransaction:
        """Record a balanced journal transaction exactly once.

        Retrying with the same idempotency key and the same payload returns the
        transaction already stored. Reusing a key for a different payload raises
        :class:`IdempotencyConflict` — the key is permanently bound to the first
        accepted intent, so a caller cannot silently rewrite history.
        """
        now = self._clock()
        transaction = JournalTransaction(
            id=uuid.uuid4(),
            sequence=self._store.next_sequence(),
            currency=currency,
            reference=reference,
            idempotency_key=idempotency_key,
            postings=tuple(postings),
            occurred_at=occurred_at or now,
            recorded_at=now,
            metadata=metadata or MappingProxyType({}),
        )

        existing = self._store.find_by_idempotency_key(
            transaction.idempotency_key
        )
        if existing is not None:
            if self._fingerprint(existing) != self._fingerprint(transaction):
                raise IdempotencyConflict(
                    f"Idempotency key {transaction.idempotency_key!r} is bound "
                    f"to a different payload (transaction {existing.id})."
                )
            return existing

        self._assert_chart(transaction)
        self._store.append(transaction)
        self._record_audit(
            AUDIT_ACTION_POSTED,
            transaction,
            {
                "reference": transaction.reference,
                "total": str(transaction.total_debit),
                "lines": str(transaction.line_count),
            },
        )
        return transaction

    def reverse(
        self,
        transaction_id: uuid.UUID,
        *,
        idempotency_key: str,
        reason: str,
        occurred_at: datetime | None = None,
        postings: Sequence[Posting] | None = None,
    ) -> JournalTransaction:
        """Cancel a transaction with a linked mirror transaction.

        ``postings=None`` reverses whatever is still open. An explicit posting
        list reverses part of it: each line must mirror an original line (same
        account, opposite side) and must not exceed that account's open amount.

        A reversal cannot be reversed, and the original is never modified — its
        cancelled state is derived from the reversal records that point at it.
        """
        original = self.get(transaction_id)
        if original.reversal_of is not None:
            raise ReversalOfReversal(
                f"Transaction {transaction_id} is a reversal and cannot be "
                "reversed; post a new transaction against the original instead."
            )
        reason_text = _text(reason, "reason", MAX_REASON)
        key = _text(idempotency_key, "idempotency_key", MAX_IDEMPOTENCY_KEY)

        explicit: tuple[Posting, ...] | None = None
        if postings is not None:
            explicit = tuple(postings)
            for posting in explicit:
                if not isinstance(posting, Posting):
                    raise LedgerError("postings must contain Posting objects.")

        existing = self._store.find_by_idempotency_key(key)
        if existing is not None:
            if existing.reversal_of != original.id:
                raise IdempotencyConflict(
                    f"Idempotency key {key!r} is bound to a different "
                    f"transaction ({existing.id})."
                )
            if existing.reason != reason_text:
                raise IdempotencyConflict(
                    f"Idempotency key {key!r} is bound to a different reason."
                )
            if explicit is not None and self._signature(
                existing.postings
            ) != self._signature(explicit):
                raise IdempotencyConflict(
                    f"Idempotency key {key!r} is bound to a different reversal "
                    "payload."
                )
            return existing

        remaining = self._remaining_map(original)
        if explicit is None:
            if not remaining:
                raise AlreadyReversed(
                    f"Transaction {original.id} has nothing left to reverse."
                )
            candidate = tuple(
                Posting(
                    account_code,
                    side.opposite,
                    amount,
                    memo=f"reversal of {original.reference}"[:200],
                )
                for (account_code, side), amount in sorted(
                    remaining.items(),
                    key=lambda item: (item[0][0], item[0][1].value),
                )
            )
        else:
            for posting in explicit:
                key_side = (posting.account_code, posting.side.opposite)
                if key_side not in remaining:
                    raise ReversalDirectionError(
                        f"{posting.account_code} {posting.side.value} does not "
                        "mirror any open posting on the original transaction."
                    )
                if posting.amount > remaining[key_side]:
                    raise OverReversal(
                        f"Reversal of {posting.amount} exceeds the open "
                        f"{remaining[key_side]} on "
                        f"{posting.account_code} {posting.side.opposite.value}."
                    )
            candidate = explicit

        now = self._clock()
        transaction = JournalTransaction(
            id=uuid.uuid4(),
            sequence=self._store.next_sequence(),
            currency=original.currency,
            reference=_reversal_reference(original.reference),
            idempotency_key=key,
            postings=candidate,
            occurred_at=occurred_at or now,
            recorded_at=now,
            reversal_of=original.id,
            reason=reason_text,
            metadata={
                "actor": str(original.metadata.get("actor", self._actor)),
                "source_type": "reversal",
                "source_id": str(original.id),
                "original_reference": original.reference,
            },
        )
        self._assert_chart(transaction)
        self._store.append(transaction)
        self._record_audit(
            AUDIT_ACTION_REVERSED,
            transaction,
            {
                "original_id": str(original.id),
                "original_reference": original.reference,
                "reason": reason_text,
                "total": str(transaction.total_debit),
            },
        )
        return transaction

    # --------------------------------------------------------------- balances

    def raw_balance(
        self, account_code: str, *, as_of: datetime | None = None
    ) -> Decimal:
        """Debit-positive balance: debits minus credits."""
        account = self._chart.get(account_code)
        total = zero_money(account.currency)
        for _, posting in self._movements(account_code, as_of):
            total += posting.signed_amount
        return quantize_money(total, account.currency)

    def balance(
        self, account_code: str, *, as_of: datetime | None = None
    ) -> Decimal:
        """Balance expressed on the account's normal side.

        An asset reads positive when it holds value; a payable reads positive
        when money is owed. This is the figure a report should show.
        """
        account = self._chart.get(account_code)
        raw = self.raw_balance(account_code, as_of=as_of)
        if account.normal_side is EntrySide.DEBIT:
            return raw
        return quantize_money(-raw, account.currency)

    def trial_balance(self, *, as_of: datetime | None = None) -> TrialBalance:
        """All accounts that moved, with totals that must agree exactly."""
        currency = DEFAULT_CURRENCY
        seen: set[str] = set()
        debits: dict[str, Decimal] = {}
        credits: dict[str, Decimal] = {}
        for transaction in self._transactions(as_of):
            currency = transaction.currency
            for posting in transaction.postings:
                seen.add(posting.account_code)
                if posting.side is EntrySide.DEBIT:
                    debits[posting.account_code] = (
                        debits.get(posting.account_code, zero_money(currency))
                        + posting.amount
                    )
                else:
                    credits[posting.account_code] = (
                        credits.get(posting.account_code, zero_money(currency))
                        + posting.amount
                    )
        rows: list[TrialBalanceRow] = []
        for code in sorted(seen):
            account = self._chart.find(code)
            rows.append(
                TrialBalanceRow(
                    account_code=code,
                    account_name=account.name if account else code,
                    debit=debits.get(code, zero_money(currency)),
                    credit=credits.get(code, zero_money(currency)),
                )
            )
        total_debit = sum((row.debit for row in rows), start=Decimal(0))
        total_credit = sum((row.credit for row in rows), start=Decimal(0))
        if total_debit != total_credit:
            raise LedgerIntegrityError(
                f"Trial balance does not net to zero: debits {total_debit} != "
                f"credits {total_credit}."
            )
        return TrialBalance(
            currency=currency,
            rows=tuple(rows),
            total_debit=total_debit,
            total_credit=total_credit,
            as_of=as_of,
        )

    def statement(
        self, account_code: str, *, as_of: datetime | None = None
    ) -> tuple[StatementLine, ...]:
        """Ordered movements on one account with a running debit-positive balance."""
        self._chart.get(account_code)
        running = zero_money()
        lines: list[StatementLine] = []
        for transaction, posting in self._movements(account_code, as_of):
            running += posting.signed_amount
            lines.append(
                StatementLine(
                    sequence=transaction.sequence,
                    transaction_id=transaction.id,
                    occurred_at=transaction.occurred_at,
                    reference=transaction.reference,
                    side=posting.side,
                    amount=posting.amount,
                    running_balance=running,
                )
            )
        return tuple(lines)

    def reversed_total(self, transaction_id: uuid.UUID) -> Decimal:
        """How much of a transaction has already been reversed."""
        original = self.get(transaction_id)
        total = zero_money(original.currency)
        for reversal in self._store.transactions_reversing(original.id):
            total += sum(
                (
                    item.amount
                    for item in reversal.postings
                    if item.side is EntrySide.DEBIT
                ),
                start=Decimal(0),
            )
        return quantize_money(total, original.currency)

    def outstanding(self, transaction_id: uuid.UUID) -> Decimal:
        """How much of a transaction remains open."""
        original = self.get(transaction_id)
        remaining = original.total_debit - self.reversed_total(transaction_id)
        return quantize_money(remaining, original.currency)

    def is_reversed(self, transaction_id: uuid.UUID) -> bool:
        """True when nothing remains open on the transaction."""
        return self.outstanding(transaction_id) == 0

    # --------------------------------------------------------------- internal

    def _transactions(
        self, as_of: datetime | None
    ) -> tuple[JournalTransaction, ...]:
        items = self._store.transactions()
        if as_of is None:
            return items
        if as_of.tzinfo is None or as_of.utcoffset() is None:
            raise LedgerError("as_of must be timezone-aware.")
        return tuple(item for item in items if item.occurred_at <= as_of)

    def _movements(
        self, account_code: str, as_of: datetime | None
    ) -> list[tuple[JournalTransaction, Posting]]:
        code = self._chart.get(account_code).code
        moves: list[tuple[JournalTransaction, Posting]] = []
        for transaction in self._transactions(as_of):
            for posting in transaction.postings:
                if posting.account_code == code:
                    moves.append((transaction, posting))
        return moves

    def _assert_chart(self, transaction: JournalTransaction) -> None:
        for posting in transaction.postings:
            account = self._chart.get(posting.account_code)
            if account.currency != transaction.currency:
                raise AccountCurrencyMismatch(
                    f"Account {account.code} is in {account.currency} but the "
                    f"journal is in {transaction.currency}."
                )

    def _record_audit(
        self,
        action: str,
        transaction: JournalTransaction,
        detail: dict[str, str],
    ) -> None:
        self._store.append_audit(
            LedgerAuditEvent(
                sequence=self._store.next_audit_sequence(),
                action=action,
                transaction_id=transaction.id,
                actor=self._actor,
                occurred_at=transaction.recorded_at,
                detail=detail,
            )
        )

    def _remaining_map(
        self, original: JournalTransaction
    ) -> dict[tuple[str, EntrySide], Decimal]:
        """Open amount per (account, original side) after existing reversals."""
        totals: dict[tuple[str, EntrySide], Decimal] = {}
        for posting in original.postings:
            key = (posting.account_code, posting.side)
            totals[key] = (
                totals.get(key, zero_money(original.currency)) + posting.amount
            )
        for reversal in self._store.transactions_reversing(original.id):
            for posting in reversal.postings:
                key = (posting.account_code, posting.side.opposite)
                if key not in totals:
                    raise LedgerIntegrityError(
                        f"Reversal {reversal.id} touches {posting.account_code} "
                        "which is not on the original transaction."
                    )
                totals[key] -= posting.amount
        remaining: dict[tuple[str, EntrySide], Decimal] = {}
        for key, amount in totals.items():
            if amount < 0:
                raise LedgerIntegrityError(
                    f"Reversals exceed the original amount on {key[0]} "
                    f"{key[1].value}."
                )
            if amount > 0:
                remaining[key] = amount
        return remaining

    def _fingerprint(self, transaction: JournalTransaction) -> tuple[object, ...]:
        """Intent identity for idempotency, independent of id and clock."""
        lines = tuple(
            sorted(
                (
                    posting.account_code,
                    posting.side.value,
                    to_minor_units(posting.amount, transaction.currency),
                    posting.memo or "",
                )
                for posting in transaction.postings
            )
        )
        return (
            transaction.currency,
            transaction.reference,
            lines,
            tuple(sorted(transaction.metadata.items())),
            str(transaction.reversal_of or ""),
            transaction.reason or "",
        )

    @staticmethod
    def _signature(
        postings: Sequence[Posting],
    ) -> tuple[tuple[str, str, object, str], ...]:
        return tuple(
            sorted(
                (
                    posting.account_code,
                    posting.side.value,
                    posting.amount,
                    posting.memo or "",
                )
                for posting in postings
            )
        )


__all__ = ["Ledger"]
