import hashlib
import hmac
import json
import time

import httpx

AUTH = {"Authorization": "Bearer test-internal-token-1234567890"}
WAHA_KEY = b"waha-hmac-secret-123"
META_KEY = b"app-secret-123"


def _waha_sig(raw: bytes, key: bytes = WAHA_KEY) -> str:
    return hmac.new(key, raw, hashlib.sha512).hexdigest()


def _meta_sig(raw: bytes) -> str:
    return "sha256=" + hmac.new(META_KEY, raw, hashlib.sha256).hexdigest()


# --------------------------------------------------------------------------- signing


def test_waha_webhook_invalid_signature(waha_client):
    body = {"event": "message", "session": "default", "payload": {"id": "x", "body": "hi"}}
    raw = json.dumps(body).encode()
    r = waha_client.post("/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": "0" * 128})
    assert r.status_code == 403


def test_waha_webhook_missing_signature_rejected(waha_client):
    body = {"event": "message", "session": "default", "payload": {"id": "x"}}
    r = waha_client.post("/webhooks/whatsapp", content=json.dumps(body).encode())
    assert r.status_code == 403


def test_meta_signed_body_rejected_when_provider_is_waha(waha_client):
    body = {"event": "message", "session": "default", "payload": {"id": "x"}}
    raw = json.dumps(body).encode()
    r = waha_client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": _meta_sig(raw)})
    assert r.status_code == 403


def test_waha_signed_body_rejected_when_provider_is_meta(client):
    body = {"event": "message", "session": "default", "payload": {"id": "x"}}
    raw = json.dumps(body).encode()
    r = client.post("/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)})
    assert r.status_code == 403


# ------------------------------------------------------------------------ delivery


def test_waha_webhook_valid_and_duplicate(waha_client):
    body = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-in-1", "from": "962790000000@c.us", "body": "hi", "hasMedia": False},
    }
    raw = json.dumps(body).encode()
    headers = {"X-Webhook-Hmac": _waha_sig(raw)}
    r1 = waha_client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert r1.status_code == 200
    r2 = waha_client.post("/webhooks/whatsapp", content=raw, headers=headers)
    assert r2.status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        rows = conn.execute(
            "SELECT COUNT(*) c FROM webhook_events WHERE event_id='waha-message:waha-in-1'"
        ).fetchone()["c"]
    finally:
        conn.close()
    assert rows == 1


