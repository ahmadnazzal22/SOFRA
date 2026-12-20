"""Provider-adapter boundary for inbound finance webhooks.

No real provider protocol is assumed. Production providers must be registered
here explicitly; until then the registry fails closed. The only built-in adapter
is the local ``test`` adapter, available only when ``SOFRA_ENVIRONMENT=test``.

The adapter is responsible for:

* resolving the provider secret from the environment;
* verifying the HMAC over the **raw request bytes** in constant time;
* validating signed event identity, provider and intent binding;
* normalising the provider payload into a typed event.

No payload or signature value is written to the audit log by this module.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

WEBHOOK_TOLERANCE_SECONDS = 300
EVENT_ID_HEADER = "x-finance-event-id"
SIGNATURE_HEADER = "x-finance-signature"
ALLOWED_STATUSES = frozenset(
    {
        "captured",
        "succeeded",
        "paid",
        "pending",
        "failed",
        "declined",
        "cancelled",
        "expired",
    }
)


def verify_raw_hmac(
    *,
    secret: str,
    raw_body: bytes,
    signature_header: str,
    now: datetime | None = None,
) -> None:
    """Verify the raw-byte HMAC; raise ``WebhookError`` on any failure."""
    values: dict[str, list[str]] = {}
    for part in signature_header.split(","):
        key, separator, value = part.strip().partition("=")
        if separator:
            values.setdefault(key, []).append(value)
    timestamps = values.get("t", [])
    signatures = values.get("v1", [])
    if len(timestamps) != 1 or not signatures:
        raise WebhookError(400, "Malformed webhook signature header.")
    try:
        sent = int(timestamps[0])
    except ValueError:
        raise WebhookError(400, "Malformed webhook timestamp.") from None
    current = int((now or datetime.now(timezone.utc)).timestamp())
    if abs(current - sent) > WEBHOOK_TOLERANCE_SECONDS:
        raise WebhookError(403, "Webhook timestamp is outside the allowed window.")
    signed = f"{sent}.".encode("ascii") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, value) for value in signatures):
        raise WebhookError(403, "Invalid webhook signature.")


def _parse_occurred_at(value: object) -> datetime | None:
    """Parse a provider timestamp, normalising naive values to UTC."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise WebhookError(400, "Webhook occurred_at must be a string.")
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise WebhookError(400, "Webhook occurred_at is invalid.") from None
    if moment.tzinfo is None or moment.utcoffset() is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _enforce_freshness(
    occurred_at: datetime | None, *, now: datetime | None, required: bool
) -> datetime | None:
    """Reject stale/future provider time inside the shared tolerance window."""
    if occurred_at is None:
        if required:
            raise WebhookError(400, "Webhook provider timestamp is missing.")
        return None
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        current = current.replace(tzinfo=timezone.utc)
    delta = abs((current - occurred_at).total_seconds())
    if delta > WEBHOOK_TOLERANCE_SECONDS:
        raise WebhookError(
            403, "Webhook provider timestamp is outside the allowed window."
        )
    return occurred_at


