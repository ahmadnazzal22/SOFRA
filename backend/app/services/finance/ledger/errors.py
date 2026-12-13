"""Failure modes of the ledger kernel.

Every rejection is explicit and typed. A financial ledger must never "fix" a
caller's mistake silently: an unbalanced, duplicated, over-reversed or
imprecise posting is refused rather than adjusted.
"""

from __future__ import annotations


class LedgerError(Exception):
    """Base class for every ledger refusal."""


class InvalidAccountCode(LedgerError, ValueError):
    """An account code does not follow the ledger's namespace rules."""


class DuplicateAccount(LedgerError, ValueError):
    """A chart already contains an account with this code."""


class UnknownAccount(LedgerError, KeyError):
    """A posting refers to an account that is not in the chart."""

    def __init__(self, account_code: str) -> None:
        super().__init__(f"Unknown ledger account: {account_code!r}.")
        self.account_code = account_code

    def __str__(self) -> str:
        return f"Unknown ledger account: {self.account_code!r}."


class AccountCurrencyMismatch(LedgerError, ValueError):
    """An account is denominated in a different currency than the journal."""


class EmptyJournal(LedgerError, ValueError):
    """A journal needs at least one debit and one credit line."""


class UnbalancedJournal(LedgerError, ValueError):
    """Total debits do not equal total credits."""

    def __init__(self, debit: object, credit: object) -> None:
        super().__init__(
            f"Journal is unbalanced: debits {debit} != credits {credit}."
        )
        self.debit = debit
        self.credit = credit


class NonPositivePosting(LedgerError, ValueError):
    """Amounts must be strictly positive; direction is carried by the side."""


class InvalidEntrySide(LedgerError, ValueError):
    """A posting's side is neither ``debit`` nor ``credit``."""


class InvalidMetadata(LedgerError, ValueError):
    """Metadata is not a flat, bounded mapping of strings."""


class NaiveTimestamp(LedgerError, ValueError):
    """A ledger timestamp must carry a timezone."""

    def __init__(self, label: str) -> None:
        super().__init__(f"{label} must be timezone-aware.")
        self.label = label


class MissingIdempotencyKey(LedgerError, ValueError):
    """Every posting must carry a non-empty idempotency key."""


class DuplicateTransactionId(LedgerError):
    """A transaction id was appended twice; ids are immutable identities."""


class DuplicateSequence(LedgerError):
    """The append-only sequence was reused or reordered."""


class IdempotencyConflict(LedgerError, ValueError):
    """The same idempotency key was reused for a different payload.

    This is a caller bug, not a retry: the key is permanently bound to the first
    accepted payload.
    """


class ImmutableRecord(LedgerError):
    """A posted ledger record was modified in place."""


class TransactionNotFound(LedgerError, KeyError):
    """No transaction exists for the requested id."""

    def __init__(self, transaction_id: object) -> None:
        super().__init__(f"Unknown ledger transaction: {transaction_id}.")
        self.transaction_id = transaction_id

    def __str__(self) -> str:
        return f"Unknown ledger transaction: {self.transaction_id}."


class ReversalOfReversal(LedgerError, ValueError):
    """A reversal transaction cannot itself be reversed.

    To undo a reversal, post a new transaction linked to the original; chaining
    reversals would make the audit trail ambiguous.
    """


class AlreadyReversed(LedgerError, ValueError):
    """Nothing remains to reverse on this transaction."""


class OverReversal(LedgerError, ValueError):
    """A reversal exceeds the amount still open on the original transaction."""


class ReversalDirectionError(LedgerError, ValueError):
    """A reversal posting does not mirror an original posting."""


class LedgerIntegrityError(LedgerError, RuntimeError):
    """The stored entries no longer satisfy double-entry invariants.

    Reaching this state means the append-only guarantee was bypassed, so the
    kernel refuses to report figures it cannot prove.
    """