def test_waha_message_event_persists_inbound_message(waha_client):
    body = {
        "event": "message",
        "session": "default",
        "payload": {
            "id": "waha-in-msg-1",
            "from": "962790000000@c.us",
            "body": "مرحبا",
            "hasMedia": False,
        },
    }
    raw = json.dumps(body).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
    ).status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        row = conn.execute(
            "SELECT * FROM messages WHERE id='waha-inbound:waha-in-msg-1'"
        ).fetchone()
        event = conn.execute(
            "SELECT event_type, status, processed_at FROM webhook_events "
            "WHERE event_id='waha-message:waha-in-msg-1'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row["kind"] == "inbound"
    assert row["status"] == "received"
    assert row["attempts"] == 0
    assert row["meta_message_id"] is None
    payload = json.loads(row["payload_json"])
    assert payload["direction"] == "inbound"
    assert payload["provider"] == "waha"
    assert payload["event"] == "message"
    assert payload["session"] == "default"
    assert payload["message"]["body"] == "مرحبا"
    assert event is not None
    assert event["event_type"] == "waha:message"
    assert event["status"] == "processed" and event["processed_at"] is not None


def test_waha_message_any_event_persists_inbound_message(waha_client):
    body = {
        "event": "message.any",
        "session": "default",
        "payload": {
            "id": "waha-in-any-1",
            "from": "962790000000@c.us",
            "body": "hello",
            "hasMedia": False,
        },
    }
    raw = json.dumps(body).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
    ).status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        row = conn.execute(
            "SELECT * FROM messages WHERE id='waha-inbound:waha-in-any-1'"
        ).fetchone()
        event = conn.execute(
            "SELECT event_type, status FROM webhook_events "
            "WHERE event_id='waha-message:waha-in-any-1'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row["status"] == "received"
    assert json.loads(row["payload_json"])["event"] == "message.any"
    assert event is not None
    assert event["event_type"] == "waha:message.any"
    assert event["status"] == "processed"


def test_waha_inbound_replay_and_message_any_duplicate_do_not_duplicate_row(waha_client):
    first = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-in-dup-1", "from": "962790000000@c.us", "body": "hi"},
    }
    replay = {
        "event": "message.any",
        "session": "default",
        "payload": {"id": "waha-in-dup-1", "from": "962790000000@c.us", "body": "changed"},
    }
    for body in (first, first, replay):
        raw = json.dumps(body).encode()
        assert waha_client.post(
            "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
        ).status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        message_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-in-dup-1'"
        ).fetchone()["c"]
        event_count = conn.execute(
            "SELECT COUNT(*) c FROM webhook_events WHERE event_id='waha-message:waha-in-dup-1'"
        ).fetchone()["c"]
        event_type = conn.execute(
            "SELECT event_type FROM webhook_events WHERE event_id='waha-message:waha-in-dup-1'"
        ).fetchone()["event_type"]
        payload = json.loads(
            conn.execute(
                "SELECT payload_json FROM messages WHERE id='waha-inbound:waha-in-dup-1'"
            ).fetchone()["payload_json"]
        )
    finally:
        conn.close()
    assert message_count == 1
    assert event_count == 1
    assert event_type == "waha:message"
    assert payload["event"] == "message"
    assert payload["message"]["body"] == "hi"


def test_waha_from_me_message_any_is_not_stored_as_inbound(waha_client):
    body = {
        "event": "message.any",
        "session": "default",
        "payload": {
            "id": "waha-out-fromme-1",
            "from": "962790000000@c.us",
            "fromMe": True,
            "source": "app",
            "body": "own reply",
        },
    }
    raw = json.dumps(body).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
    ).status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        inbound_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-out-fromme-1'"
        ).fetchone()["c"]
        event = conn.execute(
            "SELECT status, processed_at FROM webhook_events "
            "WHERE event_id='waha-message:waha-out-fromme-1'"
        ).fetchone()
    finally:
        conn.close()
    assert inbound_count == 0
    assert event is not None and event["status"] == "processed"
    assert event["processed_at"] is not None


def test_waha_api_source_message_any_is_not_stored_as_inbound(waha_client):
    body = {
        "event": "message.any",
        "session": "default",
        "payload": {
            "id": "waha-out-api-1",
            "from": "962790000000@c.us",
            "fromMe": False,
            "source": "api",
            "body": "sent via api",
        },
    }
    raw = json.dumps(body).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
    ).status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        inbound_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-out-api-1'"
        ).fetchone()["c"]
        event = conn.execute(
            "SELECT status FROM webhook_events WHERE event_id='waha-message:waha-out-api-1'"
        ).fetchone()
    finally:
        conn.close()
    assert inbound_count == 0
    assert event is not None and event["status"] == "processed"


