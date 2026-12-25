"""Baseline hardening headers and the CORS policy of the public API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_every_response_carries_the_hardening_headers(client: TestClient) -> None:
    """A health check and rejected requests all get the same baseline."""

    for response in (
        client.get("/health"),
        client.post("/health"),  # 405: a rejected method is covered too
        client.get("/does-not-exist"),  # 404
    ):
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["Cross-Origin-Resource-Policy"] == "cross-origin"


def test_hsts_is_only_sent_over_https(client: TestClient) -> None:
    """A cleartext request must not be pinned to HTTPS by the browser."""

    plain = client.get("/health")
    assert "Strict-Transport-Security" not in plain.headers

    forwarded = client.get("/health", headers={"x-forwarded-proto": "https"})
    assert forwarded.headers["Strict-Transport-Security"].startswith("max-age=")


def test_per_user_responses_are_not_cacheable(client: TestClient) -> None:
    """ZAP flagged cacheable API responses; per-user ones must be no-store."""

    # A request carrying a credential can return data for one user only.
    authenticated = client.get("/health", headers={"Authorization": "Bearer x"})
    assert authenticated.headers.get("Cache-Control") == "no-store"

    # A private prefix is marked even before authentication decides the outcome.
    # (The paths do not exist, so no database session is opened.)
    for path in (
        "/auth/does-not-exist",
        "/partner/does-not-exist",
        "/admin/does-not-exist",
    ):
        response = client.get(path)
        assert response.headers.get("Cache-Control") == "no-store", path

    # ``/orders/{id}`` exists, so only a method that has no route can exercise
    # the prefix without opening a database session in this header-only test.
    orders_prefix = client.post("/orders/does-not-exist")
    assert orders_prefix.headers.get("Cache-Control") == "no-store"

    # A path that only shares a prefix's letters is not private.
    lookalike = client.get("/authlookalike")
    assert "Cache-Control" not in lookalike.headers

    # Public catalogue data stays cacheable: no policy is imposed on it.
    public = client.get("/health")
    assert "Cache-Control" not in public.headers


def test_cors_is_an_explicit_allowlist(client: TestClient) -> None:
    """The dashboard origin is allowed; an unknown origin gets no grant."""

    allowed = client.options(
        "/catalog/search",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"

    blocked = client.options(
        "/catalog/search",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in blocked.headers
