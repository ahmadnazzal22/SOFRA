from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_health_and_request_id() -> None:
    with TestClient(app) as client:
        response = client.get("/health", headers={"X-Request-ID": "phase4-test-id"})
    assert response.status_code == 200
    assert response.headers["x-request-id"] == "phase4-test-id"
    assert response.headers["x-correlation-id"] == "phase4-test-id"


def test_ready_in_test_mode() -> None:
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_metrics_endpoint() -> None:
    with TestClient(app) as client:
        client.get("/health")
        response = client.get("/metrics")
    assert response.status_code == 200
    assert "sofra_http_requests_total" in response.text
    assert "sofra_http_request_duration_seconds" in response.text