"""Regression tests for the PostgreSQL readiness URL-handling fix.

Pins that:
1. A SQLAlchemy URL object carrying a password retains the actual password
   when passed directly to ``create_engine()`` (no ``str()`` masking to "***").
2. The ``/ready`` readiness endpoint passes the URL object to
   ``create_engine()`` rather than ``str(url)``.
3. The engine is disposed even when the connection attempt fails.
4. Existing database URL parsing behaviour is unchanged.
5. Configuration errors (invalid URL, wrong database for TEST_DATABASE_URL) return 503, not 500.
6. Error responses and logs never expose credentials.
7. SOFRA_TESTING=1 returns ready without DB check.
8. Logs contain only error type, no connection details.
"""

from __future__ import annotations

import json
import logging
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
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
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


def _get_response_status_and_body(response):
    """Extract status code and body from a FastAPI response or dict."""
    if isinstance(response, dict):
        return 200, response
    if hasattr(response, "status_code"):
        status = response.status_code
        if hasattr(response, "body"):
            body = json.loads(response.body.decode())
        elif hasattr(response, "json"):
            body = response.json()
        else:
            body = {}
        return status, body
    return 200, response


def test_ready_invalid_test_database_url_returns_503(monkeypatch):
    """Invalid TEST_DATABASE_URL in test mode returns 503, not 500."""
    import app.main as main

    monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["status"] == "not_ready"
    assert body["database"] == "misconfigured"
    # No credentials or URL in response
    assert "invalid-url" not in str(body)
    assert "password" not in str(body).lower()


def test_ready_invalid_database_url_returns_503(monkeypatch):
    """Invalid DATABASE_URL in production mode returns 503, not 500."""
    import app.main as main

    monkeypatch.setenv("DATABASE_URL", "invalid-url")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["status"] == "not_ready"
    assert body["database"] == "misconfigured"
    # No credentials or URL in response
    assert "invalid-url" not in str(body)
    assert "password" not in str(body).lower()


def test_ready_wrong_database_name_test_mode_returns_503(monkeypatch):
    """TEST_DATABASE_URL targeting wrong database returns 503 in test mode."""
    import app.main as main

    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:pass@host/sofra_dev")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["status"] == "not_ready"
    assert body["database"] == "misconfigured"
    assert "sofra_dev" not in str(body)


def test_ready_wrong_database_name_production_mode_returns_503(monkeypatch):
    """DATABASE_URL targeting wrong database in production returns 503 at connection time.

    Note: DATABASE_URL is not validated against sofra_test at config time
    (variable-aware classification). The error occurs at connection attempt.
    """
    import app.main as main

    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_dev")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()

    # Connection fails because host doesn't exist, returns 503
    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["status"] == "not_ready"
    assert body["database"] == "unreachable"


def test_ready_valid_test_url_returns_200(monkeypatch):
    """Valid TEST_DATABASE_URL in test mode returns 200 when DB is reachable."""
    import app.main as main

    captured: dict = {}

    def fake_create_engine(url_arg, **kwargs):
        captured["url_arg"] = url_arg

        class FakeEngine:
            url = url_arg

            def connect(self):
                return self

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def execute(self, _):
                return None

            def dispose(self):
                captured["disposed"] = True

        return FakeEngine()

    monkeypatch.setenv(
        "TEST_DATABASE_URL", "postgresql://user:pass@host/sofra_test"
    )
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    with patch("sqlalchemy.create_engine", side_effect=fake_create_engine):
        response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 200
    assert body["status"] == "ready"
    assert body["test_database"] == "ok"
    assert captured.get("disposed") is True


def test_ready_valid_database_url_returns_200(monkeypatch):
    """Valid DATABASE_URL in production mode returns 200 when DB is reachable."""
    import app.main as main

    captured: dict = {}

    def fake_create_engine(url_arg, **kwargs):
        captured["url_arg"] = url_arg

        class FakeEngine:
            url = url_arg

            def connect(self):
                return self

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def execute(self, _):
                return None

            def dispose(self):
                captured["disposed"] = True

        return FakeEngine()

    monkeypatch.setenv(
        "DATABASE_URL", "postgresql://user:pass@host/sofra_test"
    )
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    with patch("sqlalchemy.create_engine", side_effect=fake_create_engine):
        response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 200
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert captured.get("disposed") is True


def test_ready_error_response_no_credentials(monkeypatch):
    """Error responses never expose credentials or full URLs."""
    import app.main as main

    # Test with password in URL
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:secret123@host/sofra_test")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert "secret123" not in str(body)
    assert "postgresql://" not in str(body)
    assert "@" not in str(body) or "misconfigured" in str(body)


def test_ready_unsupported_driver_returns_503(monkeypatch):
    """Unsupported driver (e.g., mysql) returns 503."""
    import app.main as main

    monkeypatch.setenv("TEST_DATABASE_URL", "mysql://user:pass@host/sofra_test")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["status"] == "not_ready"
    assert body["database"] == "misconfigured"


def test_ready_missing_env_returns_503(monkeypatch):
    """Missing TEST_DATABASE_URL returns 503."""
    import app.main as main

    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["status"] == "not_ready"
    assert body["database"] == "misconfigured"


def test_ready_sofra_testing_1_returns_ready(monkeypatch):
    """SOFRA_TESTING=1 returns ready without DB check."""
    import app.main as main

    monkeypatch.setenv("SOFRA_TESTING", "1")
    monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 200
    assert body["status"] == "ready"
    assert body["database"] == "skipped_in_tests"


def test_ready_logs_no_credentials_on_config_error(monkeypatch, caplog):
    """Logs for config errors contain only error type, no connection details."""
    import app.main as main

    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:secret123@host/sofra_dev")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    with caplog.at_level(logging.WARNING):
        response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["database"] == "misconfigured"

    # Check logs don't contain sensitive info
    for record in caplog.records:
        msg = record.getMessage()
        assert "secret123" not in msg
        assert "postgresql://" not in msg
        assert "@host" not in msg
        assert "sofra_dev" not in msg
        # Should only log error type
        assert "RuntimeError" in msg or "configuration error" in msg.lower()


def test_ready_logs_no_credentials_on_connection_error(monkeypatch, caplog):
    """Logs for connection errors contain only error type, no connection details."""
    import app.main as main

    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret123@internal-host/sofra_test")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    with caplog.at_level(logging.WARNING):
        response = main.ready()

    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["database"] == "unreachable"

    # Check logs don't contain sensitive info
    for record in caplog.records:
        msg = record.getMessage()
        assert "secret123" not in msg
        assert "postgresql://" not in msg
        assert "internal-host" not in msg
        # Should only log error type
        assert "OperationalError" in msg or "connection failed" in msg.lower()


def test_ready_misconfigured_vs_unreachable_distinction(monkeypatch):
    """misconfigured (config error) vs unreachable (connection error) are distinct."""
    import app.main as main

    # Test misconfigured: invalid URL
    monkeypatch.setenv("TEST_DATABASE_URL", "not-a-url")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()
    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["database"] == "misconfigured"

    # Test unreachable: valid URL but connection fails
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@nonexistent-host/sofra_test")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    monkeypatch.delenv("SOFRA_TESTING", raising=False)

    response = main.ready()
    status, body = _get_response_status_and_body(response)
    assert status == 503
    assert body["database"] == "unreachable"
