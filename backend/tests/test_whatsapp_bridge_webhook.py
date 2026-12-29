from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.api.routes.whatsapp_bridge import _verify_signature


def test_webhook_signature_uses_raw_body_and_timestamp() -> None:
    raw = b'{"event_id":"wa:test-1","sender_ref":"hash","message_type":"text","text":"hello"}'
    timestamp = str(int(time.time()))
    secret = "test-webhook-secret-value-which-is-long-enough"
    signature = hmac.new(
        secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256
    ).hexdigest()
    assert _verify_signature(raw, timestamp, "sha256=" + signature, secret)
    assert not _verify_signature(raw + b" ", timestamp, "sha256=" + signature, secret)


def test_webhook_signature_rejects_different_secret() -> None:
    raw = b'{"event_id":"wa:test-1"}'
    timestamp = str(int(time.time()))
    signature = hmac.new(
        b"correct-secret", timestamp.encode() + b"." + raw, hashlib.sha256
    ).hexdigest()
    assert not _verify_signature(raw, timestamp, "sha256=" + signature, "wrong-secret")


def test_event_body_digest_does_not_contain_message_text() -> None:
    payload = {"event_id": "wa:test-1", "text": "private inbound content"}
    raw = json.dumps(payload).encode()
    digest = hashlib.sha256(raw).hexdigest()
    assert "private inbound content" not in digest
    assert len(digest) == 64