def test_waha_user_message_with_from_me_false_and_source_app_is_stored(waha_client):
    body = {
        "event": "message",
        "session": "default",
        "payload": {
            "id": "waha-in-user-1",
            "from": "962790000000@c.us",
            "fromMe": False,
            "source": "app",
            "body": "مرحبا",
        },
    }
    raw = json.dumps(body).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
    ).status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        row = conn.execute(
            "SELECT status FROM messages WHERE id='waha-inbound:waha-in-user-1'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None and row["status"] == "received"


def test_waha_idless_message_and_message_any_share_one_identity(waha_client):
    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect, waha_message_identity

    inner = {"from": "962790000000@c.us", "body": "مرحبا", "hasMedia": False}
    identity = waha_message_identity(inner)
    first = {
        "event": "message",
        "session": "default",
        "engine": "GOWS",
        "payload": dict(inner),
    }
    second = {
        "event": "message.any",
        "session": "default",
        "engine": "WEBJS",
        "metadata": {"retry": True},
        "payload": dict(inner),
    }
    for body in (first, second, first):
        raw = json.dumps(body).encode()
        assert waha_client.post(
            "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
        ).status_code == 200

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        event_count = conn.execute(
            "SELECT COUNT(*) c FROM webhook_events WHERE event_id=?",
            (f"waha-message:{identity}",),
        ).fetchone()["c"]
        event_type = conn.execute(
            "SELECT event_type FROM webhook_events WHERE event_id=?",
            (f"waha-message:{identity}",),
        ).fetchone()["event_type"]
        message_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id=?",
            (f"waha-inbound:{identity}",),
        ).fetchone()["c"]
        payload = json.loads(
            conn.execute(
                "SELECT payload_json FROM messages WHERE id=?",
                (f"waha-inbound:{identity}",),
            ).fetchone()["payload_json"]
        )
    finally:
        conn.close()
    assert event_count == 1
    assert event_type == "waha:message"
    assert message_count == 1
    assert payload["event"] == "message"
    assert payload["message"] == inner


def test_waha_concurrent_idless_message_deliveries_stay_idempotent(waha_client):
    import threading
    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect, pending_webhook_events, waha_message_identity

    inner = {"from": "962790000000@c.us", "body": "hi", "hasMedia": False}
    identity = waha_message_identity(inner)
    bodies = []
    for i, event_name in enumerate(("message", "message.any", "message", "message.any")):
        envelope = {
            "event": event_name,
            "session": "default",
            "engine": f"engine-{i % 2}",
            "payload": dict(inner),
        }
        raw = json.dumps(envelope).encode()
        bodies.append((raw, {"X-Webhook-Hmac": _waha_sig(raw)}))

    codes = []
    lock = threading.Lock()

    def deliver(raw, headers):
        response = waha_client.post("/webhooks/whatsapp", content=raw, headers=headers)
        with lock:
            codes.append(response.status_code)

    threads = [threading.Thread(target=deliver, args=body) for body in bodies]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert codes == [200] * len(bodies)

    settings = replace(Settings.from_environment(), provider="waha")
    assert pending_webhook_events(settings.db_path) == 0
    conn = _connect(settings.db_path)
    try:
        event_count = conn.execute(
            "SELECT COUNT(*) c FROM webhook_events WHERE event_id=?",
            (f"waha-message:{identity}",),
        ).fetchone()["c"]
        message_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id=?",
            (f"waha-inbound:{identity}",),
        ).fetchone()["c"]
    finally:
        conn.close()
    assert event_count == 1
    assert message_count == 1


def test_waha_inbound_hmac_accepts_signed_and_rejects_unsigned(waha_client):
    signed = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-in-hmac-ok", "body": "signed"},
    }
    unsigned = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-in-hmac-bad", "body": "unsigned"},
    }
    raw = json.dumps(signed).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
    ).status_code == 200
    assert waha_client.post(
        "/webhooks/whatsapp", content=json.dumps(unsigned).encode()
    ).status_code == 403
    bad_sig = json.dumps(unsigned).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=bad_sig, headers={"X-Webhook-Hmac": "0" * 128}
    ).status_code == 403

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        ok_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-in-hmac-ok'"
        ).fetchone()["c"]
        bad_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-in-hmac-bad'"
        ).fetchone()["c"]
    finally:
        conn.close()
    assert ok_count == 1
    assert bad_count == 0


