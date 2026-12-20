"""Tests for the offline FCM v1 mock used when no device/credentials exist.

These prove the *payload contract* and the *retry/invalid-token* behaviour that
a future push adapter must satisfy. They do not prove delivery to a device.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import httpx
import pytest

MODULE = (
    Path(__file__).resolve().parents[2]
    / "infrastructure"
    / "notifications"
    / "mock_fcm_server.py"
)
_spec = importlib.util.spec_from_file_location("mock_fcm", MODULE)
mock_fcm = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(mock_fcm)

ORDER_ID = str(uuid.uuid4())


def message(**overrides) -> dict:
    data = {
        "type": "order_status",
        "order_id": ORDER_ID,
        "status": "out_for_delivery",
        "deep_link": f"sofra://orders/{ORDER_ID}",
    }
    payload = {
        "message": {
            "token": "device-token-123",
            "notification": {"title": "طلبك في الطريق", "body": "المندوب قريب"},
            "data": data,
            "android": {"priority": "high"},
        }
    }
    if overrides:
        payload["message"].update(overrides)
    return payload


@pytest.fixture
def fcm():
    with mock_fcm.MockFcmServer() as server:
        yield server


def send(server, body):
    return httpx.post(
        f"{server.url}/v1/projects/sofra-test/messages:send", json=body, timeout=5
    )


def test_accepts_a_valid_order_status_message(fcm) -> None:
    response = send(fcm, message())
    assert response.status_code == 200, response.text
    assert response.json()["name"].startswith("projects/mock/messages/")

    stored = httpx.get(f"{fcm.url}/messages", timeout=5).json()["messages"]
    assert len(stored) == 1
    assert stored[0]["message"]["data"]["order_id"] == ORDER_ID
    assert stored[0]["message"]["notification"]["title"] == "طلبك في الطريق"


def test_data_only_message_is_accepted(fcm) -> None:
    body = message()
    del body["message"]["notification"]
    response = send(fcm, body)
    assert response.status_code == 200, response.text


@pytest.mark.parametrize(
    "mutate",
    [
        lambda body: body["message"].pop("token"),
        lambda body: body["message"].update(token=""),
        lambda body: body["message"]["data"].update(order_id="not-a-uuid"),
        lambda body: body["message"]["data"].update(status="teleported"),
        lambda body: body["message"]["data"].update(quantity=3),
        lambda body: body["message"]["data"].update(
            deep_link="sofra://orders/another-order"
        ),
        lambda body: body["message"].update(android={"priority": "urgent"}),
        lambda body: body["message"].update(data={}, notification=None),
        lambda body: body["message"].update(notification="not-an-object"),
    ],
)
def test_rejects_invalid_payloads(fcm, mutate) -> None:
    body = message()
    mutate(body)
    response = send(fcm, body)
    assert response.status_code == 400
    assert response.json()["error"]["status"] == "INVALID_ARGUMENT"
    assert httpx.get(f"{fcm.url}/messages", timeout=5).json()["messages"] == []


def test_injected_transient_failures_allow_a_retry_policy(fcm) -> None:
    httpx.post(f"{fcm.url}/control/fail-next", json={"count": 2}, timeout=5)
    assert send(fcm, message()).status_code == 503
    assert send(fcm, message()).status_code == 503
    assert send(fcm, message()).status_code == 200
    assert len(httpx.get(f"{fcm.url}/messages", timeout=5).json()["messages"]) == 1


def test_transient_failures_with_large_bodies_never_abort_the_connection(fcm) -> None:
    """Regression: the 503 path used to answer before reading the request body.

    Answering first and closing afterwards leaves unread bytes in the socket
    receive buffer; Windows then aborts the connection (WinError 10053/10054) while
    the client is still reading the response, which surfaced as httpx.ReadError
    under full-suite load. A padded body makes the window wide enough that the
    old handler failed this loop within a few iterations.
    """
    body = message()
    body["message"]["data"]["padding"] = "x" * 16_000

    for _ in range(30):
        assert (
            httpx.post(
                f"{fcm.url}/control/fail-next", json={"count": 1}, timeout=5
            ).status_code
            == 200
        )
        assert send(fcm, body).status_code == 503
        assert send(fcm, body).status_code == 200

    stored = httpx.get(f"{fcm.url}/messages", timeout=5).json()["messages"]
    assert len(stored) == 30


def test_reset_clears_state(fcm) -> None:
    assert send(fcm, message()).status_code == 200
    httpx.post(f"{fcm.url}/control/reset", timeout=5)
    assert httpx.get(f"{fcm.url}/messages", timeout=5).json()["messages"] == []


def test_health_endpoint(fcm) -> None:
    assert httpx.get(f"{fcm.url}/health", timeout=5).json() == {"status": "ok"}
