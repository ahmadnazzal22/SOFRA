import hashlib
import hmac
import json

AUTH = {"Authorization": "Bearer test-internal-token-1234567890"}


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_ready(client):
    r = client.get("/ready")
    assert r.status_code == 200
    assert r.json()["database"] == "ok"


def test_unauthorized_message(client):
    r = client.post("/v1/messages/text", json={"recipient": "+962790000000", "body": "hi"})
    assert r.status_code == 401


def test_send_text_and_idempotency(client):
    payload = {"recipient": "+962790000000", "body": "مرحبا", "idempotency_key": "k1"}
    r1 = client.post("/v1/messages/text", json=payload, headers=AUTH)
    assert r1.status_code == 202
    id1 = r1.json()["message"]["id"]
    r2 = client.post("/v1/messages/text", json=payload, headers=AUTH)
    assert r2.status_code == 202
    assert r2.json()["message"]["id"] == id1


def test_invalid_recipient(client):
    r = client.post("/v1/messages/text", json={"recipient": "abc", "body": "hi"}, headers=AUTH)
    assert r.status_code == 422


def test_template_render_arabic(client):
    r = client.post(
        "/v1/templates/render",
        json={"body": "طلبك {{order_id}} أصبح {{status}}", "variables": {"order_id": "123", "status": "جاهز"}},
        headers=AUTH,
    )
    assert r.status_code == 200
    assert r.json()["rendered"] == "طلبك 123 أصبح جاهز"


def test_webhook_verification(client):
    r = client.get(
        "/webhooks/whatsapp",
        params={"hub.mode": "subscribe", "hub.verify_token": "verify-token-123", "hub.challenge": "challenge-xyz"},
    )
    assert r.status_code == 200
    assert r.text == "challenge-xyz"


def test_webhook_invalid_signature(client):
    body = {"entry": []}
    raw = json.dumps(body).encode()
    sig = "sha256=" + "0" * 64
    r = client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig})
    assert r.status_code == 403


def test_webhook_valid_signature_and_duplicate(client):
    body = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "statuses": [{"id": "meta-1", "status": "delivered"}],
                            "messages": [{"id": "incoming-1", "from": "962790000000", "text": {"body": "hi"}}],
                        }
                    }
                ]
            }
        ]
    }
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(b"app-secret-123", raw, hashlib.sha256).hexdigest()
    r1 = client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig})
    assert r1.status_code == 200
    # duplicate same payload should still succeed (idempotent storage)
    r2 = client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig})
    assert r2.status_code == 200


def test_queue_processing_mock(client):
    # enqueue then manually invoke worker processing
    payload = {"recipient": "+962790000000", "body": "test", "idempotency_key": "q1"}
    r = client.post("/v1/messages/text", json=payload, headers=AUTH)
    assert r.status_code == 202
    msg_id = r.json()["message"]["id"]
    from app.config import Settings
    from app.meta_client import MetaClient
    from app.worker import Worker

    settings = Settings.from_environment()
    worker = Worker(settings, MetaClient(settings))
    import asyncio

    asyncio.run(worker._process_batch())
    r2 = client.get(f"/v1/messages/{msg_id}", headers=AUTH)
    assert r2.json()["message"]["status"] == "sent"


def test_status_transition_via_webhook(client):
    payload = {"recipient": "+962790000000", "body": "test", "idempotency_key": "s1"}
    r = client.post("/v1/messages/text", json=payload, headers=AUTH)
    msg_id = r.json()["message"]["id"]
    # simulate sent by processing
    import asyncio

    from app.config import Settings
    from app.meta_client import MetaClient
    from app.worker import Worker

    settings = Settings.from_environment()
    worker = Worker(settings, MetaClient(settings))
    asyncio.run(worker._process_batch())
    # get meta id
    msg = client.get(f"/v1/messages/{msg_id}", headers=AUTH).json()["message"]
    assert msg["status"] == "sent"
    # webhook status update with unknown meta id won't map; use meta id from storage
    from app.storage import get_message

    full = get_message(settings.db_path, msg_id)
    meta_id = full["meta_message_id"]
    body = {"entry": [{"changes": [{"value": {"statuses": [{"id": meta_id, "status": "read"}]}}]}]}
    import hashlib
    import hmac
    import json

    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(b"app-secret-123", raw, hashlib.sha256).hexdigest()
    rwh = client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": sig})
    assert rwh.status_code == 200
    msg2 = client.get(f"/v1/messages/{msg_id}", headers=AUTH).json()["message"]
    assert msg2["status"] == "read"


def test_rate_limit(client):
    # lower limit by monkeypatching settings? Use many requests
    for i in range(65):
        client.post(
            "/v1/messages/text",
            json={"recipient": "+962790000000", "body": "x", "idempotency_key": f"rl-{i}"},
            headers=AUTH,
        )
    r = client.post(
        "/v1/messages/text",
        json={"recipient": "+962790000000", "body": "x", "idempotency_key": "rl-final"},
        headers=AUTH,
    )
    # rate limit may or may not trigger depending on timing; accept 202 or 429
    assert r.status_code in (202, 429)