def test_waha_webhook_requires_hmac_key_even_in_development(monkeypatch, tmp_path):
    from dataclasses import replace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.routes import build_router
    from app.security import RateLimiter
    from app.storage import _connect, init_db

    monkeypatch.setenv("SOFRA_WHATSAPP_DB_PATH", str(tmp_path / "whatsapp.db"))
    monkeypatch.setenv("WAHA_WEBHOOK_HMAC_KEY", "")
    monkeypatch.setenv("SOFRA_WHATSAPP_SECURITY_STRICT", "")
    settings = replace(
        Settings.from_environment(), provider="waha", mock_meta=True, env="development"
    )
    assert settings.waha_webhook_hmac_key == ""

    init_db(settings.db_path)
    app = FastAPI()
    app.include_router(build_router(settings, RateLimiter(10_000)))

    body = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-no-key-1", "body": "must be rejected"},
    }
    raw = json.dumps(body).encode()
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post("/webhooks/whatsapp", content=raw).status_code == 503
        assert c.post(
            "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": "0" * 128}
        ).status_code == 503

    conn = _connect(settings.db_path)
    try:
        messages = conn.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"]
        events = conn.execute("SELECT COUNT(*) c FROM webhook_events").fetchone()["c"]
    finally:
        conn.close()
    assert messages == 0
    assert events == 0


def test_waha_webhook_signature_matrix(waha_client):
    rejected_missing = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-sig-missing-1", "body": "no header"},
    }
    rejected_wrong = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-sig-wrong-1", "body": "bad header"},
    }
    accepted = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-sig-ok-1", "body": "good header"},
    }

    raw_missing = json.dumps(rejected_missing).encode()
    raw_wrong = json.dumps(rejected_wrong).encode()
    raw_ok = json.dumps(accepted).encode()
    assert waha_client.post("/webhooks/whatsapp", content=raw_missing).status_code == 403
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw_wrong, headers={"X-Webhook-Hmac": "0" * 128}
    ).status_code == 403
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw_ok, headers={"X-Webhook-Hmac": _waha_sig(raw_ok)}
    ).status_code == 200

    from dataclasses import replace

    from app.config import Settings
    from app.storage import _connect

    settings = replace(Settings.from_environment(), provider="waha")
    conn = _connect(settings.db_path)
    try:
        missing_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-sig-missing-1'"
        ).fetchone()["c"]
        wrong_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-sig-wrong-1'"
        ).fetchone()["c"]
        ok_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id='waha-inbound:waha-sig-ok-1'"
        ).fetchone()["c"]
    finally:
        conn.close()
    assert missing_count == 0
    assert wrong_count == 0
    assert ok_count == 1


def test_meta_webhook_is_unaffected_by_waha_hmac_requirement(monkeypatch, tmp_path):
    from dataclasses import replace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.routes import build_router
    from app.security import RateLimiter
    from app.storage import _connect, init_db

    monkeypatch.setenv("SOFRA_WHATSAPP_DB_PATH", str(tmp_path / "whatsapp.db"))
    monkeypatch.setenv("WAHA_WEBHOOK_HMAC_KEY", "")
    settings = replace(Settings.from_environment(), provider="meta", mock_meta=True)

    init_db(settings.db_path)
    app = FastAPI()
    app.include_router(build_router(settings, RateLimiter(10_000)))

    body = {"entry": []}
    raw = json.dumps(body).encode()
    meta_sig = "sha256=" + hmac.new(META_KEY, raw, hashlib.sha256).hexdigest()
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post("/webhooks/whatsapp", content=raw).status_code == 403
        assert c.post(
            "/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": meta_sig}
        ).status_code == 200

    conn = _connect(settings.db_path)
    try:
        events = conn.execute("SELECT COUNT(*) c FROM webhook_events").fetchone()["c"]
    finally:
        conn.close()
    assert events >= 1