class WebhookError(Exception):
    """A fail-closed webhook input error with an HTTP status."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class NormalizedWebhookEvent:
    event_id: str
    provider_code: str
    payment_intent_id: uuid.UUID
    provider_status: str
    provider_reference: str
    sequence: int
    occurred_at: datetime | None
    payload: dict[str, Any]
    cart_id: str = ""
    amount: Decimal | None = None
    currency: str = ""


@dataclass(frozen=True)
class WebhookAdapter:
    provider_code: str
    event_id_header: str = EVENT_ID_HEADER
    signature_header: str = SIGNATURE_HEADER

    def resolve_secret(self) -> str:
        secret = os.getenv(
            f"FINANCE_WEBHOOK_SECRET_{self.provider_code.upper()}"
        ) or os.getenv("FINANCE_WEBHOOK_SECRET")
        if not secret:
            raise WebhookError(503, "Webhook secret is not configured.")
        return secret

    def verify(
        self,
        *,
        raw_body: bytes,
        signature_header: str,
        secret: str | None = None,
        now: datetime | None = None,
    ) -> None:
        """Verify the raw-byte HMAC; raise ``WebhookError`` on any failure."""
        verify_raw_hmac(
            secret=secret if secret is not None else self.resolve_secret(),
            raw_body=raw_body,
            signature_header=signature_header,
            now=now,
        )

    def parse(
        self,
        payload: dict[str, Any],
        *,
        event_id: str,
        provider_code: str,
        now: datetime | None = None,
    ) -> NormalizedWebhookEvent:
        """Validate the signed body and bind it to this path and event header."""
        if not isinstance(payload, dict):
            raise WebhookError(400, "Webhook payload must be a JSON object.")
        if payload.get("event_id") != event_id:
            raise WebhookError(400, "Webhook event identity does not match the header.")
        if payload.get("provider") != provider_code:
            raise WebhookError(400, "Webhook provider does not match the endpoint.")

        intent_value = payload.get("payment_intent_id")
        sequence = payload.get("sequence")
        reference = payload.get("provider_reference")
        status = payload.get("status")
        if not isinstance(intent_value, str) or not intent_value:
            raise WebhookError(400, "Webhook payment intent is missing.")
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
            raise WebhookError(400, "Webhook sequence must be a positive integer.")
        if not isinstance(status, str) or status not in ALLOWED_STATUSES:
            raise WebhookError(400, "Unsupported webhook payment status.")
        if not isinstance(reference, str) or not reference:
            raise WebhookError(400, "Webhook provider reference is missing.")
        try:
            intent_id = uuid.UUID(intent_value)
        except ValueError:
            raise WebhookError(400, "Webhook payment intent id is invalid.") from None

        occurred_at = _enforce_freshness(
            _parse_occurred_at(payload.get("occurred_at")), now=now, required=False
        )

        return NormalizedWebhookEvent(
            event_id=event_id,
            provider_code=provider_code,
            payment_intent_id=intent_id,
            provider_status=status,
            provider_reference=reference,
            sequence=sequence,
            occurred_at=occurred_at,
            payload=payload,
        )

    def decode(
        self,
        *,
        raw_body: bytes,
        event_id: str,
        provider_code: str,
        signature_header: str,
        secret: str | None = None,
        now: datetime | None = None,
    ) -> NormalizedWebhookEvent:
        self.verify(
            raw_body=raw_body,
            signature_header=signature_header,
            secret=secret,
            now=now,
        )
        if not raw_body:
            raise WebhookError(400, "Webhook body is empty.")
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise WebhookError(400, "Webhook body is not valid JSON.") from None
        return self.parse(
            payload, event_id=event_id, provider_code=provider_code, now=now
        )


TEST_ADAPTER = WebhookAdapter(provider_code="test")


class PayTabsWebhookAdapter(WebhookAdapter):
    """PayTabs (Jordan) IPN adapter.

    PayTabs posts the terminal result to the configured callback URL with a
    JSON body. The signature is an HMAC-SHA256 of the raw body keyed by the
    server key and is sent in the ``Signature`` header (hex digest). The
    event identity is ``tran_ref`` (never the signature value); the cart id
    is the SOFRA payment intent id set when the hosted checkout is created.
    """

    provider_code = "paytabs"
    event_id_header = EVENT_ID_HEADER
    signature_header = "Signature"

    def resolve_secret(self) -> str:
        secret = os.getenv("PAYTABS_SERVER_KEY") or os.getenv(
            "FINANCE_WEBHOOK_SECRET_PAYTABS"
        )
        if not secret:
            raise WebhookError(503, "Webhook secret is not configured.")
        return secret

    def verify(
        self,
        *,
        raw_body: bytes,
        signature_header: str,
        secret: str | None = None,
        now: datetime | None = None,
    ) -> None:
        resolved = secret if secret is not None else self.resolve_secret()
        if not resolved:
            raise WebhookError(503, "Webhook secret is not configured.")
        if not raw_body or not signature_header:
            raise WebhookError(400, "Missing webhook signature.")
        expected = hmac.new(
            resolved.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, signature_header.strip()):
            raise WebhookError(403, "Invalid webhook signature.")

    def parse(
        self,
        payload: dict[str, Any],
        *,
        event_id: str,
        provider_code: str,
        now: datetime | None = None,
    ) -> NormalizedWebhookEvent:
        if not isinstance(payload, dict):
            raise WebhookError(400, "Webhook payload must be a JSON object.")
        tran_ref = payload.get("tran_ref") or payload.get("transaction_id")
        if not tran_ref:
            raise WebhookError(400, "Webhook provider reference is missing.")
        # Provider event identity comes from the signed body. A header (or a
        # signature value supplied by a generic endpoint) can never replace it.
        event_id = str(tran_ref)
        cart_id = payload.get("cart_id") or payload.get("cartId")
        if not cart_id:
            raise WebhookError(400, "Webhook cart id is missing.")
        try:
            intent_id = uuid.UUID(str(cart_id))
        except ValueError:
            raise WebhookError(400, "Webhook payment intent id is invalid.") from None
        payment_result = payload.get("payment_result") or {}
        status_code = str(
            payment_result.get("response_status", payload.get("status", ""))
        ).upper()
        status = {
            "A": "captured",
            "P": "pending",
            "D": "failed",
            "E": "failed",
            "V": "cancelled",
            "X": "expired",
        }.get(status_code, "failed")
        raw_amount = payload.get("cart_amount")
        amount: Decimal | None = None
        if raw_amount is not None:
            try:
                amount = Decimal(str(raw_amount))
            except Exception:
                amount = None
        sequence_raw = payload.get("sequence")
        sequence = (
            sequence_raw
            if isinstance(sequence_raw, int) and not isinstance(sequence_raw, bool)
            else 1
        )
        if sequence < 1:
            sequence = 1
        # PayTabs signs tran_date inside the body. Freshness is therefore part
        # of the signed event, not an untrusted header. A replayed captured IPN
        # is rejected even when its HMAC is valid. Retries re-parse against the
        # original receipt time so a delayed retry is not itself treated stale.
        occurred_at = _enforce_freshness(
            _parse_occurred_at(payload.get("occurred_at") or payload.get("tran_date")),
            now=now,
            required=True,
        )
        return NormalizedWebhookEvent(
            event_id=event_id,
            provider_code=provider_code,
            payment_intent_id=intent_id,
            provider_status=status,
            provider_reference=str(tran_ref),
            sequence=sequence,
            occurred_at=occurred_at,
            payload=payload,
            cart_id=str(cart_id),
            amount=amount,
            currency=str(payload.get("cart_currency") or ""),
        )


PAYTABS_ADAPTER = PayTabsWebhookAdapter(provider_code="paytabs")
_REGISTRY: dict[str, WebhookAdapter] = {
    "test": TEST_ADAPTER,
    "paytabs": PAYTABS_ADAPTER,
}


def get_adapter(provider_code: str) -> WebhookAdapter:
    """Return a registered adapter, failing closed for unknown providers."""
    adapter = _REGISTRY.get(provider_code)
    if adapter is None:
        raise WebhookError(
            404, f"No webhook adapter is registered for {provider_code!r}."
        )
    if provider_code == "test" and os.getenv("SOFRA_ENVIRONMENT") != "test":
        raise WebhookError(404, "The test webhook adapter is disabled outside tests.")
    return adapter


def register_adapter(adapter: WebhookAdapter) -> None:
    """Explicit production registration point; never auto-discovered."""
    _REGISTRY[adapter.provider_code] = adapter
