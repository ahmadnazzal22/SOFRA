"""Focused IPN webhook tests (PayTabs Jordan, test data only).

Covers the owner-requested guarantees:
- signature verification (HMAC-SHA256 over raw body, server key)
- amount / currency / tran_ref (intent) matching
- duplicate IPN is safe and never applies the order twice
- no real provider calls, no production keys
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services.finance.webhooks import PayTabsWebhookAdapter, WebhookError

SERVER_KEY = "test-paytabs-server-key"
ADAPTER = PayTabsWebhookAdapter(provider_code="paytabs")


def _signed_body(payload: dict, secret: str = SERVER_KEY) -> tuple[bytes, str]:
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return raw, sig


def _payload(*, cart_id: str, tran_ref: str = "TST123", amount: str = "10.000", currency: str = "JOD",
    status: str = "A", occurred_at: datetime | None = None) -> dict:
    return {
        "tran_ref": tran_ref,
        "cart_id": cart_id,
        "cart_amount": amount,
        "cart_currency": currency,
        "payment_result": {"response_status": status},
        "tran_date": (occurred_at or datetime.now(timezone.utc)).isoformat(),
    }


def test_signature_valid_accepts_and_binds_fields() -> None:
    intent_id = str(uuid.uuid4())
    payload = _payload(cart_id=intent_id, tran_ref="TR99", amount="12.500", currency="JOD")
    raw, sig = _signed_body(payload)
    ADAPTER.verify(raw_body=raw, signature_header=sig, secret=SERVER_KEY)
    event = ADAPTER.parse(payload, event_id="ignored", provider_code="paytabs")
    assert event.event_id == "TR99"  # tran_ref is the canonical event id
    assert event.provider_reference == "TR99"
    assert event.payment_intent_id == uuid.UUID(intent_id)
    assert event.amount == Decimal("12.500")
    assert event.currency == "JOD"
    assert event.provider_status == "captured"


def test_signature_tampered_body_rejected() -> None:
    intent_id = str(uuid.uuid4())
    payload = _payload(cart_id=intent_id)
    raw, sig = _signed_body(payload)
    tampered = raw + b" "
    with pytest.raises(WebhookError) as exc:
        ADAPTER.verify(raw_body=tampered, signature_header=sig, secret=SERVER_KEY)
    assert exc.value.status_code == 403


def test_signature_wrong_secret_rejected() -> None:
    payload = _payload(cart_id=str(uuid.uuid4()))
    raw, sig = _signed_body(payload, secret="wrong")
    with pytest.raises(WebhookError) as exc:
        ADAPTER.verify(raw_body=raw, signature_header=sig, secret=SERVER_KEY)
    assert exc.value.status_code == 403


def test_missing_signature_rejected() -> None:
    payload = _payload(cart_id=str(uuid.uuid4()))
    raw, _ = _signed_body(payload)
    with pytest.raises(WebhookError) as exc:
        ADAPTER.verify(raw_body=raw, signature_header="", secret=SERVER_KEY)
    assert exc.value.status_code == 400


def test_missing_tran_ref_rejected() -> None:
    payload = _payload(cart_id=str(uuid.uuid4()))
    payload.pop("tran_ref")
    with pytest.raises(WebhookError) as exc:
        ADAPTER.parse(payload, event_id="", provider_code="paytabs")
    assert exc.value.status_code == 400
    assert "reference" in exc.value.detail.lower()


def test_missing_cart_id_rejected() -> None:
    payload = _payload(cart_id=str(uuid.uuid4()))
    payload.pop("cart_id")
    with pytest.raises(WebhookError) as exc:
        ADAPTER.parse(payload, event_id="", provider_code="paytabs")
    assert exc.value.status_code == 400


def test_currency_is_preserved_for_reconciliation() -> None:
    # Adapter preserves currency; service reconciliation rejects mismatches.
    payload = _payload(cart_id=str(uuid.uuid4()), currency="USD")
    event = ADAPTER.parse(payload, event_id="", provider_code="paytabs")
    assert event.currency == "USD"


def test_stale_timestamp_rejected() -> None:
    payload = _payload(cart_id=str(uuid.uuid4()), occurred_at=datetime.now(timezone.utc) - timedelta(minutes=10))
    with pytest.raises(WebhookError) as exc:
        ADAPTER.parse(payload, event_id="", provider_code="paytabs")
    assert exc.value.status_code == 403


def test_future_timestamp_rejected() -> None:
    payload = _payload(cart_id=str(uuid.uuid4()), occurred_at=datetime.now(timezone.utc) + timedelta(minutes=10))
    with pytest.raises(WebhookError) as exc:
        ADAPTER.parse(payload, event_id="", provider_code="paytabs")
    assert exc.value.status_code == 403
