"""Server-side idempotency for courier delivery transitions (decision A2).

The client cannot be the guard: two taps, a retried request after a timeout and
a duplicated network packet all reach the server as separate calls. This module
makes the *server* remember that a transition with a given key already happened.

Contract
--------
* A caller may send ``Idempotency-Key`` on pickup, complete and delivery-failed.
  The header is optional, so existing clients keep working exactly as before.
* The same key, same payload, same courier and same operation is answered from
  the recorded transition instead of being applied again.
* The same key with a different payload is refused with HTTP 409 and the stable
  reason code ``idempotency_key_reused``.
* A different key never unlocks an invalid transition: the delivery state
  machine still decides, so a second pickup with a fresh key is still a 409.
* Concurrency is handled in the database: a transaction-scoped advisory lock
  serialises the same (courier, operation, key), and a unique constraint makes a
  lost race impossible to double-apply.

Nothing here is a client trust decision; ownership is checked by the caller
before a replay is answered.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.delivery_exceptions import DeliveryIdempotencyKey
from app.services.throttling import acquire_transaction_locks

# Same character class as the order-creation key, but a shorter minimum: a UUID
# is 36 characters and a mobile client may use a compact random id.
_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")

REASON_KEY_REUSED = "idempotency_key_reused"
REASON_KEY_INVALID = "idempotency_key_invalid"

OPERATION_PICKUP = "pickup"
OPERATION_COMPLETE = "complete"
OPERATION_DELIVERY_FAILED = "delivery_failed"
OPERATIONS = frozenset(
    {OPERATION_PICKUP, OPERATION_COMPLETE, OPERATION_DELIVERY_FAILED}
)


def normalize_key(raw: str | None) -> str | None:
    """Validate an optional ``Idempotency-Key`` header.

    Absent stays absent (backwards compatibility). Present but malformed is a
    422 rather than being silently ignored: a client that believes it is
    protected must never be told nothing.
    """
    if raw is None:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    if not _KEY_PATTERN.fullmatch(candidate):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Idempotency-Key may contain only letters, digits, dot, "
                "underscore, colon and hyphen."
            ),
            headers={"X-Sofra-Reason": REASON_KEY_INVALID},
        )
    return candidate


def fingerprint(payload: Mapping[str, Any]) -> str:
    """Stable sha256 of the request payload that identifies the transition."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _locked_existing(
    session: Session,
    *,
    courier_id: uuid.UUID,
    operation: str,
    key: str,
) -> DeliveryIdempotencyKey | None:
    return session.scalar(
        select(DeliveryIdempotencyKey)
        .where(
            DeliveryIdempotencyKey.courier_id == courier_id,
            DeliveryIdempotencyKey.operation == operation,
            DeliveryIdempotencyKey.idempotency_key == key,
        )
        .with_for_update()
    )


def _conflict_key_reused() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "This Idempotency-Key was already used for a different request."
        ),
        headers={"X-Sofra-Reason": REASON_KEY_REUSED},
    )


def begin(
    session: Session,
    *,
    courier_id: uuid.UUID,
    operation: str,
    key: str | None,
    payload: Mapping[str, Any],
) -> DeliveryIdempotencyKey | None:
    """Return the recorded transition for a replay, or ``None`` for a new one.

    Called before any mutation. The advisory lock is taken first so two
    concurrent requests with the same key cannot both observe "no row yet".
    """
    if key is None:
        return None
    if operation not in OPERATIONS:  # pragma: no cover - guarded by callers
        raise ValueError(f"Unsupported idempotent operation: {operation}")
    acquire_transaction_locks(
        session, [f"delivery:idempotency:{courier_id}:{operation}:{key}"]
    )
    existing = _locked_existing(
        session, courier_id=courier_id, operation=operation, key=key
    )
    if existing is None:
        return None
    if existing.request_fingerprint != fingerprint(payload):
        raise _conflict_key_reused()
    return existing


def record(
    session: Session,
    *,
    courier_id: uuid.UUID,
    order_id: uuid.UUID,
    operation: str,
    key: str | None,
    payload: Mapping[str, Any],
    order_status: str,
    delivery_state: str,
) -> None:
    """Persist the transition under its key inside the same transaction.

    A unique-constraint loss (another worker committed the same key between our
    read and our insert) is resolved by returning the winner's row to the
    caller instead of double-applying: the row is written in a savepoint so the
    outer transaction stays usable.
    """
    if key is None:
        return
    row = DeliveryIdempotencyKey(
        order_id=order_id,
        courier_id=courier_id,
        operation=operation,
        idempotency_key=key,
        request_fingerprint=fingerprint(payload),
        order_status=order_status,
        delivery_state=delivery_state,
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        existing = session.scalar(
            select(DeliveryIdempotencyKey).where(
                DeliveryIdempotencyKey.courier_id == courier_id,
                DeliveryIdempotencyKey.operation == operation,
                DeliveryIdempotencyKey.idempotency_key == key,
            )
        )
        if existing is None:  # pragma: no cover - unique violation implies a row
            raise
        if existing.request_fingerprint != fingerprint(payload):
            raise _conflict_key_reused() from None


__all__ = [
    "OPERATION_COMPLETE",
    "OPERATION_DELIVERY_FAILED",
    "OPERATION_PICKUP",
    "OPERATIONS",
    "REASON_KEY_INVALID",
    "REASON_KEY_REUSED",
    "begin",
    "fingerprint",
    "normalize_key",
    "record",
]