def test_waha_inbound_processing_failure_is_retryable(monkeypatch, tmp_path):
    from dataclasses import replace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import routes
    from app.config import Settings
    from app.routes import build_router
    from app.security import RateLimiter
    from app.storage import _connect, init_db

    monkeypatch.setenv("SOFRA_WHATSAPP_DB_PATH", str(tmp_path / "whatsapp.db"))
    settings = replace(Settings.from_environment(), provider="waha", mock_meta=True)
    init_db(settings.db_path)
    app = FastAPI()
    app.include_router(build_router(settings, RateLimiter(10_000)))

    body = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-in-retry-1", "from": "962790000000@c.us", "body": "retry"},
    }
    raw = json.dumps(body).encode()
    headers = {"X-Webhook-Hmac": _waha_sig(raw)}
    event_id = "waha-message:waha-in-retry-1"
    message_id = "waha-inbound:waha-in-retry-1"

    original = routes.apply_inbound_message

    def boom(*args, **kwargs):
        raise RuntimeError("simulated inbound storage failure")

    routes.apply_inbound_message = boom
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            assert c.post("/webhooks/whatsapp", content=raw, headers=headers).status_code == 500
    finally:
        routes.apply_inbound_message = original

    conn = _connect(settings.db_path)
    try:
        event_count = conn.execute(
            "SELECT COUNT(*) c FROM webhook_events WHERE event_id=?", (event_id,)
        ).fetchone()["c"]
        message_count = conn.execute(
            "SELECT COUNT(*) c FROM messages WHERE id=?", (message_id,)
        ).fetchone()["c"]
    finally:
        conn.close()
    assert event_count == 0, "failed processing must release the dedup row"
    assert message_count == 0, "failed processing must not leave a partial message"

    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post("/webhooks/whatsapp", content=raw, headers=headers).status_code == 200

    conn = _connect(settings.db_path)
    try:
        event = conn.execute(
            "SELECT status, processed_at FROM webhook_events WHERE event_id=?", (event_id,)
        ).fetchone()
        row = conn.execute("SELECT status FROM messages WHERE id=?", (message_id,)).fetchone()
    finally:
        conn.close()
    assert event is not None and event["status"] == "processed"
    assert event["processed_at"] is not None
    assert row is not None and row["status"] == "received"


def test_waha_inbound_message_is_not_queued_to_worker(waha_client):
    import asyncio
    from dataclasses import replace

    from app.config import Settings
    from app.storage import get_message
    from app.worker import Worker

    body = {
        "event": "message",
        "session": "default",
        "payload": {"id": "waha-in-worker-1", "from": "962790000000@c.us", "body": "hi"},
    }
    raw = json.dumps(body).encode()
    assert waha_client.post(
        "/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)}
    ).status_code == 200

    settings = replace(Settings.from_environment(), provider="waha", mock_meta=True)
    client = RecordingClient()
    asyncio.run(Worker(settings, client)._process_batch())

    assert client.calls == 0
    assert get_message(settings.db_path, "waha-inbound:waha-in-worker-1")["status"] == "received"


def _seed_sent_message(provider_id: str, idempotency_key: str, status: str = "sent") -> tuple:
    from app.config import Settings
    from app.services.message_service import enqueue_message
    from app.storage import update_message

    settings = Settings.from_environment()
    message = enqueue_message(
        settings,
        recipient="+962790000000",
        kind="text",
        payload={"body": "x"},
        idempotency_key=idempotency_key,
    )
    update_message(settings.db_path, message["id"], status=status, meta_message_id=provider_id)
    return settings, message["id"]


def _post_ack(http_client, provider_id: str, ack: int):
    body = {"event": "message.ack", "session": "default", "payload": {"id": provider_id, "ack": ack}}
    raw = json.dumps(body).encode()
    return http_client.post("/webhooks/whatsapp", content=raw, headers={"X-Webhook-Hmac": _waha_sig(raw)})


def test_waha_ack_updates_status(waha_client):
    from app.storage import get_message

    settings, msg_id = _seed_sent_message("waha-provider-id-1", "ack-basic-1")
    assert _post_ack(waha_client, "waha-provider-id-1", 2).status_code == 200
    assert get_message(settings.db_path, msg_id)["status"] == "delivered"


def test_ack_levels_map_correctly(waha_client):
    from app.storage import get_message

    for ack, expected in ((1, "sent"), (2, "delivered"), (3, "read"), (4, "read")):
        settings, msg_id = _seed_sent_message(f"waha-lvl-{ack}", f"ack-level-{ack}")
        assert _post_ack(waha_client, f"waha-lvl-{ack}", ack).status_code == 200
        assert get_message(settings.db_path, msg_id)["status"] == expected, ack


