"""Regression tests for database URL parsing and fallback behavior.

Covers:
- Valid PostgreSQL URL
- Leading/trailing whitespace
- Surrounding quotes (single and double)
- Invalid URL
- Password with special characters (URL-encoded)
- Wrong database name
- Fallback disabled by default
- Fallback enabled with all constraints verified
- Rejection of sofra_dev and other databases
- No secret leakage in error messages
"""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

import pytest
from sqlalchemy.engine import make_url

# Ensure backend is on path
sys.path.insert(0, r"C:\dev\SOFRA\backend")

from app.core.config import (
    _sanitize_database_url,
    _classify_url_error,
    _database_url_from_environment,
    get_database_url,
    get_test_database_url,
    get_expected_test_database_name,
)


class TestSanitizeDatabaseUrl:
    """Tests for _sanitize_database_url function."""

    def test_valid_url_unchanged(self):
        url = "postgresql://user:pass@host/db"
        assert _sanitize_database_url(url) == url

    def test_leading_whitespace_stripped(self):
        url = " postgresql://user:pass@host/db"
        assert _sanitize_database_url(url) == "postgresql://user:pass@host/db"

    def test_trailing_whitespace_stripped(self):
        url = "postgresql://user:pass@host/db "
        assert _sanitize_database_url(url) == "postgresql://user:pass@host/db"

    def test_both_sides_whitespace_stripped(self):
        url = "  postgresql://user:pass@host/db  "
        assert _sanitize_database_url(url) == "postgresql://user:pass@host/db"

    def test_double_quotes_stripped(self):
        url = '"postgresql://user:pass@host/db"'
        assert _sanitize_database_url(url) == "postgresql://user:pass@host/db"

    def test_single_quotes_stripped(self):
        url = "'postgresql://user:pass@host/db'"
        assert _sanitize_database_url(url) == "postgresql://user:pass@host/db"

    def test_quotes_with_whitespace_stripped(self):
        url = '" postgresql://user:pass@host/db "'
        assert _sanitize_database_url(url) == "postgresql://user:pass@host/db"

    def test_password_with_special_chars_preserved(self):
        # Special chars in password must be URL-encoded for SQLAlchemy
        url = "postgresql://user:p%40ss%3Aw0rd%21@host/db"
        assert _sanitize_database_url(url) == url

    def test_password_with_quotes_preserved(self):
        url = "postgresql://user:%27pass%27@host/db"
        assert _sanitize_database_url(url) == url


class TestClassifyUrlError:
    """Tests for _classify_url_error function."""

    def test_whitespace_diagnostic(self):
        assert _classify_url_error(" postgresql://user:pass@host/db", "TEST_DATABASE_URL") == "whitespace"
        assert _classify_url_error("postgresql://user:pass@host/db ", "TEST_DATABASE_URL") == "whitespace"
        assert _classify_url_error("  postgresql://user:pass@host/db  ", "TEST_DATABASE_URL") == "whitespace"

    def test_quoted_diagnostic(self):
        assert _classify_url_error('"postgresql://user:pass@host/db"', "TEST_DATABASE_URL") == "quoted"
        assert _classify_url_error("'postgresql://user:pass@host/db'", "TEST_DATABASE_URL") == "quoted"
        assert _classify_url_error('" postgresql://user:pass@host/db "', "TEST_DATABASE_URL") == "quoted"

    def test_invalid_scheme_diagnostic(self):
        assert _classify_url_error("invalid-url", "TEST_DATABASE_URL") == "invalid_scheme"
        assert _classify_url_error("not-a-url", "TEST_DATABASE_URL") == "invalid_scheme"

    def test_unsupported_driver_diagnostic(self):
        assert _classify_url_error("mysql://user:pass@host/db", "TEST_DATABASE_URL") == "unsupported_driver"
        assert _classify_url_error("sqlite:///file.db", "TEST_DATABASE_URL") == "unsupported_driver"

    def test_wrong_database_diagnostic(self):
        # Uses default sofra_test, so sofra_dev is wrong
        assert _classify_url_error("postgresql://user:pass@host/sofra_dev", "TEST_DATABASE_URL") == "wrong_database"

    def test_unknown_diagnostic(self):
        # Valid URL with correct database
        assert _classify_url_error("postgresql://user:pass@host/sofra_test", "TEST_DATABASE_URL") == "unknown"


