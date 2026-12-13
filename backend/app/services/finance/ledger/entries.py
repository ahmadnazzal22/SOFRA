"""Postings and journal transactions.

A :class:`Posting` is one line: an account, a side and a strictly positive
amount. A :class:`JournalTransaction` groups postings that must balance, carries
the idempotency key that makes posting retry-safe, and records whether it is a
reversal of an earlier transaction.

Both types are frozen and validate themselves on construction, so an invalid
journal cannot exist as an object at all — there is no "build then fix" path.
Amount precision is checked against the shared monetary foundation
(:mod:`app.services.money`): sub-minor-unit values are refused, never rounded.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from types import MappingProxyType

from app.services.finance.ledger.accounts import validate_account_code
from app.services.finance.ledger.errors import (
    EmptyJournal,
    InvalidEntrySide,
    LedgerError,
    MissingIdempotencyKey,
    NaiveTimestamp,
    NonPositivePosting,
    UnbalancedJournal,
)
from app.services.finance.ledger.frozen import freeze_metadata, freeze_tuple
from app.services.finance.ledger.types import EntrySide
from app.services.money import decimal_value, to_minor_units

MAX_REFERENCE = 128
MAX_IDEMPOTENCY_KEY = 200
MAX_MEMO = 200
MAX_REASON = 512


def _require_text(value: object, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise LedgerError(f"{label} must be a string.")
    text = value.strip()
    if not text:
        raise LedgerError(f"{label} must not be blank.")
    if len(text) > limit:
        raise LedgerError(f"{label} must be at most {limit} characters.")
    return text


def _require_aware(value: object, label: str) -> datetime:
    if not isinstance(value, datetime):
        raise LedgerError(f"{label} must be a datetime.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveTimestamp(label)
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class Posting:
    """One side of one account movement within a journal transaction."""

    account_code: str
    side: EntrySide
    amount: Decimal
    memo: str | None = None

    def __post_init__(self) -> None:
        code = validate_account_code(self.account_code)
        side = self.side
        if not isinstance(side, EntrySide):
            try:
                side = EntrySide(str(side).strip().lower())
            except ValueError as exc:
                raise InvalidEntrySide(
                    f"side must be 'debit' or 'credit', not {side!r}."
                ) from exc
        amount = decimal_value(self.amount, label=f"amount for {code}")
        if amount <= 0:
            raise NonPositivePosting(
                f"Posting amount for {code} must be positive, not {amount}."
            )
        memo: str | None
        if self.memo is None:
            memo = None
        else:
            if not isinstance(self.memo, str):
                raise LedgerError("memo must be a string or None.")
            memo = self.memo.strip() or None
            if memo is not None and len(memo) > MAX_MEMO:
                raise LedgerError(f"memo must be at most {MAX_MEMO} characters.")
        object.__setattr__(self, "account_code", code)
        object.__setattr__(self, "side", side)
        object.__setattr__(self, "amount", amount)
        object.__setattr__(self, "memo", memo)

    @property
    def signed_amount(self) -> Decimal:
        """Debit-positive view of the amount."""
        return self.amount if self.side is EntrySide.DEBIT else -self.amount

    def __repr__(self) -> str:
        return (
            f"Posting({self.account_code!r}, {self.side.value}, {self.amount})"
        )


def debit(
    account_code: str, amount: Decimal | int | str, memo: str | None = None
) -> Posting:
    """Convenience constructor for a debit posting."""
    return Posting(account_code, EntrySide.DEBIT, decimal_value(amount), memo)


def credit(
    account_code: str, amount: Decimal | int | str, memo: str | None = None
) -> Posting:
    """Convenience constructor for a credit posting."""
    return Posting(account_code, EntrySide.CREDIT, decimal_value(amount), memo)


@dataclass(frozen=True, slots=True)
class JournalTransaction:
    """A balanced, immutable journal transaction.

    ``sequence`` is the append-only ordering assigned by the store. ``reversal_of``
    links a reversal to the transaction it cancels; the original is never edited,
    which is why ``reason`` is mandatory on a reversal and forbidden otherwise.
    """

    id: uuid.UUID
    sequence: int
    currency: str
    reference: str
    idempotency_key: str
    postings: tuple[Posting, ...]
    occurred_at: datetime
    recorded_at: datetime
    metadata: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )
    reversal_of: uuid.UUID | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, uuid.UUID):
            raise LedgerError("Transaction id must be a uuid.UUID.")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int):
            raise LedgerError("Transaction sequence must be an integer.")
        if self.sequence < 1:
            raise LedgerError("Transaction sequence starts at 1.")

        from app.services.money import require_currency

        currency = require_currency(self.currency)
        reference = _require_text(self.reference, "reference", MAX_REFERENCE)
        if not isinstance(self.idempotency_key, str) or not (
            self.idempotency_key.strip()
        ):
            raise MissingIdempotencyKey(
                "Every posting needs a non-empty idempotency key."
            )
        key = _require_text(
            self.idempotency_key, "idempotency_key", MAX_IDEMPOTENCY_KEY
        )

        postings = freeze_tuple(self.postings, label="postings")
        if len(postings) < 2:
            raise EmptyJournal(
                "A journal transaction needs at least two postings."
            )
        for posting in postings:
            if not isinstance(posting, Posting):
                raise LedgerError("postings must contain Posting objects.")
            # Refuse sub-minor precision instead of rounding a ledger figure.
            to_minor_units(posting.amount, currency)

        debit_total = sum(
            (item.amount for item in postings if item.side is EntrySide.DEBIT),
            start=Decimal(0),
        )
        credit_total = sum(
            (item.amount for item in postings if item.side is EntrySide.CREDIT),
            start=Decimal(0),
        )
        if debit_total != credit_total:
            raise UnbalancedJournal(debit_total, credit_total)

        occurred = _require_aware(self.occurred_at, "occurred_at")
        recorded = _require_aware(self.recorded_at, "recorded_at")
        metadata = freeze_metadata(self.metadata)

        reversal_of = self.reversal_of
        if reversal_of is not None and not isinstance(reversal_of, uuid.UUID):
            raise LedgerError("reversal_of must be a uuid.UUID or None.")
        reason: str | None
        if reversal_of is None:
            if self.reason not in (None, ""):
                raise LedgerError(
                    "reason is only valid on a reversal transaction."
                )
            reason = None
        else:
            reason = _require_text(self.reason, "reason", MAX_REASON)

        object.__setattr__(self, "currency", currency)
        object.__setattr__(self, "reference", reference)
        object.__setattr__(self, "idempotency_key", key)
        object.__setattr__(self, "postings", postings)
        object.__setattr__(self, "occurred_at", occurred)
        object.__setattr__(self, "recorded_at", recorded)
        object.__setattr__(self, "metadata", metadata)
        object.__setattr__(self, "reversal_of", reversal_of)
        object.__setattr__(self, "reason", reason)

    @property
    def is_reversal(self) -> bool:
        return self.reversal_of is not None

    @property
    def total_debit(self) -> Decimal:
        return sum(
            (item.amount for item in self.postings if item.side is EntrySide.DEBIT),
            start=Decimal(0),
        )

    @property
    def total_credit(self) -> Decimal:
        return sum(
            (item.amount for item in self.postings if item.side is EntrySide.CREDIT),
            start=Decimal(0),
        )

    @property
    def line_count(self) -> int:
        return len(self.postings)

    def accounts_touched(self) -> frozenset[str]:
        return frozenset(item.account_code for item in self.postings)

    def __repr__(self) -> str:
        kind = "reversal" if self.is_reversal else "journal"
        return (
            f"JournalTransaction(#{self.sequence} {kind} {self.reference!r} "
            f"{self.total_debit} {self.currency}, {self.line_count} lines)"
        )
