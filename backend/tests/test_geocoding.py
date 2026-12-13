"""Geocoding proxy tests: mocked upstream, no live network calls."""

from __future__ import annotations

import httpx
import pytest


def _mock_transport(monkeypatch, payload, status_code=200):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["params"] = dict(request.url.params)
        seen["ua"] = request.headers.get("user-agent")
        return httpx.Response(status_code, json=payload)

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def client_factory(*args, **kwargs):
        kwargs.pop("timeout", None)
        return real_client(transport=transport, timeout=5.0, **kwargs)

    monkeypatch.setattr(httpx, "Client", client_factory)
    # Skip the 1.1s Nominatim rate limiter in tests.
    monkeypatch.setattr(
        "app.services.geocoding._limiter",
        type("NoWait", (), {"wait": staticmethod(lambda: None)})(),
    )
    return seen


def test_search_parses_provider_results_and_filters_to_jordan(monkeypatch):
    seen = _mock_transport(
        monkeypatch,
        [
            {
                "display_name": "الزرقاء, الأردن",
                "lat": "32.0728",
                "lon": "36.0880",
                "class": "place",
                "type": "city",
                "importance": 0.9,
            },
            {"lat": "not-a-number", "lon": "36.0"},
        ],
    )
    from app.services import geocoding

    results = geocoding.search("الزرقاء", limit=5)
    assert len(results) == 1
    assert results[0].latitude == 32.0728
    assert results[0].longitude == 36.0880
    assert seen["params"]["countrycodes"] == "jo"
    assert seen["params"]["q"] == "الزرقاء"


def test_search_rejects_short_query():
    from fastapi import HTTPException

    from app.services import geocoding

    with pytest.raises(HTTPException) as exc:
        geocoding.search("ز")
    assert exc.value.status_code == 422


def test_reverse_returns_nearest_named_place(monkeypatch):
    _mock_transport(
        monkeypatch,
        {
            "display_name": "حي رمزي, الزرقاء, الأردن",
            "lat": "32.0725",
            "lon": "36.0879",
            "class": "highway",
            "type": "tertiary",
        },
    )
    from app.services import geocoding

    result = geocoding.reverse(32.0728, 36.0880)
    assert result is not None
    assert result.display_name.startswith("حي رمزي")


def test_reverse_returns_none_when_provider_has_no_name(monkeypatch):
    _mock_transport(monkeypatch, {"error": "Unable to geocode"})
    from app.services import geocoding

    assert geocoding.reverse(0.0, 0.0) is None


def test_upstream_failure_maps_to_503(monkeypatch):
    _mock_transport(monkeypatch, {"error": "busy"}, status_code=429)
    from fastapi import HTTPException

    from app.services import geocoding

    with pytest.raises(HTTPException) as exc:
        geocoding.search("Zarqa")
    assert exc.value.status_code == 503


def test_geocode_routes_require_authentication():
    httpx = pytest.importorskip("httpx")
    del httpx
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/geocode/search", params={"q": "الزرقاء"})
        assert response.status_code in (401, 403)
        response = client.get(
            "/geocode/reverse",
            params={"latitude": 32.0728, "longitude": 36.0880},
        )
        assert response.status_code in (401, 403)