def test_ack_status_is_forward_only(waha_client):
    from app.storage import get_message, update_message_status_by_meta_id

    settings, msg_id = _seed_sent_message("waha-fwd-1", "fwd-1")
    assert update_message_status_by_meta_id(settings.db_path, "waha-fwd-1", "read") is True
    assert update_message_status_by_meta_id(settings.db_path, "waha-fwd-1", "delivered") is False
    assert update_message_status_by_meta_id(settings.db_path, "waha-fwd-1", "read") is False
    assert _post_ack(waha_client, "waha-fwd-1", 2).status_code == 200
    assert get_message(settings.db_path, msg_id)["status"] == "read"


def test_late_failed_ack_cannot_drop_read(waha_client):
    from app.storage import get_message

    settings, msg_id = _seed_sent_message("waha-late-fail-1", "late-fail-1", status="read")
    assert _post_ack(waha_client, "waha-late-fail-1", -1).status_code == 200
    assert get_message(settings.db_path, msg_id)["status"] == "read"


def test_late_failed_ack_cannot_drop_delivered(waha_client):
    from app.storage import get_message

    settings, msg_id = _seed_sent_message("waha-late-fail-2", "late-fail-2", status="delivered")
    assert _post_ack(waha_client, "waha-late-fail-2", -1).status_code == 200
    assert get_message(settings.db_path, msg_id)["status"] == "delivered"


def test_genuine_failure_is_still_recorded_before_delivery(waha_client):
    from app.storage import get_message

    settings, msg_id = _seed_sent_message("waha-real-fail-1", "real-fail-1", status="sent")
    assert _post_ack(waha_client, "waha-real-fail-1", -1).status_code == 200
    assert get_message(settings.db_path, msg_id)["status"] == "failed"


def test_dedup_happens_before_status_update(waha_client):
    """A replayed identical ack must be rejected before it can touch the row."""
    from app.storage import get_message, update_message

    settings, msg_id = _seed_sent_message("waha-dedup-1", "dedup-1")
    assert _post_ack(waha_client, "waha-dedup-1", 2).status_code == 200
    assert get_message(settings.db_path, msg_id)["status"] == "delivered"

    # Force the row forward, then replay the already-processed ack=2 event.
    update_message(settings.db_path, msg_id, status="read")
    assert _post_ack(waha_client, "waha-dedup-1", 2).status_code == 200
    assert get_message(settings.db_path, msg_id)["status"] == "read"


def test_webhook_processing_failure_is_retryable():
    from dataclasses import replace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import routes
    from app.config import Settings
    from app.routes import build_router
    from app.security import RateLimiter
    from app.storage import _connect, init_db

    settings = replace(Settings.from_environment(), provider="waha", mock_meta=True)
    init_db(settings.db_path)
    app = FastAPI()
    app.include_router(build_router(settings, RateLimiter(10_000)))

    body = {"event": "message.ack", "session": "default", "payload": {"id": "waha-retry-1", "ack": 2}}
    raw = json.dumps(body).encode()
    headers = {"X-Webhook-Hmac": _waha_sig(raw)}
    event_id = "waha-ack:waha-retry-1:2"

    original = routes.apply_status_update

    def boom(*args, **kwargs):
        raise RuntimeError("simulated storage failure")

    routes.apply_status_update = boom
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            assert c.post("/webhooks/whatsapp", content=raw, headers=headers).status_code == 500
    finally:
        routes.apply_status_update = original

    conn = _connect(settings.db_path)
    try:
        left = conn.execute("SELECT COUNT(*) c FROM webhook_events WHERE event_id=?", (event_id,)).fetchone()["c"]
    finally:
        conn.close()
    assert left == 0, "failed processing must release the dedup row"

    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post("/webhooks/whatsapp", content=raw, headers=headers).status_code == 200

    conn = _connect(settings.db_path)
    try:
        row = conn.execute(
            "SELECT status, processed_at FROM webhook_events WHERE event_id=?", (event_id,)
        ).fetchone()
    finally:
        conn.close()
    assert row is not None and row["status"] == "processed" and row["processed_at"] is not None