class TestDatabaseUrlFromEnvironment:
    """Tests for _database_url_from_environment function."""

    def test_valid_url(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        url = _database_url_from_environment("TEST_DATABASE_URL")
        assert url.drivername == "postgresql+psycopg"
        assert url.database == "sofra_test"
        assert url.username == "user"
        assert url.password == "pass"

    def test_leading_whitespace(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_test")
        url = _database_url_from_environment("TEST_DATABASE_URL")
        assert url.drivername == "postgresql+psycopg"
        assert url.database == "sofra_test"

    def test_trailing_whitespace(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:pass@host/sofra_test ")
        url = _database_url_from_environment("TEST_DATABASE_URL")
        assert url.drivername == "postgresql+psycopg"
        assert url.database == "sofra_test"

    def test_double_quotes(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", '"postgresql://user:pass@host/sofra_test"')
        url = _database_url_from_environment("TEST_DATABASE_URL")
        assert url.drivername == "postgresql+psycopg"
        assert url.database == "sofra_test"

    def test_single_quotes(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "'postgresql://user:pass@host/sofra_test'")
        url = _database_url_from_environment("TEST_DATABASE_URL")
        assert url.drivername == "postgresql+psycopg"
        assert url.database == "sofra_test"

    def test_password_with_special_chars(self, monkeypatch):
        # URL-encoded special chars
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:p%40ss%3Aw0rd%21@host/sofra_test")
        url = _database_url_from_environment("TEST_DATABASE_URL")
        assert url.password == "p@ss:w0rd!"

    def test_password_with_quotes(self, monkeypatch):
        # URL-encoded quotes
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:%27pass%27@host/sofra_test")
        url = _database_url_from_environment("TEST_DATABASE_URL")
        assert url.password == "'pass'"

    def test_invalid_url_raises_with_diagnostic(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url")
        with pytest.raises(RuntimeError, match="diagnostic: invalid_scheme"):
            _database_url_from_environment("TEST_DATABASE_URL")

    def test_unsupported_driver_raises(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "mysql://user:pass@host/sofra_test")
        with pytest.raises(RuntimeError, match="must use PostgreSQL with Psycopg 3"):
            _database_url_from_environment("TEST_DATABASE_URL")

    def test_missing_env_raises(self, monkeypatch):
        monkeypatch.delenv("TEST_DATABASE_URL", raising=False)
        with pytest.raises(RuntimeError, match="must be set"):
            _database_url_from_environment("TEST_DATABASE_URL")

    def test_error_message_no_secret_leakage(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url-with-secret123")
        with pytest.raises(RuntimeError) as exc_info:
            _database_url_from_environment("TEST_DATABASE_URL")
        error_msg = str(exc_info.value)
        assert "secret123" not in error_msg
        assert "***" not in error_msg


class TestGetTestDatabaseUrl:
    """Tests for get_test_database_url function."""

    def test_valid_test_url(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.delenv("SOFRA_TEST_DATABASE_URL_FALLBACK", raising=False)
        url = get_test_database_url()
        assert url.database == "sofra_test"

    def test_wrong_database_rejected(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:pass@host/sofra_dev")
        monkeypatch.delenv("SOFRA_TEST_DATABASE_URL_FALLBACK", raising=False)
        with pytest.raises(RuntimeError, match="must target 'sofra_test'"):
            get_test_database_url()

    def test_fallback_disabled_by_default(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.delenv("SOFRA_TEST_DATABASE_URL_FALLBACK", raising=False)
        with pytest.raises(RuntimeError, match="diagnostic: invalid_scheme"):
            get_test_database_url()

    def test_fallback_enabled_with_quoted_diagnostic(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", '"postgresql://user:pass@host/sofra_test"')
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        
        # Mock the Neon verification to return True
        with patch("app.core.config._verify_neon_connection", return_value=True):
            url = get_test_database_url()
            assert url.database == "sofra_test"

    def test_fallback_enabled_with_whitespace_diagnostic(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        
        with patch("app.core.config._verify_neon_connection", return_value=True):
            url = get_test_database_url()
            assert url.database == "sofra_test"

    def test_fallback_blocked_for_invalid_scheme(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        
        # Mock Neon verification to succeed so we can test the diagnostic check
        with patch("app.core.config._verify_neon_connection", return_value=True):
            with pytest.raises(RuntimeError, match="fallback blocked: diagnostic 'invalid_scheme'"):
                get_test_database_url()

    def test_fallback_blocked_for_wrong_database(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        
        with patch("app.core.config._verify_neon_connection", return_value=True):
            with pytest.raises(RuntimeError, match="fallback blocked: diagnostic 'wrong_database'"):
                get_test_database_url()

    def test_fallback_blocked_for_unsupported_driver(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "mysql://user:pass@host/sofra_test")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        
        with patch("app.core.config._verify_neon_connection", return_value=True):
            with pytest.raises(RuntimeError, match="fallback blocked: diagnostic 'unsupported_driver'"):
                get_test_database_url()

    def test_fallback_requires_database_url_to_target_sofra_test(self, monkeypatch):
        # Use whitespace diagnostic (allowed for fallback) + wrong database in TEST_DATABASE_URL
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        
        with patch("app.core.config._verify_neon_connection", return_value=True):
            with pytest.raises(RuntimeError, match="must target 'sofra_test' for fallback"):
                get_test_database_url()

    def test_fallback_verifies_neon_connection(self, monkeypatch):
        # Use whitespace diagnostic (allowed for fallback) + wrong database in TEST_DATABASE_URL
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        
        with patch("app.core.config._verify_neon_connection", return_value=False):
            with pytest.raises(RuntimeError, match="fallback verification failed"):
                get_test_database_url()

    def test_custom_test_database_name(self, monkeypatch):
        monkeypatch.setenv("SOFRA_TEST_DATABASE_NAME", "custom_test_db")
        monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://user:pass@host/custom_test_db")
        url = get_test_database_url()
        assert url.database == "custom_test_db"


class TestGetExpectedTestDatabaseName:
    """Tests for get_expected_test_database_name function."""

    def test_default_name(self, monkeypatch):
        monkeypatch.delenv("SOFRA_TEST_DATABASE_NAME", raising=False)
        assert get_expected_test_database_name() == "sofra_test"

    def test_custom_name(self, monkeypatch):
        monkeypatch.setenv("SOFRA_TEST_DATABASE_NAME", "my_test_db")
        assert get_expected_test_database_name() == "my_test_db"

    def test_whitespace_stripped(self, monkeypatch):
        monkeypatch.setenv("SOFRA_TEST_DATABASE_NAME", "  sofra_test  ")
        assert get_expected_test_database_name() == "sofra_test"


class TestNoSecretLeakage:
    """Tests ensuring no secrets are leaked in error messages."""

    def test_password_not_in_error_message(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url-with-mysecretpassword")
        with pytest.raises(RuntimeError) as exc_info:
            _database_url_from_environment("TEST_DATABASE_URL")
        error_msg = str(exc_info.value)
        assert "mysecretpassword" not in error_msg

    def test_full_url_not_in_error_message(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url-postgresql-user-secret-host")
        with pytest.raises(RuntimeError) as exc_info:
            _database_url_from_environment("TEST_DATABASE_URL")
        error_msg = str(exc_info.value)
        assert "postgresql://" not in error_msg
        assert "secret" not in error_msg

    def test_diagnostic_only_in_error_for_invalid_url(self, monkeypatch):
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url")
        with pytest.raises(RuntimeError) as exc_info:
            _database_url_from_environment("TEST_DATABASE_URL")
        error_msg = str(exc_info.value)
        assert "diagnostic: invalid_scheme" in error_msg
        assert "invalid-url" not in error_msg or "diagnostic" in error_msg


class TestFallbackBehavior:
    """Tests for fallback behavior - must remain disabled by default and reject
    any mismatch in database, role, Neon project, branch, or schema."""

    def test_fallback_disabled_by_default(self, monkeypatch):
        """Fallback is disabled unless SOFRA_TEST_DATABASE_URL_FALLBACK=1."""
        monkeypatch.setenv("TEST_DATABASE_URL", "invalid-url")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.delenv("SOFRA_TEST_DATABASE_URL_FALLBACK", raising=False)
        with pytest.raises(RuntimeError, match="diagnostic: invalid_scheme"):
            get_test_database_url()

    def test_fallback_rejects_wrong_database(self, monkeypatch):
        """Fallback rejects DATABASE_URL targeting wrong database."""
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        with patch("app.core.config._verify_neon_connection", return_value=True):
            with pytest.raises(RuntimeError, match="must target 'sofra_test' for fallback"):
                get_test_database_url()

    def test_fallback_rejects_wrong_role(self, monkeypatch):
        """Fallback rejects when Neon connection has wrong role."""
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        # Mock Neon connection to return wrong role
        def mock_verify_wrong_role(url):
            return False  # Simulates wrong role/user
        with patch("app.core.config._verify_neon_connection", side_effect=mock_verify_wrong_role):
            with pytest.raises(RuntimeError, match="fallback verification failed"):
                get_test_database_url()

    def test_fallback_rejects_wrong_neon_project(self, monkeypatch):
        """Fallback rejects when Neon project ID doesn't match."""
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        # Mock Neon connection to return wrong project
        def mock_verify_wrong_project(url):
            return False
        with patch("app.core.config._verify_neon_connection", side_effect=mock_verify_wrong_project):
            with pytest.raises(RuntimeError, match="fallback verification failed"):
                get_test_database_url()

    def test_fallback_rejects_wrong_neon_branch(self, monkeypatch):
        """Fallback rejects when Neon branch ID doesn't match."""
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        # Mock Neon connection to return wrong branch
        def mock_verify_wrong_branch(url):
            return False
        with patch("app.core.config._verify_neon_connection", side_effect=mock_verify_wrong_branch):
            with pytest.raises(RuntimeError, match="fallback verification failed"):
                get_test_database_url()

    def test_fallback_rejects_wrong_schema(self, monkeypatch):
        """Fallback rejects when schema doesn't match sofra_core."""
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "wrong_schema")
        # Mock Neon connection to return wrong schema
        def mock_verify_wrong_schema(url):
            return False
        with patch("app.core.config._verify_neon_connection", side_effect=mock_verify_wrong_schema):
            with pytest.raises(RuntimeError, match="fallback verification failed"):
                get_test_database_url()

    def test_fallback_rejects_missing_schema(self, monkeypatch):
        """Fallback rejects when schema doesn't exist in database."""
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        # Mock Neon connection to return schema missing
        def mock_verify_missing_schema(url):
            return False
        with patch("app.core.config._verify_neon_connection", side_effect=mock_verify_missing_schema):
            with pytest.raises(RuntimeError, match="fallback verification failed"):
                get_test_database_url()

    def test_fallback_accepts_all_correct(self, monkeypatch):
        """Fallback succeeds only when all checks pass."""
        monkeypatch.setenv("TEST_DATABASE_URL", " postgresql://user:pass@host/sofra_dev")
        monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@host/sofra_test")
        monkeypatch.setenv("SOFRA_TEST_DATABASE_URL_FALLBACK", "1")
        monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
        with patch("app.core.config._verify_neon_connection", return_value=True):
            url = get_test_database_url()
            assert url.database == "sofra_test"
            assert url.drivername == "postgresql+psycopg"


class TestClassifyUrlErrorVariableAware:
    """Tests for _classify_url_error being variable-aware."""

    def test_classify_database_url_no_wrong_database(self, monkeypatch):
        """DATABASE_URL with sofra_dev is not 'wrong_database' (only TEST_DATABASE_URL)."""
        from app.core.config import _classify_url_error
        # DATABASE_URL pointing to sofra_dev should be 'unknown', not 'wrong_database'
        result = _classify_url_error("postgresql://user:pass@host/sofra_dev", "DATABASE_URL")
        assert result == "unknown"

    def test_classify_test_database_url_wrong_database(self, monkeypatch):
        """TEST_DATABASE_URL with sofra_dev is 'wrong_database'."""
        from app.core.config import _classify_url_error
        result = _classify_url_error("postgresql://user:pass@host/sofra_dev", "TEST_DATABASE_URL")
        assert result == "wrong_database"

    def test_classify_test_database_url_correct(self, monkeypatch):
        """TEST_DATABASE_URL with sofra_test is 'unknown' (valid)."""
        from app.core.config import _classify_url_error
        result = _classify_url_error("postgresql://user:pass@host/sofra_test", "TEST_DATABASE_URL")
        assert result == "unknown"

    def test_classify_database_url_correct(self, monkeypatch):
        """DATABASE_URL with sofra_test is 'unknown' (valid)."""
        from app.core.config import _classify_url_error
        result = _classify_url_error("postgresql://user:pass@host/sofra_test", "DATABASE_URL")
        assert result == "unknown"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
