"""Append-only audit events for ledger activity.

The audit trail is a separate, immutable log: it never replaces the entries, and
it records who caused each accepted posting or reversal, in order. Rejected
attempts raise instead of being logged, so every stored event corresponds to a
transaction that actually exists.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType

from app.services.finance.ledger.errors import LedgerError, NaiveTimestamp
from app.services.finance.ledger.frozen import freeze_metadata

AUDIT_ACTION_POSTED = "ledger.transaction.posted"
AUDIT_ACTION_REVERSED = "ledger.transaction.reversed"
AUDIT_ACTIONS = frozenset({AUDIT_ACTION_POSTED, AUDIT_ACTION_REVERSED})


@dataclass(frozen=True, slots=True)
class LedgerAuditEvent:
    """One immutable audit record."""

    sequence: int
    action: str
    transaction_id: uuid.UUID
    actor: str
    occurred_at: datetime
    detail: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )

    def __post_init__(self) -> None:
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int):
            raise LedgerError("Audit sequence must be an integer.")
        if self.sequence < 1:
            raise LedgerError("Audit sequence starts at 1.")
        if self.action not in AUDIT_ACTIONS:
            raise LedgerError(f"Unknown audit action {self.action!r}.")
        if not isinstance(self.transaction_id, uuid.UUID):
            raise LedgerError("Audit transaction_id must be a uuid.UUID.")
        if not isinstance(self.actor, str) or not self.actor.strip():
            raise LedgerError("Audit actor must not be blank.")
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise NaiveTimestamp("occurred_at")
        object.__setattr__(self, "actor", self.actor.strip())
        object.__setattr__(
            self, "occurred_at", self.occurred_at.astimezone(timezone.utc)
        )
        object.__setattr__(
            self, "detail", freeze_metadata(self.detail, label="detail")
        )

    def as_dict(self) -> dict[str, object]:
        """Plain mapping for structured logging or persistence."""
        return {
            "sequence": self.sequence,
            "action": self.action,
            "transaction_id": str(self.transaction_id),
            "actor": self.actor,
            "occurred_at": self.occurred_at.isoformat(),
            "detail": dict(self.detail),
        }

    def __repr__(self) -> str:
        return (
            f"LedgerAuditEvent(#{self.sequence} {self.action} "
            f"{self.transaction_id} by {self.actor})"
        )
