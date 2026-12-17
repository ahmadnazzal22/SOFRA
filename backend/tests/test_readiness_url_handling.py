"""Regression tests for the PostgreSQL readiness URL-handling fix.

Pins that:
1. A SQLAlchemy URL object carrying a password retains the actual password
   when passed directly to ``create_engine()`` (no ``str()`` masking to "***").
2. The ``/ready`` readiness endpoint passes the URL object to
   ``create_engine()`` rather than ``str(url)``.
3. The engine is disposed even when the connection attempt fails.
4. Existing database URL parsing behaviour is unchanged.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy import create_engine

from app.core.config import get_database_url


def test_url_with_password_retains_password_when_passed_directly():
    """A URL object with a password keeps the real password, not "***",
    when handed to create_engine() as an object (not str(url))."""
    url = make_url(
        "postgresql+psycopg://appuser:secret-password@neon.example.com/sofra_test"
    )
    engine = create_engine(
        url, pool_pre_ping=True, connect_args={"connect_timeout": 3}
    )
    try:
        assert engine.url.password == "secret-password"
    finally:
        engine.dispose()


def test_ready_endpoint_passes_url_object_not_str(monkeypatch):
    """The /ready endpoint passes the URL object to create_engine, not str(url)."""
    import app.main as main

    captured: dict = {}

    def fake_create_engine(url_arg, **kwargs):
        captured["url_arg"] = url_arg
        captured["kwargs"] = kwargs

        class FakeEngine:
            url = url_arg

            def connect(self):
                raise self._fail

            def dispose(self):
                captured["disposed"] = True

        fake = FakeEngine()
        fake._fail = RuntimeError("db down")
        return fake

    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://appuser:pw@host/db")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    with patch("sqlalchemy.create_engine", side_effect=fake_create_engine):
        response = main.ready()

    assert response.status_code == 503
    assert captured.get("disposed") is True, (
        "engine must be disposed even on connection failure"
    )
    assert not isinstance(captured.get("url_arg"), str), (
        "URL object must be passed to create_engine, not str(url)"
    )
    assert captured.get("url_arg") is not None
    assert captured["url_arg"].password == "pw"


def test_database_url_parsing_unchanged(monkeypatch):
    """get_database_url still validates and normalises to postgresql+psycopg."""
    monkeypatch.setenv("DATABASE_URL", "postgresql://appuser:pw@host/sofra_test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)
    url = get_database_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.password == "pw"
    assert url.database == "sofra_test"
    assert url.host == "host"


def test_test_url_parsing_unchanged(monkeypatch):
    """get_test_database_url still validates and normalises to postgresql+psycopg."""
    monkeypatch.setenv(
        "TEST_DATABASE_URL",
        "postgresql://appuser:pw@host/sofra_test",
    )
    monkeypatch.delenv("SOFRA_TESTING", raising=False)
    from app.core.config import get_test_database_url

    url = get_test_database_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.password == "pw"
    assert url.database == "sofra_test"