# --------------------------------------------------------------------- waha client


def test_waha_client_mock_send():
    import asyncio

    from app.config import Settings
    from app.waha_client import WahaClient

    settings = Settings.from_environment()
    client = WahaClient(settings)
    result = asyncio.run(client.send_text("+962790000000", "hello"))
    assert result.waha_message_id.startswith("waha-mock-")


def test_waha_client_http_request(monkeypatch):
    monkeypatch.setenv("SOFRA_WHATSAPP_MOCK_META", "false")
    monkeypatch.setenv("WAHA_BASE_URL", "http://waha.test")
    monkeypatch.setenv("WAHA_API_KEY", "secret-key")
    monkeypatch.setenv("SOFRA_WHATSAPP_PROVIDER", "waha")
    from app.config import Settings
    from app.waha_client import WahaClient

    settings = Settings.from_environment()
    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["json"] = json.loads(request.content.decode())
        return httpx.Response(200, json={"id": "waha-123"})

    transport = httpx.MockTransport(handler)
    waha = WahaClient(settings, transport=transport)
    import asyncio

    result = asyncio.run(waha.send_text("+962790000000", "hello"))
    assert result.waha_message_id == "waha-123"
    assert captured["url"].endswith("/api/sendText")
    assert captured["headers"].get("x-api-key") == "secret-key"
    assert captured["json"]["chatId"] == "962790000000@c.us"
    assert captured["json"]["text"] == "hello"


def test_waha_send_result_exposes_meta_message_id():
    from app.waha_client import WahaSendResult

    result = WahaSendResult(waha_message_id="waha-abc-1")
    assert result.meta_message_id == "waha-abc-1"


# ------------------------------------------------------------- worker / outbox paths


def _fresh_settings(monkeypatch, tmp_path, **overrides):
    from dataclasses import replace

    from app.config import Settings
    from app.storage import init_db

    monkeypatch.setenv("SOFRA_WHATSAPP_WORKER_ENABLED", "false")
    seen = set()

    def make():
        settings = replace(
            Settings.from_environment(),
            db_path=tmp_path / "worker.db",
            worker_enabled=False,
            **overrides,
        )
        if "db" not in seen:
            init_db(settings.db_path)
            seen.add("db")
        return settings

    return make


class RecordingClient:
    def __init__(self):
        self.calls = 0

    async def send_text(self, recipient, body, preview_url=False):
        from app.waha_client import WahaSendResult

        self.calls += 1
        return WahaSendResult(waha_message_id=f"rec-{self.calls}")

    async def send_template(self, *args, **kwargs):
        from app.waha_client import WahaSendResult

        self.calls += 1
        return WahaSendResult(waha_message_id=f"rec-{self.calls}")


def _enqueue(settings, key: str) -> str:
    from app.services.message_service import enqueue_message

    return enqueue_message(
        settings, recipient="+962790000000", kind="text", payload={"body": "x"}, idempotency_key=key
    )["id"]


def _age_message(settings, msg_id: str, seconds: int = 3600) -> None:
    from app.storage import _connect

    conn = _connect(settings.db_path)
    try:
        conn.execute("UPDATE messages SET created_at=? WHERE id=?", (time.time() - seconds, msg_id))
        conn.commit()
    finally:
        conn.close()


def test_worker_waha_mock_marks_sent(monkeypatch, tmp_path):
    import asyncio

    from app.storage import get_message
    from app.waha_client import WahaClient
    from app.worker import Worker

    make = _fresh_settings(monkeypatch, tmp_path, mock_meta=True, provider="waha")
    settings = make()
    msg_id = _enqueue(settings, "waha-mock-sent-1")

    worker = Worker(settings, WahaClient(settings))
    asyncio.run(worker._process_batch())

    row = get_message(settings.db_path, msg_id)
    assert row["status"] == "sent"
    assert row["meta_message_id"].startswith("waha-mock-")


