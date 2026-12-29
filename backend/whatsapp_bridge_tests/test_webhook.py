from __future__ import annotations

import hashlib
import hmac
import json
import time
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db.session import get_db
from app.api.routes.whatsapp_bridge import router


def _client(monkeypatch, *, duplicate: bool = False):
    secret = "test-webhook-secret-value-which-is-long-enough"
    monkeypatch.setenv("SOFRA_WHATSAPP_WEBHOOK_HMAC_SECRET", secret)
    session = MagicMock()
     session.execute.return_value.scalar_one_or_none.return_value = None if duplicate else "wa:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: session
    return TestClient(app), session, secret


def _signed_headers(raw: bytes, secret: str, event_id: str = "wa:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"):
    timestamp = str(int(time.time()))
    signature = hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("ascii") + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    return {
        "content-type": "application/json",
        "x-sofra-timestamp": timestamp,
        "x-sofra-signature": "sha256=" + signature,
        "x-sofra-event-id": event_id,
    }


def test_signed_webhook_is_persisted_as_metadata_only(monkeypatch) -> None:
    client, session, secret = _client(monkeypatch)
    raw = json.dumps({
        "schema_version": 1,
        "event_id": "wa:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "sender_ref": "b" * 64,
        "message_type": "text",
        "text": "private message body",
        "timestamp": int(time.time()),
        "is_group": False,
    }).encode()
    response = client.post(
        "/integrations/whatsapp/webhook",
        content=raw,
        headers=_signed_headers(raw, secret),
    )
    assert response.status_code == 200
    assert response.json() == {"accepted": True, "duplicate": False, "event_id": "wa:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
    assert "body_sha256" in session.execute.call_args.args[0].text
    assert "private message body" not in str(session.execute.call_args)
    session.commit.assert_called_once()


def test_signed_webhook_is_idempotent(monkeypatch) -> None:
    client, session, secret = _client(monkeypatch, duplicate=True)
    raw = json.dumps({
        "schema_version": 1,
        "event_id": "wa:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "sender_ref": "b" * 64,
        "message_type": "image",
        "text": None,
        "timestamp": int(time.time()),
        "is_group": False,
    }).encode()
    response = client.post(
        "/integrations/whatsapp/webhook",
        content=raw,
        headers=_signed_headers(raw, secret),
    )
    assert response.status_code == 200
    assert response.json()["duplicate"] is True
    session.commit.assert_called_once()


def test_webhook_rejects_invalid_signature(monkeypatch) -> None:
    client, session, secret = _client(monkeypatch)
    raw = b'{"event_id":"wa:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","sender_ref":"hash","message_type":"text","text":"x"}'
    headers = _signed_headers(raw, secret)
    headers["x-sofra-signature"] = "sha256=" + ("0" * 64)
    response = client.post("/integrations/whatsapp/webhook", content=raw, headers=headers)
    assert response.status_code == 401
    session.execute.assert_not_called()
