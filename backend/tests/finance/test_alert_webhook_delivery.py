"""Real HTTP alert delivery against a loopback receiver.

The project ships no alert destination, so this test stands up a local HTTP
server on 127.0.0.1 and drives the real dispatcher through ``health()``. It
proves that a configured webhook receives exactly one raise, one 900-second
reminder and one recovery — over a genuine socket, not a stub — and that no
secret or payment datum ever appears in the request.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from app.services.finance import reconciliation_alerts as alerts

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
TOKEN = "local-test-token-not-a-real-secret"


def _status(**overrides: Any) -> dict[str, Any]:
    base = {
        "enabled": True,
        "running": True,
        "paused": False,
        "control_available": True,
        "control": {"paused": False, "version": 3},
        "compliance": {"total": 1, "ok": 1, "not_converged": 0, "stale": 0},
        "backoff": {"consecutive_failures": 0, "next_delay_seconds": None},
        "diagnostics": {
            "lock_release_failures": 0,
            "heartbeat_failures": 0,
            "control_read_failures": 0,
        },
        "last_report": {"status": "completed", "failure_reason": None},
    }
    base.update(overrides)
    return base


class _Receiver:
    """A throwaway HTTP server that records what it is sent."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - stdlib naming
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                owner.bodies.append(json.loads(raw or b"{}"))
                owner.headers.append(
                    {key.lower(): value for key, value in self.headers.items()}
                )
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args: Any) -> None:  # silence the test log
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_Receiver":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/alerts"

    def states(self) -> list[str]:
        return [body.get("state", "") for body in self.bodies]


def test_webhook_receives_raise_reminder_and_recovery_over_http() -> None:
    with _Receiver() as receiver:
        sink = alerts.WebhookAlertSink(receiver.url, token=TOKEN)
        dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=900)

        raised = alerts.health(_status(running=False), now=NOW, dispatcher=dispatcher)
        assert raised["status"] == "critical"
        assert receiver.states() == ["raised"]

        # Same condition inside the reminder window: no second delivery.
        alerts.health(_status(running=False), now=NOW + timedelta(seconds=60),
                      dispatcher=dispatcher)
        assert receiver.states() == ["raised"]

        # Past 900 seconds the still-active alert is reminded exactly once.
        alerts.health(_status(running=False), now=NOW + timedelta(seconds=901),
                      dispatcher=dispatcher)
        assert receiver.states() == ["raised", "reminder"]

        recovered = alerts.health(_status(), now=NOW + timedelta(seconds=1000),
                                  dispatcher=dispatcher)
        assert recovered["status"] == "ok"
        assert receiver.states() == ["raised", "reminder", "resolved"]

    first = receiver.bodies[0]
    assert first["schema"] == alerts.WEBHOOK_PAYLOAD_SCHEMA
    assert first["source"] == alerts.WEBHOOK_SOURCE
    assert first["code"] == "scheduler_not_running"
    assert first["severity"] == alerts.CRITICAL
    assert first["state"] == "raised"
    assert isinstance(first["detail"], dict)
    assert first["occurred_at"].startswith("2026-11-26T12:00:00")


def test_webhook_delivery_carries_the_token_as_a_header_and_no_secrets() -> None:
    with _Receiver() as receiver:
        sink = alerts.WebhookAlertSink(receiver.url, token=TOKEN)
        dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=900)
        alerts.health(_status(running=False), now=NOW, dispatcher=dispatcher)

    assert receiver.headers[0]["authorization"] == f"Bearer {TOKEN}"
    assert receiver.headers[0]["content-type"] == "application/json"
    rendered = json.dumps(receiver.bodies[0])
    for forbidden in ("sk_live", "PAYTABS_SERVER_KEY", "Authorization", TOKEN):
        assert forbidden not in rendered
    # The receiver URL itself must never be echoed into the payload.
    assert "127.0.0.1" not in rendered


def test_webhook_carries_ntfy_topic_headers() -> None:
    """A self-hosted topic URL needs no extra config: urgency travels in headers."""
    with _Receiver() as receiver:
        sink = alerts.WebhookAlertSink(receiver.url, token=TOKEN)
        dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=900)
        alerts.health(_status(running=False), now=NOW, dispatcher=dispatcher)

    headers = receiver.headers[0]
    assert headers["x-title"].startswith("SOFRA finance: ")
    assert len(headers["x-title"]) <= 200
    assert headers["x-priority"] == "5"
    assert headers["x-tags"] == "rotating_light"
    assert headers["x-message"] == "raised: scheduler_not_running (critical)"
    # The JSON body stays the machine-readable source of truth.
    assert receiver.bodies[0]["code"] == "scheduler_not_running"
    assert headers["content-type"] == "application/json"
    # The token belongs to Authorization and to nothing else, including ntfy hints.
    others = {k: v for k, v in headers.items() if k != "authorization"}
    assert TOKEN not in json.dumps(others, ensure_ascii=False)


def test_ntfy_headers_follow_severity() -> None:
    with _Receiver() as receiver:
        sink = alerts.WebhookAlertSink(receiver.url)
        for severity, priority, tags in (
            (alerts.WARNING, "3", "warning"),
            (alerts.INFO, "2", "information_source"),
        ):
            event = alerts.AlertEvent(
                state="raised",
                alert=alerts.Alert(
                    code="refunds_stuck_processing",
                    severity=severity,
                    summary="Refunds have been in processing.",
                    detail={},
                ),
                occurred_at=NOW,
            )
            assert sink.emit(event) is True
            assert receiver.headers[-1]["x-priority"] == priority
            assert receiver.headers[-1]["x-tags"] == tags
        assert TOKEN not in json.dumps(receiver.headers)


