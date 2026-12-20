"""WhatsApp transport, proven against a local WhatsApp server stand-in.

``test_whatsapp_outbox.py`` monkeypatches ``enqueue_text``, so the HTTP layer
that actually leaves the process was never exercised. These tests start a real
loopback HTTP server that speaks the same contract as
``sofra-whatsapp-server`` (``POST /v1/messages/text``, ``POST
/v1/messages/template``, ``GET /health`` with a bearer internal token) and drive
the production client and outbox worker against it.

What this proves locally: the request shape, the internal token, the failure and
retry semantics, and that the SQLite outbox only reports ``sent`` after the
server answered 2xx. What it cannot prove, and does not claim: that Meta
accepted the message — that needs real Meta credentials and an owned number.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.services import whatsapp_outbox, whatsapp_server_client


class _FakeWhatsAppServer(BaseHTTPRequestHandler):
    received: list[dict[str, object]] = []
    status = 202

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        type(self).received.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "content_type": self.headers.get("Content-Type"),
                "body": json.loads(raw),
            }
        )
        self.send_response(type(self).status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self.send_response(200 if self.path == "/health" else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        """Silence the default stderr access log."""


@pytest.fixture()
def fake_server(monkeypatch: pytest.MonkeyPatch):
    _FakeWhatsAppServer.received = []
    _FakeWhatsAppServer.status = 202
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeWhatsAppServer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[0], server.server_address[1]
    monkeypatch.setenv("SOFRA_WHATSAPP_SERVER_URL", f"http://{host}:{port}")
    monkeypatch.setenv(
        "SOFRA_WHATSAPP_INTERNAL_TOKEN", "local-internal-token-0123456789"
    )
    try:
        yield _FakeWhatsAppServer
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_text_request_shape_reaches_the_server(fake_server) -> None:
    assert whatsapp_server_client.enqueue_text(
        recipient="+962700000000",
        body="طلبك قيد التحضير",
        idempotency_key="order:1:accepted",
        correlation_id="corr-1",
    )

    assert len(fake_server.received) == 1
    call = fake_server.received[0]
    assert call["path"] == "/v1/messages/text"
    assert call["authorization"] == "Bearer local-internal-token-0123456789"
    assert call["content_type"] == "application/json"
    assert call["body"] == {
        "recipient": "+962700000000",
        "body": "طلبك قيد التحضير",
        "idempotency_key": "order:1:accepted",
        "correlation_id": "corr-1",
    }


def test_template_request_shape_reaches_the_server(fake_server) -> None:
    assert whatsapp_server_client.enqueue_template(
        recipient="+962700000000",
        template_name="order_accepted",
        variables={"order_id": "abc", "store": "سُفرة"},
    )

    call = fake_server.received[0]
    assert call["path"] == "/v1/messages/template"
    assert call["body"] == {
        "recipient": "+962700000000",
        "template_name": "order_accepted",
        "language": "ar",
        "variables": {"order_id": "abc", "store": "سُفرة"},
    }


def test_unconfigured_transport_never_calls_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOFRA_WHATSAPP_SERVER_URL", "http://127.0.0.1:1")
    monkeypatch.delenv("SOFRA_WHATSAPP_INTERNAL_TOKEN", raising=False)

    assert whatsapp_server_client.enqueue_text(recipient="+1", body="x") is False
    assert whatsapp_server_client.health() is False


def test_server_error_is_reported_as_failure(fake_server) -> None:
    fake_server.status = 503
    assert whatsapp_server_client.enqueue_text(recipient="+1", body="x") is False


def test_unreachable_server_is_reported_as_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOFRA_WHATSAPP_SERVER_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("SOFRA_WHATSAPP_INTERNAL_TOKEN", "token")
    assert whatsapp_server_client.enqueue_text(recipient="+1", body="x") is False


def test_outbox_reports_sent_only_after_the_server_answered(
    mock_whatsapp_db, fake_server
) -> None:
    """The production client, not a stub, drives the outbox to ``sent``."""

    outbox_id = whatsapp_outbox.enqueue("text", {"recipient": "+962700000000", "body": "hi"})
    with whatsapp_outbox._LOCK:
        conn = whatsapp_outbox._connect()
        row = conn.execute("SELECT * FROM outbox WHERE id=?", (outbox_id,)).fetchone()
        conn.close()

    whatsapp_outbox._process_one(row)

    with whatsapp_outbox._LOCK:
        conn = whatsapp_outbox._connect()
        status = conn.execute(
            "SELECT status FROM outbox WHERE id=?", (outbox_id,)
        ).fetchone()["status"]
        conn.close()

    assert status == "sent"
    assert [call["path"] for call in fake_server.received] == ["/v1/messages/text"]


def test_outbox_keeps_retrying_when_the_server_rejects(mock_whatsapp_db, fake_server) -> None:
    fake_server.status = 500
    outbox_id = whatsapp_outbox.enqueue("text", {"recipient": "+962700000000", "body": "hi"})
    with whatsapp_outbox._LOCK:
        conn = whatsapp_outbox._connect()
        row = conn.execute("SELECT * FROM outbox WHERE id=?", (outbox_id,)).fetchone()
        conn.close()

    whatsapp_outbox._process_one(row)

    with whatsapp_outbox._LOCK:
        conn = whatsapp_outbox._connect()
        stored = conn.execute(
            "SELECT status, attempts, next_attempt_at FROM outbox WHERE id=?",
            (outbox_id,),
        ).fetchone()
        conn.close()

    assert stored["status"] == "pending"
    assert stored["attempts"] == 1
    assert stored["next_attempt_at"] is not None
    assert len(fake_server.received) == 1


@pytest.fixture()
def mock_whatsapp_db(monkeypatch: pytest.MonkeyPatch):
    fd, name = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    path = Path(name)
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()
    monkeypatch.setattr(whatsapp_outbox, "_DB_PATH", path)
    whatsapp_outbox.init_outbox()
    yield path
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(path) + suffix)
        if candidate.exists():
            candidate.unlink()
