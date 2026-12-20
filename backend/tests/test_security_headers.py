"""Regression coverage for baseline security headers on the FastAPI origin.

The Next.js header test covers pages only; this test proves the API service sets
its own defensive headers on both success and error responses.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_api_security_headers_on_success() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    headers = response.headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"


def test_api_security_headers_on_error() -> None:
    with TestClient(app) as client:
        # A missing route exercises the framework error path without touching
        # the application database (which is disabled during tests).
        response = client.get("/__missing_route__")

    assert response.status_code == 404
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