@pytest.mark.parametrize(
    "url",
    [
        "",
        "alerts",
        "ftp://127.0.0.1/alerts",
        "http://alerts.example.com/hook",  # plain http off the machine
        "https://user:pass@alerts.example.com/hook",
    ],
)
def test_webhook_url_validation_rejects_unsafe_targets(url: str) -> None:
    with pytest.raises(ValueError):
        alerts.WebhookAlertSink(url)


def test_default_sink_uses_the_configured_webhook(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alerts._cached_webhook_sink.cache_clear()
    with _Receiver() as receiver:
        monkeypatch.setenv(alerts.WEBHOOK_URL_VARIABLE, receiver.url)
        monkeypatch.setenv(alerts.WEBHOOK_TOKEN_VARIABLE, TOKEN)
        dispatcher = alerts.AlertDispatcher(reminder_seconds=900)
        alerts.health(_status(running=False), now=NOW, dispatcher=dispatcher)
        alerts.health(_status(), now=NOW + timedelta(seconds=30), dispatcher=dispatcher)
        assert receiver.states() == ["raised", "resolved"]

    state = alerts.webhook_destination_state()
    assert state["configured"] is True
    assert state["valid"] is True
    assert state["loopback"] is True
    assert state["token_configured"] is True
    assert receiver.url not in json.dumps(state)
    alerts._cached_webhook_sink.cache_clear()
    monkeypatch.delenv(alerts.WEBHOOK_URL_VARIABLE, raising=False)
    monkeypatch.delenv(alerts.WEBHOOK_TOKEN_VARIABLE, raising=False)


def test_invalid_webhook_configuration_degrades_to_the_local_sink(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(alerts.WEBHOOK_URL_VARIABLE, "http://public.example.com/hook")
    assert isinstance(alerts.default_sink(), alerts.LoggingAlertSink)
    state = alerts.webhook_destination_state()
    assert state["configured"] is True
    assert state["valid"] is False
    assert "public.example.com" not in json.dumps(state)


def test_unreachable_endpoint_never_breaks_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A dead receiver must not take down the health endpoint or the scheduler."""
    sink = alerts.WebhookAlertSink("http://127.0.0.1:9/alerts", timeout=0.5)
    dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=900)
    payload = alerts.health(_status(running=False), now=NOW, dispatcher=dispatcher)
    assert payload["status"] == "critical"
    assert [event["state"] for event in payload["events"]] == ["raised"]


class _HangingReceiver:
    """Accepts the connection, then answers far later than the sink timeout."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.delivered: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - stdlib naming
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                time.sleep(owner.delay)
                owner.delivered.append(body.get("state", ""))
                try:
                    self.send_response(204)
                    self.end_headers()
                except OSError:  # the client already gave up
                    pass

            def log_message(self, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_HangingReceiver":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/alerts"


def test_slow_receiver_times_out_without_blocking_health() -> None:
    """The bounded sink timeout, not the receiver, decides how long a call takes."""
    with _HangingReceiver(delay=2.0) as receiver:
        sink = alerts.WebhookAlertSink(receiver.url, timeout=0.5)
        dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=900)

        started = time.monotonic()
        payload = alerts.health(_status(running=False), now=NOW, dispatcher=dispatcher)
        elapsed = time.monotonic() - started

        assert payload["status"] == "critical"
        assert [event["state"] for event in payload["events"]] == ["raised"]
        assert elapsed < 1.5, f"a hung receiver held the caller for {elapsed:.2f}s"
        assert receiver.delivered == []  # the request was abandoned, not awaited


class _FlakyReceiver:
    """Fails the first request with 500, then accepts every later one."""

    def __init__(self) -> None:
        self.attempts = 0
        self.accepted: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - stdlib naming
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                owner.attempts += 1
                if owner.attempts == 1:
                    self.send_response(500)
                    self.end_headers()
                    return
                owner.accepted.append(body.get("state", ""))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_FlakyReceiver":
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/alerts"


def test_reminder_redelivers_after_a_failed_attempt() -> None:
    """Retry is the reminder cycle: no immediate retry, no lost alert.

    ``WebhookAlertSink`` deliberately performs one bounded request per event;
    the dispatcher's reminder is the retry mechanism. A 500 therefore leaves
    the alert active and the next reminder delivers it again.
    """
    with _FlakyReceiver() as receiver:
        sink = alerts.WebhookAlertSink(receiver.url, timeout=2.0)
        dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=60)

        alerts.health(_status(running=False), now=NOW, dispatcher=dispatcher)
        assert receiver.attempts == 1
        assert receiver.accepted == []  # the 500 was not a delivery

        alerts.health(
            _status(running=False),
            now=NOW + timedelta(seconds=30),
            dispatcher=dispatcher,
        )
        assert receiver.attempts == 1, "a failed delivery was retried immediately"

        second = alerts.health(
            _status(running=False),
            now=NOW + timedelta(seconds=61),
            dispatcher=dispatcher,
        )
        assert [event["state"] for event in second["events"]] == ["reminder"]
        assert receiver.attempts == 2
        assert receiver.accepted == ["reminder"]
