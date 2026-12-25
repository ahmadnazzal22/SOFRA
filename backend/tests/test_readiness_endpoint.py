"""The readiness probe must gate traffic on the database, not just the process."""

from __future__ import annotations

from fastapi import status
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app


def test_health_is_liveness_only() -> None:
    response = TestClient(app).get("/health")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"status": "ok"}


def test_readyz_reports_ok_when_the_database_answers(monkeypatch) -> None:
    monkeypatch.setattr(main_module, "_database_is_reachable", lambda: True)

    response = TestClient(app).get("/readyz")

    assert response.status_code == status.HTTP_200_OK
    assert response.json() == {"status": "ok", "database": "ok"}


def test_readyz_returns_503_when_the_database_is_unreachable(monkeypatch) -> None:
    monkeypatch.setattr(main_module, "_database_is_reachable", lambda: False)

    response = TestClient(app).get("/readyz")

    assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
    assert response.json() == {"status": "unavailable", "database": "unreachable"}


def test_readyz_never_leaks_connection_details(monkeypatch) -> None:
    """A failing probe must not echo the DSN, a password or a driver message."""
    def _unreachable() -> bool:
        return False

    monkeypatch.setattr(main_module, "_database_is_reachable", _unreachable)
    response = TestClient(app).get("/readyz")

    body = response.text
    for secret in ("postgresql", "password", "sofra:", "@127.0.0.1", "/sofra_"):
        assert secret not in body
