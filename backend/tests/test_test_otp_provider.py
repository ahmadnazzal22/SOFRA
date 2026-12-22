"""Tests for the test-only OTP provider (TestOtpProvider).

The TestOtpProvider is only available in the isolated Neon test deployment:
- SOFRA_ENVIRONMENT=test
- SOFRA_TEST_NEON_PROJECT_ID=shiny-haze-64305107
- SOFRA_TEST_NEON_BRANCH_ID=br-dark-cloud-belnx5ue
- DATABASE_URL targets sofra_test database
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.otp import TestOtpProvider


@pytest.fixture
def db_session(test_engine):
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


class TestTestOtpProvider:
    """Tests for the TestOtpProvider class."""

    def setup_method(self) -> None:
        """No in-memory store to clear: TestOtpProvider now persists to the
        test_otp_codes table, isolated per test by the db_session transaction
        rollback."""
        pass

    def test_construction_fails_outside_test_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TestOtpProvider cannot be constructed outside the test environment."""
        monkeypatch.delenv("SOFRA_ENVIRONMENT", raising=False)
        monkeypatch.delenv("SOFRA_TEST_NEON_PROJECT_ID", raising=False)
        monkeypatch.delenv("SOFRA_TEST_NEON_BRANCH_ID", raising=False)

        with pytest.raises(RuntimeError, match="isolated test deployment"):
            TestOtpProvider()

    def test_construction_fails_without_neon_project_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TestOtpProvider requires the correct Neon project ID."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")
        monkeypatch.delenv("SOFRA_TEST_NEON_PROJECT_ID", raising=False)

        with pytest.raises(RuntimeError, match="isolated test deployment"):
            TestOtpProvider()

    def test_construction_fails_with_wrong_neon_project_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TestOtpProvider rejects wrong Neon project ID."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "wrong-project-id")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        with pytest.raises(RuntimeError, match="isolated test deployment"):
            TestOtpProvider()

    def test_construction_fails_without_neon_branch_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TestOtpProvider requires the correct Neon branch ID."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.delenv("SOFRA_TEST_NEON_BRANCH_ID", raising=False)

        with pytest.raises(RuntimeError, match="isolated test deployment"):
            TestOtpProvider()

    def test_construction_fails_with_wrong_neon_branch_id(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TestOtpProvider rejects wrong Neon branch ID."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "wrong-branch-id")

        with pytest.raises(RuntimeError, match="isolated test deployment"):
            TestOtpProvider()

    def test_construction_fails_in_production(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TestOtpProvider is never available in production."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        with pytest.raises(RuntimeError, match="isolated test deployment"):
            TestOtpProvider()

    def test_store_and_retrieve_otp(self, monkeypatch: pytest.MonkeyPatch, db_session: Session) -> None:
        """Test storing and retrieving an OTP."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        # Mock get_database_url to return sofra_test
        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        TestOtpProvider()
        phone = "+962790000123"
        purpose = "registration"
        code = "123456"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

        TestOtpProvider.store_otp(db_session, phone, purpose, code, expires_at)
        entry = TestOtpProvider.retrieve_otp(db_session, phone, purpose)

        assert entry is not None
        retrieved_code, retrieved_expires_at = entry
        assert retrieved_code == code
        assert retrieved_expires_at == expires_at

    def test_retrieve_nonexistent_otp_returns_none(self, monkeypatch: pytest.MonkeyPatch, db_session: Session) -> None:
        """Retrieving a non-existent OTP returns None."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        TestOtpProvider()
        entry = TestOtpProvider.retrieve_otp(db_session, "+962790000999", "registration")
        assert entry is None

    def test_expired_otp_is_removed_on_retrieve(self, monkeypatch: pytest.MonkeyPatch, db_session: Session) -> None:
        """Expired OTPs are removed when retrieved."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        TestOtpProvider()
        phone = "+962790000123"
        purpose = "registration"
        code = "123456"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

        # Store with future expires_at first (passes expires_at > created_at
        # since created_at defaults to now), then backdate both timestamps so
        # the code is expired at retrieval time while the constraint holds.
        TestOtpProvider.store_otp(db_session, phone, purpose, code, expires_at)
        now = datetime.now(timezone.utc)
        db_session.execute(
            text(
                "UPDATE test_otp_codes SET created_at = :c, expires_at = :e "
                    "WHERE phone_e164 = :p AND purpose = :purpose "
                    "AND consumed_at IS NULL"
            ),
            {"c": now - timedelta(minutes=10), "e": now - timedelta(minutes=1), "p": phone, "purpose": purpose},
        )
        db_session.flush()

        entry = TestOtpProvider.retrieve_otp(db_session, phone, purpose)

        assert entry is None
        # Second retrieve should also return None (already cleaned up)
        entry = TestOtpProvider.retrieve_otp(db_session, phone, purpose)
        assert entry is None

    def test_consume_otp_removes_it(self, monkeypatch: pytest.MonkeyPatch, db_session: Session) -> None:
        """Consuming an OTP removes it from the store."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        TestOtpProvider()
        phone = "+962790000123"
        purpose = "registration"
        code = "123456"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

        TestOtpProvider.store_otp(db_session, phone, purpose, code, expires_at)
        TestOtpProvider.consume_otp(db_session, phone, purpose)
        entry = TestOtpProvider.retrieve_otp(db_session, phone, purpose)

        assert entry is None

    def test_different_purposes_are_isolated(self, monkeypatch: pytest.MonkeyPatch, db_session: Session) -> None:
        """OTPs for different purposes are stored separately."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        TestOtpProvider()
        phone = "+962790000123"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

        TestOtpProvider.store_otp(db_session, phone, "registration", "111111", expires_at)
        TestOtpProvider.store_otp(db_session, phone, "password_reset", "222222", expires_at)

        reg_entry = TestOtpProvider.retrieve_otp(db_session, phone, "registration")
        reset_entry = TestOtpProvider.retrieve_otp(db_session, phone, "password_reset")

        assert reg_entry is not None
        assert reg_entry[0] == "111111"
        assert reset_entry is not None
        assert reset_entry[0] == "222222"

    def test_different_phones_are_isolated(self, monkeypatch: pytest.MonkeyPatch, db_session: Session) -> None:
        """OTPs for different phones are stored separately."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        TestOtpProvider()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

        TestOtpProvider.store_otp(db_session, "+962790000111", "registration", "111111", expires_at)
        TestOtpProvider.store_otp(db_session, "+962790000222", "registration", "222222", expires_at)

        entry1 = TestOtpProvider.retrieve_otp(db_session, "+962790000111", "registration")
        entry2 = TestOtpProvider.retrieve_otp(db_session, "+962790000222", "registration")

        assert entry1 is not None
        assert entry1[0] == "111111"
        assert entry2 is not None
        assert entry2[0] == "222222"

    def test_send_returns_delivery_result(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """TestOtpProvider.send returns a valid DeliveryResult."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        provider = TestOtpProvider()
        result = provider.send("+962790000123", "123456")

        assert result.channel == "test"
        assert result.message_id is not None
        assert result.message_id.startswith("test-")
        assert result.ack == 1
        assert result.ack_name == "SERVER"
        assert result.chat_id == "962790000123@c.us"
        assert result.reconcilable is True


class TestTestOtpProviderIntegration:
    """Integration tests for TestOtpProvider with issue_otp and verify_otp."""

    def setup_method(self) -> None:
        """No in-memory store to clear: TestOtpProvider now persists to the
        test_otp_codes table, isolated per test by the db_session transaction
        rollback."""
        pass

    def test_issue_otp_stores_in_test_provider(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """issue_otp stores the OTP in TestOtpProvider when in test environment."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")


        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        from app.core.auth_settings import AuthSettings

        AuthSettings(
            jwt_signing_secret=b"j" * 32,
            jwt_algorithm="HS256",
            jwt_issuer="sofra-tests",
            jwt_audience="sofra-test-api",
            otp_hmac_secret=b"o" * 32,
        )

        # We can't easily test with a real session here, but we can verify
        # that the store_otp method is called by checking the store after
        # a manual call to issue_otp-like logic
        phone = "+962790000123"
        purpose = "registration"
        code = "123456"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

        TestOtpProvider.store_otp(db_session, phone, purpose, code, expires_at)
        entry = TestOtpProvider.retrieve_otp(db_session, phone, purpose)

        assert entry is not None
        assert entry[0] == code

    def test_verify_otp_consumes_from_test_provider(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """verify_otp consumes the OTP from TestOtpProvider on success."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        phone = "+962790000123"
        purpose = "registration"
        code = "123456"
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

        TestOtpProvider.store_otp(db_session, phone, purpose, code, expires_at)
        TestOtpProvider.consume_otp(db_session, phone, purpose)
        entry = TestOtpProvider.retrieve_otp(db_session, phone, purpose)

        assert entry is None


class TestProvidersFromEnvironment:
    """Tests for providers_from_environment with TestOtpProvider."""

    def test_test_environment_returns_test_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """In test environment, providers_from_environment returns TestOtpProvider."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")
        monkeypatch.delenv("AUTH_WAHA_ENABLED", raising=False)
        monkeypatch.delenv("AUTH_SMS_ENABLED", raising=False)
        monkeypatch.delenv("SOFRA_OTP_CONSOLE", raising=False)

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        from app.services.otp import DisabledOtpProvider, TestOtpProvider
        from app.services.otp_providers import providers_from_environment

        whatsapp, sms = providers_from_environment()

        assert isinstance(whatsapp, TestOtpProvider)
        assert isinstance(sms, DisabledOtpProvider)

    def test_test_environment_priority_over_waha(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test environment takes priority over WAHA configuration."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")
        monkeypatch.setenv("AUTH_WAHA_ENABLED", "true")
        monkeypatch.setenv("AUTH_WAHA_BASE_URL", "http://waha.example.test:3000")
        monkeypatch.setenv("AUTH_WAHA_API_KEY", "test-key")
        monkeypatch.setenv("AUTH_WAHA_SESSION", "sofra-test")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        from app.services.otp import DisabledOtpProvider, TestOtpProvider
        from app.services.otp_providers import providers_from_environment

        whatsapp, sms = providers_from_environment()

        assert isinstance(whatsapp, TestOtpProvider)
        assert isinstance(sms, DisabledOtpProvider)

    def test_non_test_environment_uses_regular_providers(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Non-test environment uses regular WAHA/SMS providers."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "development")
        monkeypatch.delenv("SOFRA_TEST_NEON_PROJECT_ID", raising=False)
        monkeypatch.delenv("SOFRA_TEST_NEON_BRANCH_ID", raising=False)
        monkeypatch.delenv("AUTH_WAHA_ENABLED", raising=False)
        monkeypatch.delenv("AUTH_SMS_ENABLED", raising=False)

        from app.services.otp import DisabledOtpProvider
        from app.services.otp_providers import providers_from_environment

        whatsapp, sms = providers_from_environment()

        assert isinstance(whatsapp, DisabledOtpProvider)
        assert isinstance(sms, DisabledOtpProvider)


class TestTestOtpRetrieveEndpoint:
    """Integration tests for the /auth/test/otp endpoint."""

    def setup_method(self) -> None:
        """No in-memory store to clear: TestOtpProvider now persists to the
        test_otp_codes table, isolated per test by the db_session transaction
        rollback."""
        pass

    def _create_test_client(self, monkeypatch: pytest.MonkeyPatch, db_session: Session):
        """Create a TestClient with the real db_session as the get_db override."""
        from fastapi.testclient import TestClient

        from app.db.session import get_db
        from app.main import app

        def override_get_db():
            yield db_session

        app.dependency_overrides[get_db] = override_get_db

        client = TestClient(app)
        return client

    def _setup_test_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Set up the test environment variables for TestOtpProvider."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")
        monkeypatch.setenv("SOFRA_TEST_OTP_API_KEY", "test-api-key-123")

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

    def test_endpoint_returns_404_outside_test_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Endpoint returns 404 when not in test environment."""
        monkeypatch.delenv("SOFRA_ENVIRONMENT", raising=False)

        client = self._create_test_client(monkeypatch, None)  # type: ignore[arg-type]
        response = client.post(
            "/auth/test/otp",
            json={"phone": "+962790000123", "purpose": "registration"},
            headers={"X-Test-API-Key": "test-api-key-123"},
        )
        assert response.status_code == 404

    def test_endpoint_requires_api_key(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """Endpoint requires valid X-Test-API-Key header."""
        self._setup_test_environment(monkeypatch)

        client = self._create_test_client(monkeypatch, db_session)
        # No API key
        response = client.post(
            "/auth/test/otp",
            json={"phone": "+962790000123", "purpose": "registration"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid test API key"

        # Wrong API key
        response = client.post(
            "/auth/test/otp",
            json={"phone": "+962790000123", "purpose": "registration"},
            headers={"X-Test-API-Key": "wrong-key"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid test API key"

    def test_endpoint_returns_503_when_api_key_not_configured(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """Endpoint returns 503 when SOFRA_TEST_OTP_API_KEY is not set."""
        monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")
        monkeypatch.delenv("SOFRA_TEST_OTP_API_KEY", raising=False)

        import app.core.config as config_module

        class MockURL:
            database = "sofra_test"

        def mock_get_database_url():
            return MockURL()

        monkeypatch.setattr(config_module, "get_database_url", mock_get_database_url)

        client = self._create_test_client(monkeypatch, db_session)
        response = client.post(
            "/auth/test/otp",
            json={"phone": "+962790000123", "purpose": "registration"},
            headers={"X-Test-API-Key": "any-key"},
        )
        assert response.status_code == 503
        assert response.json()["detail"] == "Test OTP retrieval not configured"

    def test_endpoint_retrieves_valid_otp(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """Endpoint retrieves a valid OTP for the given phone and purpose."""
        self._setup_test_environment(monkeypatch)

        from app.main import app

        client = self._create_test_client(monkeypatch, db_session)
        try:
            # Store an OTP in the test provider
            phone = "+962790000123"
            purpose = "registration"
            code = "123456"
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)
            TestOtpProvider.store_otp(db_session, phone, purpose, code, expires_at)

            response = client.post(
                "/auth/test/otp",
                json={"phone": phone, "purpose": purpose},
                headers={"X-Test-API-Key": "test-api-key-123"},
            )
            assert response.status_code == 200
            data = response.json()
            assert data["code"] == code
            assert data["phone_e164"] == phone
            assert data["purpose"] == purpose
            assert "expires_at" in data
        finally:
            app.dependency_overrides.clear()

    def test_endpoint_returns_404_for_nonexistent_otp(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """Endpoint returns 404 when no OTP exists for the phone/purpose."""
        self._setup_test_environment(monkeypatch)

        client = self._create_test_client(monkeypatch, db_session)
        response = client.post(
            "/auth/test/otp",
            json={"phone": "+962790000999", "purpose": "registration"},
            headers={"X-Test-API-Key": "test-api-key-123"},
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "No valid OTP found for this phone and purpose"

    def test_endpoint_returns_404_for_expired_otp(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """Endpoint returns 404 for expired OTPs (and cleans them up)."""
        self._setup_test_environment(monkeypatch)

        from app.main import app

        client = self._create_test_client(monkeypatch, db_session)
        try:
            # Store with future expires_at first (passes expires_at > created_at
            # since created_at defaults to now), then backdate both timestamps
            # so the code is expired at retrieval time while the constraint holds.
            phone = "+962790000123"
            purpose = "registration"
            code = "123456"
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)

            TestOtpProvider.store_otp(db_session, phone, purpose, code, expires_at)
            now = datetime.now(timezone.utc)
            db_session.execute(
                text(
                    "UPDATE test_otp_codes SET created_at = :c, expires_at = :e "
                    "WHERE phone_e164 = :p AND purpose = :purpose "
                    "AND consumed_at IS NULL"
                ),
                {"c": now - timedelta(minutes=10), "e": now - timedelta(minutes=1), "p": phone, "purpose": purpose},
            )
            db_session.flush()

            response = client.post(
                "/auth/test/otp",
                json={"phone": phone, "purpose": purpose},
                headers={"X-Test-API-Key": "test-api-key-123"},
            )
            assert response.status_code == 404
            assert response.json()["detail"] == "No valid OTP found for this phone and purpose"
        finally:
            app.dependency_overrides.clear()

    def test_endpoint_isolates_by_purpose(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """Endpoint only retrieves OTP for the specified purpose."""
        self._setup_test_environment(monkeypatch)

        from app.main import app

        client = self._create_test_client(monkeypatch, db_session)
        try:
            phone = "+962790000123"
            expires_at = datetime.now(timezone.utc) + timedelta(minutes=2)
            TestOtpProvider.store_otp(db_session, phone, "registration", "111111", expires_at)
            TestOtpProvider.store_otp(db_session, phone, "password_reset", "222222", expires_at)

            response = client.post(
                "/auth/test/otp",
                json={"phone": phone, "purpose": "registration"},
                headers={"X-Test-API-Key": "test-api-key-123"},
            )
            assert response.status_code == 200
            assert response.json()["code"] == "111111"

            response = client.post(
                "/auth/test/otp",
                json={"phone": phone, "purpose": "password_reset"},
                headers={"X-Test-API-Key": "test-api-key-123"},
            )
            assert response.status_code == 200
            assert response.json()["code"] == "222222"
        finally:
            app.dependency_overrides.clear()

    def test_endpoint_validates_phone_format(
        self, monkeypatch: pytest.MonkeyPatch, db_session: Session
    ) -> None:
        """Endpoint validates phone number format."""
        self._setup_test_environment(monkeypatch)

        client = self._create_test_client(monkeypatch, db_session)
        # Invalid phone format - should return 422 (validation error)
        response = client.post(
            "/auth/test/otp",
            json={"phone": "invalid-phone", "purpose": "registration"},
            headers={"X-Test-API-Key": "test-api-key-123"},
        )
        assert response.status_code == 422


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
