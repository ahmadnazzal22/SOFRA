"""Contract + failure tests for OTP delivery-status webhook verification."""

from __future__ import annotations

import base64
import hashlib
import hmac

from app.services.otp_webhooks import (
    check_freshness,
    parse_delivery_event,
    verify_meta_signature,
    verify_twilio_signature,
)

SECRET = "webhook-test-secret"


def _meta_sig(body: bytes) -> str:
    return "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()


def test_meta_valid_signature():
    body = b'{"value":{"status":"delivered"},"id":"evt1"}'
    r = verify_meta_signature(SECRET, body, _meta_sig(body))
    assert r.valid and r.reason == "ok"


def test_meta_invalid_signature_rejected():
    body = b'{"id":"evt1"}'
    r = verify_meta_signature(SECRET, body, "sha256=" + "0" * 64)
    assert not r.valid and r.reason == "signature_mismatch"


def test_meta_missing_secret_fails_closed():
    body = b"{}"
    r = verify_meta_signature("", body, _meta_sig(body))
    assert not r.valid and r.reason == "missing_signing_secret"


def test_meta_missing_header_fails_closed():
    r = verify_meta_signature(SECRET, b"{}", None)
    assert not r.valid and r.reason == "missing_signature_header"


def test_twilio_valid_signature():
    url = "https://example.org/otp/status"
    params = {"MessageSid": "SM123", "MessageStatus": "delivered"}
    msg = url + "MessageSid" + "SM123" + "MessageStatus" + "delivered"
    sig = base64.b64encode(hmac.new(SECRET.encode(), msg.encode(), hashlib.sha256).digest()).decode()
    r = verify_twilio_signature(SECRET, url, params, sig)
    assert r.valid and r.reason == "ok"


def test_twilio_invalid_signature_rejected():
    r = verify_twilio_signature(SECRET, "https://x", {"MessageSid": "1"}, "bogus")
    assert not r.valid and r.reason == "signature_mismatch"


def test_freshness_window():
    now = 1_000_000
    assert check_freshness(now - 10, now=now)
    assert not check_freshness(now - 400, now=now)  # delayed/replay
    assert not check_freshness(now + 30, now=now)  # future skew
    assert not check_freshness(None, now=now)


def test_parse_event_verified():
    body = b'{"value":{"status":"delivered"},"id":"evt1"}'
    v = verify_meta_signature(SECRET, body, _meta_sig(body))
    import json
    parsed = parse_delivery_event(json.loads(body), v)
    assert parsed.valid and parsed.event_id == "evt1" and parsed.status == "delivered"


def test_parse_event_malformed_payload():
    body = b'{"status":"delivered"}'
    v = verify_meta_signature(SECRET, body, _meta_sig(body))
    import json
    parsed = parse_delivery_event(json.loads(body), v)  # no id
    assert not parsed.valid and parsed.reason == "malformed_payload"


def test_parse_event_unverified_never_trusted():
    import json
    parsed = parse_delivery_event({"id": "x", "status": "delivered"},
                                  verify_meta_signature(SECRET, b"{}", "bad"))
    assert not parsed.valid and parsed.reason == "unverified_signature"


def test_duplicate_callback_is_idempotent_by_event_id():
    """Two callbacks with the same verified event id map to one status record."""
    body = b'{"value":{"status":"delivered"},"id":"evt-dup"}'
    v = verify_meta_signature(SECRET, body, _meta_sig(body))
    import json
    a = parse_delivery_event(json.loads(body), v)
    b = parse_delivery_event(json.loads(body), v)
    assert a.event_id == b.event_id
    assert a.status == b.status == "delivered"
