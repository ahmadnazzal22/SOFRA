"""Local mock of the FCM HTTP v1 send endpoint.

Why this exists: Firebase's Local Emulator Suite does **not** emulate Cloud
Messaging (firebase-tools issue #4222), and a real FCM round trip needs a
Firebase project, service-account credentials and a device token. This mock
lets the SOFRA backend/tests validate the message payload, the retry policy and
the invalid-token handling offline, with no credentials.

It is a test harness, not a push service: it stores messages in memory and
returns FCM-shaped responses. It never contacts Google.

Run:
    python infrastructure/notifications/mock_fcm_server.py --port 8085

Endpoints:
    POST /v1/projects/{project}/messages:send   FCM send (validated)
    GET  /messages                              sent messages (newest first)
    POST /control/fail-next                     {"count": n, "status": 503}
    POST /control/reset                         clear messages and failures
    GET  /health
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_SEND_PATH = re.compile(r"^/v1/projects/[^/]+/messages:send$")
_PRIORITIES = {"normal", "high"}

STATE_LOCK = threading.Lock()
STATE: dict[str, Any] = {"messages": [], "fail_remaining": 0, "fail_status": 503}


def validate_message(body: Any) -> str | None:
    """Return an error message, or None when the payload is acceptable."""
    if not isinstance(body, dict):
        return "Body must be a JSON object."
    message = body.get("message")
    if not isinstance(message, dict):
        return "Missing message object."
    token = message.get("token")
    if not isinstance(token, str) or not token.strip():
        return "Missing registration token."
    data = message.get("data", {})
    if not isinstance(data, dict):
        return "data must be an object."
    for key, value in data.items():
        if not isinstance(value, str):
            return f"data.{key} must be a string."
    notification = message.get("notification")
    if notification is not None and not isinstance(notification, dict):
        return "notification must be an object."
    if not data and not notification:
        return "A message needs data or a notification."
    if data:
        order_id = data.get("order_id", "")
        if not _UUID.match(order_id):
            return "data.order_id must be a UUID."
        if data.get("status") not in {
            "pending",
            "accepted",
            "preparing",
            "ready",
            "out_for_delivery",
            "delivered",
            "rejected",
            "cancelled",
        }:
            return "data.status is not a known order status."
        deep_link = data.get("deep_link", f"sofra://orders/{order_id}")
        if deep_link != f"sofra://orders/{order_id}":
            return "data.deep_link does not match data.order_id."
    android = message.get("android")
    if android is not None:
        if not isinstance(android, dict):
            return "android must be an object."
        priority = android.get("priority")
        if priority is not None and priority not in _PRIORITIES:
            return "android.priority must be 'normal' or 'high'."
    return None


class _Handler(BaseHTTPRequestHandler):
    server_version = "SofraMockFCM/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return  # keep test output quiet

    def _json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response_only(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        # Be explicit: every response closes the connection, so no client ever
        # waits on a socket this handler has already finished with.
        self.send_header("connection", "close")
        try:
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # The client gave up first; nothing left to send.
            self.close_connection = True
        self.close_connection = True

    def _body(self) -> Any:
        length = int(self.headers.get("content-length") or 0)
        if length <= 0:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._json(200, {"status": "ok"})
            return
        if self.path == "/messages":
            with STATE_LOCK:
                self._json(200, {"messages": list(reversed(STATE["messages"]))})
            return
        self._json(404, {"error": {"code": 404, "message": "Not found."}})

    def do_POST(self) -> None:  # noqa: N802
        # Read the whole request body *before* any response is written. Answering
        # first and closing leaves unread bytes in the receive buffer, and Windows
        # then aborts the connection (WinError 10053/10054) while the client is
        # still reading the response, which surfaced as httpx.ReadError under
        # full-suite load.
        body = self._body()
        if self.path == "/control/reset":
            with STATE_LOCK:
                STATE["messages"].clear()
                STATE["fail_remaining"] = 0
                STATE["fail_status"] = 503
            self._json(200, {"status": "reset"})
            return
        if self.path == "/control/fail-next":
            body = body or {}
            count = body.get("count", 1)
            status = body.get("status", 503)
            if not isinstance(count, int) or count < 0 or status not in (500, 503):
                self._json(400, {"error": {"code": 400, "message": "Bad control."}})
                return
            with STATE_LOCK:
                STATE["fail_remaining"] = count
                STATE["fail_status"] = status
            self._json(200, {"fail_remaining": count})
            return
        if not _SEND_PATH.match(self.path):
            self._json(404, {"error": {"code": 404, "message": "Not found."}})
            return

        with STATE_LOCK:
            if STATE["fail_remaining"] > 0:
                STATE["fail_remaining"] -= 1
                self._json(
                    STATE["fail_status"],
                    {
                        "error": {
                            "code": STATE["fail_status"],
                            "status": "UNAVAILABLE",
                            "message": "Injected transient failure.",
                        }
                    },
                )
                return

        error = validate_message(body)
        if error is not None:
            self._json(
                400,
                {
                    "error": {
                        "code": 400,
                        "status": "INVALID_ARGUMENT",
                        "message": error,
                    }
                },
            )
            return

        name = f"projects/mock/messages/{uuid.uuid4().hex}"
        record = {
            "name": name,
            "received_at": datetime.now(timezone.utc).isoformat(),
            "message": body["message"],
        }
        with STATE_LOCK:
            STATE["messages"].append(record)
        self._json(200, {"name": name})


class MockFcmServer:
    """Context manager that runs the mock on a free loopback port."""

    def __init__(self, port: int = 0) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> MockFcmServer:
        with STATE_LOCK:
            STATE["messages"].clear()
            STATE["fail_remaining"] = 0
            STATE["fail_status"] = 503
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8085)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), _Handler)
    print(f"Mock FCM listening on http://127.0.0.1:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
