"""Versioned wire contract for the SOFRA <-> Freebuff integration.

Self-contained on purpose: no ``app`` imports, so the cross-repository tests
can load this file directly under an alias. Phase 1 declares the contract
only. It emits no event and touches no database, order, discount or ledger.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = 1
MIN_SUPPORTED_SCHEMA_VERSION = 1
MAX_SUPPORTED_SCHEMA_VERSION = 1
SCHEMA_VERSION_CEILING = 1000
CURRENCY = "JOD"
JOD_AMOUNT_RE = re.compile(r"^(?:0|[1-9]\d*)\.\d{3}$")

Source = Literal["opencode", "freebuff"]

# The only per-repository difference between the two copies of this package.
LOCAL_SOURCE: Source = "freebuff"
PEER_SOURCE: Source = "opencode"

OPENCODE_EVENT_TYPES = frozenset(
    {
        "order.due_confirmed",
        "order.status_changed",
        "order.due_revised",
    }
)
FREEBUFF_EVENT_TYPES = frozenset(
    {
        "payment.intent.created",
        "payment.captured",
        "payment.failed",
        "refund.succeeded",
        "refund.failed",
        "reconciliation.discrepancy",
    }
)
COMMAND_TYPES = frozenset({"payment.start.requested", "refund.requested"})

ALLOWED_EVENT_TYPES: dict[Source, frozenset[str]] = {
    "opencode": OPENCODE_EVENT_TYPES,
    "freebuff": FREEBUFF_EVENT_TYPES,
}

MONEY_FIELDS_BY_EVENT_TYPE: dict[str, tuple[str, ...]] = {
    "order.due_confirmed": ("due_amount",),
    "order.status_changed": (),
    "order.due_revised": ("previous_due_amount", "due_amount"),
    "payment.intent.created": ("due_amount",),
    "payment.captured": ("paid_amount",),
    "payment.failed": (),
    "refund.succeeded": (
        "refund_amount",
        "cumulative_refunded_amount",
        "remaining_refundable_amount",
    ),
    "refund.failed": (),
    "reconciliation.discrepancy": ("observed_amount",),
}

FORBIDDEN_PAYLOAD_KEYS = frozenset(
    {
        "secret",
        "secrets",
        "password",
        "api_key",
        "apikey",
        "authorization",
        "access_token",
        "refresh_token",
        "server_key",
        "private_key",
        "signature",
    }
)


class ContractError(ValueError):
    """Raised when an envelope or one of its amounts violates the contract."""


class UnsupportedEventType(ContractError):
    """Raised when an event type is not registered for the claimed source."""


@dataclass(frozen=True)
class Compatibility:
    compatible: bool
    reason: str | None = None


def is_jod_amount(value: Any) -> bool:
    """Return True only for a strict three-decimal JOD money object."""
    if isinstance(value, bool) or not isinstance(value, dict):
        return False
    allowed = {"amount", "currency", "precision"}
    if not set(value) <= allowed:
        return False
    if value.get("currency") != CURRENCY:
        return False
    if value.get("precision", 3) != 3:
        return False
    raw = value.get("amount")
    if not isinstance(raw, str) or JOD_AMOUNT_RE.fullmatch(raw) is None:
        return False
    try:
        Decimal(raw)
    except InvalidOperation:
        return False
    return True


def jod_amount(raw: str | Decimal | int) -> dict[str, Any]:
    """Build a contract-shaped money object (helper use only).

    Floats are rejected outright: the wire format never carries a binary
    floating point amount, even for rounding.
    """
    if isinstance(raw, bool) or isinstance(raw, float):
        raise ContractError("booleans and floats are not JOD amounts")
    if isinstance(raw, int):
        candidate = format(Decimal(raw), ".3f")
    elif isinstance(raw, Decimal):
        if -raw.as_tuple().exponent > 3:
            raise ContractError("too many decimal places")
        candidate = format(raw, ".3f")
    elif isinstance(raw, str):
        candidate = raw
    else:
        raise ContractError("invalid JOD amount type")
    if JOD_AMOUNT_RE.fullmatch(candidate) is None:
        raise ContractError(f"invalid JOD amount: {raw!r}")
    return {"amount": candidate, "currency": CURRENCY, "precision": 3}


def assert_no_secrets(value: Any, *, path: str = "payload") -> None:
    """Reject credential-looking keys anywhere in an event payload."""
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in FORBIDDEN_PAYLOAD_KEYS:
                raise ContractError(f"forbidden payload key at {path}.{key}")
            assert_no_secrets(child, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            assert_no_secrets(child, path=f"{path}[{index}]")


class IntegrationEnvelope(BaseModel):
    """The single wire shape used by both repositories in Phase 1."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(min_length=1, max_length=64)
    event_type: str = Field(min_length=1, max_length=64)
    schema_version: int = Field(ge=1, le=SCHEMA_VERSION_CEILING)
    source: Source
    target: Source
    sequence: int = Field(ge=1, le=2**31 - 1)
    aggregate_id: str = Field(min_length=1, max_length=64)
    correlation_id: str = Field(min_length=1, max_length=64)
    idempotency_key: str = Field(min_length=1, max_length=200)
    kid: str = Field(min_length=1, max_length=64)
    occurred_at: str = Field(min_length=1, max_length=40)
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("event_id", "aggregate_id")
    @classmethod
    def _valid_uuid(cls, value: str) -> str:
        try:
            UUID(value)
        except (ValueError, AttributeError) as exc:
            raise ValueError("must be a UUID string") from exc
        return value

    @field_validator("occurred_at")
    @classmethod
    def _valid_timestamp(cls, value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("occurred_at must be ISO-8601 UTC") from exc
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("occurred_at must carry a timezone")
        return value

    @model_validator(mode="after")
    def _registry_and_money(self) -> IntegrationEnvelope:
        if self.source == self.target:
            raise ValueError("source and target must differ")
        registered = ALLOWED_EVENT_TYPES.get(self.source, frozenset())
        if self.event_type not in registered:
            raise UnsupportedEventType(
                f"event_type {self.event_type!r} is not registered for "
                f"source {self.source!r}"
            )
        assert_no_secrets(self.payload)
        declared = MONEY_FIELDS_BY_EVENT_TYPE.get(self.event_type, ())
        nested = self.payload.get("amount")
        nested = nested if isinstance(nested, dict) else {}
        candidates: dict[str, Any] = {}
        for name in declared:
            if name in self.payload:
                candidates[name] = self.payload[name]
            elif name in nested:
                candidates[name] = nested[name]
        for name, value in self.payload.items():
            if name.endswith("_amount") and name not in candidates:
                candidates[name] = value
        for name, value in candidates.items():
            if not is_jod_amount(value):
                raise ContractError(
                    f"{name} must be a JOD money object with three decimals"
                )
        return self


def build_envelope(
    *,
    event_type: str,
    sequence: int,
    aggregate_id: str,
    correlation_id: str,
    idempotency_key: str,
    kid: str,
    occurred_at: str,
    payload: dict[str, Any] | None = None,
    event_id: str,
    source: Source | None = None,
    target: Source | None = None,
) -> IntegrationEnvelope:
    """Convenience constructor; source/target default to this repository."""
    assert_no_secrets(payload or {})
    return IntegrationEnvelope(
        event_id=event_id,
        event_type=event_type,
        schema_version=SCHEMA_VERSION,
        source=source or LOCAL_SOURCE,
        target=target or PEER_SOURCE,
        sequence=sequence,
        aggregate_id=aggregate_id,
        correlation_id=correlation_id,
        idempotency_key=idempotency_key,
        kid=kid,
        occurred_at=occurred_at,
        payload=payload or {},
    )


def canonical_bytes(envelope: IntegrationEnvelope) -> bytes:
    """Deterministic bytes; the transport signs exactly these bytes."""
    return json.dumps(
        envelope.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def parse_envelope(raw_body: bytes) -> IntegrationEnvelope:
    try:
        decoded = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContractError("body is not valid UTF-8 JSON") from exc
    if not isinstance(decoded, dict):
        raise ContractError("body must be a JSON object")
    try:
        return IntegrationEnvelope.model_validate(decoded)
    except ContractError:
        raise
    except ValueError as exc:
        raise ContractError(str(exc)) from exc


def check_compatibility(envelope: IntegrationEnvelope) -> Compatibility:
    """Fail closed on wrong target, unknown source or unsupported version."""
    if envelope.target != LOCAL_SOURCE:
        return Compatibility(False, "wrong_target")
    if envelope.source == LOCAL_SOURCE:
        return Compatibility(False, "wrong_source")
    if envelope.source not in ALLOWED_EVENT_TYPES:
        return Compatibility(False, "unknown_source")
    if not (
        MIN_SUPPORTED_SCHEMA_VERSION
        <= envelope.schema_version
        <= MAX_SUPPORTED_SCHEMA_VERSION
    ):
        return Compatibility(False, "unsupported_schema_version")
    if envelope.event_type not in ALLOWED_EVENT_TYPES[envelope.source]:
        return Compatibility(False, "unsupported_event_type")
    return Compatibility(True)


def record_only_handler(envelope: IntegrationEnvelope) -> dict[str, Any]:
    """Phase 1 handler: observe and record, apply no business effect at all."""
    return {
        "effect": "none",
        "event_id": envelope.event_id,
        "event_type": envelope.event_type,
        "schema_version": envelope.schema_version,
    }
