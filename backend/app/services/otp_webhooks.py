"""OTP delivery-status webhook verification (provider-agnostic).

Meta Cloud API and Twilio both sign delivery webhooks with HMAC-SHA256 over the
raw request body (Meta uses X-Hub-Signature-256 = sha256=<hex>; Twilio signs the
URL + sorted POST params with X-Twilio-Signature, also base64 HMAC-SHA256).

This module provides the *verification* boundary only. It never trusts the
request body until the signature is validated, enforces a timestamp freshness
window to reject delayed/replayed callbacks, and returns explicit outcomes so
callers can record delivery status idempotently. It does not send messages and
contains no credentials: secrets are passed in by the caller from configuration.

No database schema changes are required to use this module — callers decide how
to persist the verified status, and duplicate callback IDs are reported so the
caller can apply its own idempotency.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass


class WebhookVerificationError(ValueError):
    """Raised when a webhook fails verification (never trust the payload)."""


@dataclass(frozen=True)
class VerificationResult:
    valid: bool
    provider: str
    reason: str
    event_id: str | None = None
    status: str | None = None


def _sign_hex(secret: bytes, body: bytes) -> str:
    return "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()


def _sign_b64(secret: bytes, message: bytes) -> str:
    import base64
    return base64.b64encode(hmac.new(secret, message, hashlib.sha256).digest()).decode()


def verify_meta_signature(
    secret: str, body: bytes, header: str | None
) -> VerificationResult:
    """Verify Meta's X-Hub-Signature-256 header against the raw body."""
    if not secret or not secret.strip():
        return VerificationResult(False, "meta", "missing_signing_secret")
    if not header:
        return VerificationResult(False, "meta", "missing_signature_header")
    expected = _sign_hex(secret.encode("utf-8"), body)
    if not hmac.compare_digest(expected, header):
        return VerificationResult(False, "meta", "signature_mismatch")
    return VerificationResult(True, "meta", "ok")


def verify_twilio_signature(
    secret: str, url: str, params: dict[str, str], header: str | None
) -> VerificationResult:
    """Verify Twilio's X-Twilio-Signature over URL + sorted parameters."""
    if not secret or not secret.strip():
        return VerificationResult(False, "twilio", "missing_signing_secret")
    if not header:
        return VerificationResult(False, "twilio", "missing_signature_header")
    message = url + "".join(f"{k}{params[k]}" for k in sorted(params))
    expected = _sign_b64(secret.encode("utf-8"), message.encode("utf-8"))
    if not hmac.compare_digest(expected, header):
        return VerificationResult(False, "twilio", "signature_mismatch")
    return VerificationResult(True, "twilio", "ok")


def check_freshness(timestamp: int | None, now: float | None = None, max_age_seconds: int = 300) -> bool:
    """Reject delayed/replayed callbacks outside the freshness window."""
    if timestamp is None:
        return False
    current = int(now if now is not None else time.time())
    return 0 <= current - timestamp <= max_age_seconds


def parse_delivery_event(payload: dict, result: VerificationResult) -> VerificationResult:
    """Extract a verified, normalised delivery-status event.

    Only called after signature verification succeeded. Malformed payloads yield
    an explicit reason instead of raising, so the caller can safely ignore them.
    """
    if not result.valid:
        return VerificationResult(False, result.provider, "unverified_signature")
    event_id = payload.get("id") or payload.get("MessageSid") or payload.get("message_id")
    status = None
    # Meta: value.status; Twilio: MessageStatus; Vendel: status
    value = payload.get("value")
    if isinstance(value, dict):
        status = value.get("status")
    status = status or payload.get("MessageStatus") or payload.get("status")
    if not event_id or not status:
        return VerificationResult(False, result.provider, "malformed_payload")
    return VerificationResult(True, result.provider, "ok", str(event_id), str(status))