def test_real_send_requires_explicit_switch(monkeypatch, tmp_path):
    import asyncio

    from app.storage import get_message
    from app.worker import Worker

    make = _fresh_settings(monkeypatch, tmp_path, mock_meta=False, real_send_enabled=False)
    settings = make()
    msg_id = _enqueue(settings, "guard-off-1")
    client = RecordingClient()
    worker = Worker(settings, client)
    asyncio.run(worker._process_batch())

    assert client.calls == 0
    row = get_message(settings.db_path, msg_id)
    assert row["status"] == "queued" and row["attempts"] == 0


def test_real_send_holds_stale_backlog(monkeypatch, tmp_path):
    """Disabling mock must not flush messages queued while mock was on."""
    import asyncio

    from app.storage import get_message
    from app.worker import Worker

    make = _fresh_settings(monkeypatch, tmp_path, mock_meta=False, real_send_enabled=True)
    settings = make()
    msg_id = _enqueue(settings, "guard-stale-1")
    _age_message(settings, msg_id, seconds=3600)

    client = RecordingClient()
    worker = Worker(settings, client)
    reason = worker.real_send_blocked_reason(get_message(settings.db_path, msg_id))
    assert reason == "stale_backlog_message"

    asyncio.run(worker._process_batch())
    assert client.calls == 0
    row = get_message(settings.db_path, msg_id)
    assert row["status"] == "queued" and row["attempts"] == 0


def test_real_send_allows_fresh_message_when_armed(monkeypatch, tmp_path):
    import asyncio

    from app.storage import get_message
    from app.worker import Worker

    make = _fresh_settings(monkeypatch, tmp_path, mock_meta=False, real_send_enabled=True)
    settings = make()
    client = RecordingClient()
    worker = Worker(settings, client)
    msg_id = _enqueue(settings, "guard-fresh-1")  # created after worker start

    asyncio.run(worker._process_batch())
    assert client.calls == 1
    assert get_message(settings.db_path, msg_id)["status"] == "sent"


def test_mock_mode_ignores_real_send_guard(monkeypatch, tmp_path):
    import asyncio

    from app.storage import get_message
    from app.worker import Worker

    make = _fresh_settings(monkeypatch, tmp_path, mock_meta=True, real_send_enabled=False)
    settings = make()
    msg_id = _enqueue(settings, "guard-mock-1")
    _age_message(settings, msg_id, seconds=3600)

    client = RecordingClient()
    worker = Worker(settings, client)
    asyncio.run(worker._process_batch())

    assert client.calls == 1
    assert get_message(settings.db_path, msg_id)["status"] == "sent"


def test_unexpected_exception_respects_max_attempts(monkeypatch, tmp_path):
    import asyncio

    from app.storage import _connect, get_message, update_message
    from app.worker import Worker

    make = _fresh_settings(monkeypatch, tmp_path, mock_meta=True)
    settings = make()
    msg_id = _enqueue(settings, "unexpected-1")
    update_message(settings.db_path, msg_id, attempts=settings.max_attempts - 1, status="queued")

    class BrokenClient:
        async def send_text(self, recipient, body, preview_url=False):
            raise AttributeError("simulated programming error")

        async def send_template(self, *args, **kwargs):
            raise AttributeError("simulated programming error")

    worker = Worker(settings, BrokenClient())
    asyncio.run(worker._process_batch())

    row = get_message(settings.db_path, msg_id)
    assert row["status"] == "dead_letter"
    assert row["attempts"] == settings.max_attempts

    conn = _connect(settings.db_path)
    try:
        count = conn.execute("SELECT COUNT(*) AS c FROM dead_letters").fetchone()["c"]
    finally:
        conn.close()
    assert count >= 1
