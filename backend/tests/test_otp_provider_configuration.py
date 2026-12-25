"""M-23: startup validation of OTP delivery configuration.

Pure environment tests: no provider is called and no message is sent.
"""

from __future__ import annotations

import pytest

from app.services.otp_providers import (
    _is_pytest_process,
    providers_from_environment,
    validate_otp_provider_configuration,
)

_ENV_KEYS = [
    "SOFRA_TESTING",
    "SOFRA_TEST_HARNESS",
    "PYTEST_CURRENT_TEST",
    "SOFRA_ENVIRONMENT",
    "SOFRA_ENV",
    "SOFRA_OTP_CONSOLE",
    "SOFRA_TEST_NEON_PROJECT_ID",
    "SOFRA_TEST_NEON_BRANCH_ID",
    "DATABASE_URL",
    "AUTH_WAHA_ENABLED",
    "AUTH_WAHA_BASE_URL",
    "AUTH_WAHA_API_KEY",
    "AUTH_WAHA_SESSION",
    "AUTH_SMS_ENABLED",
    "AUTH_TWILIO_ACCOUNT_SID",
    "AUTH_TWILIO_AUTH_TOKEN",
    "AUTH_TWILIO_FROM_NUMBER",
]

WAHA_KEY = "test-only-waha-key"
TWILIO_TOKEN = "test-only-twilio-token"


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def _enable_test_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "shiny-haze-64305107")
    monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-dark-cloud-belnx5ue")
    # No password and no real host: this URL is never used to connect.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/sofra_test")


def _enable_waha(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_WAHA_ENABLED", "true")
    monkeypatch.setenv("AUTH_WAHA_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("AUTH_WAHA_API_KEY", WAHA_KEY)


def _enable_twilio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_SMS_ENABLED", "true")
    monkeypatch.setenv("AUTH_TWILIO_ACCOUNT_SID", "AC-test-only")
    monkeypatch.setenv("AUTH_TWILIO_AUTH_TOKEN", TWILIO_TOKEN)
    monkeypatch.setenv("AUTH_TWILIO_FROM_NUMBER", "+962000000000")


def test_test_environment_starts_without_real_credentials(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_test_environment(monkeypatch)
    validate_otp_provider_configuration()


def test_test_environment_never_selects_real_providers(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_test_environment(monkeypatch)
    monkeypatch.setenv("AUTH_WAHA_ENABLED", "true")
    monkeypatch.setenv("AUTH_SMS_ENABLED", "true")
    validate_otp_provider_configuration()
    whatsapp, sms = providers_from_environment()
    assert type(whatsapp).__name__ == "TestOtpProvider"
    assert type(sms).__name__ == "DisabledOtpProvider"


def test_valid_waha_configuration_passes(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_waha(monkeypatch)
    validate_otp_provider_configuration()


def test_valid_twilio_configuration_passes(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_twilio(monkeypatch)
    validate_otp_provider_configuration()


def test_incomplete_waha_configuration_fails_without_leaking_values(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUTH_WAHA_ENABLED", "true")
    monkeypatch.setenv("AUTH_WAHA_API_KEY", WAHA_KEY)
    with pytest.raises(RuntimeError) as error:
        validate_otp_provider_configuration()
    message = str(error.value)
    assert "AUTH_WAHA_BASE_URL" in message
    assert WAHA_KEY not in message


def test_incomplete_twilio_configuration_fails_without_leaking_values(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUTH_SMS_ENABLED", "true")
    monkeypatch.setenv("AUTH_TWILIO_AUTH_TOKEN", TWILIO_TOKEN)
    with pytest.raises(RuntimeError) as error:
        validate_otp_provider_configuration()
    message = str(error.value)
    assert "AUTH_TWILIO_ACCOUNT_SID" in message
    assert TWILIO_TOKEN not in message


def test_both_enabled_validates_each_provider(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _enable_waha(monkeypatch)
    monkeypatch.setenv("AUTH_SMS_ENABLED", "true")
    with pytest.raises(RuntimeError) as error:
        validate_otp_provider_configuration()
    assert "AUTH_TWILIO_ACCOUNT_SID" in str(error.value)


def test_no_provider_in_a_non_test_environment_fails(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    with pytest.raises(RuntimeError) as error:
        validate_otp_provider_configuration()
    assert "No OTP delivery provider" in str(error.value)


def test_sofratesting_alone_does_not_bypass_startup_validation(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_TESTING", "1")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    with pytest.raises(RuntimeError):
        validate_otp_provider_configuration()


def test_harness_flag_without_pytest_does_not_bypass(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_TEST_HARNESS", "1")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    # pytest re-sets its marker at the start of the call phase, after fixtures.
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    with pytest.raises(RuntimeError):
        validate_otp_provider_configuration()


def test_pytest_process_detection_needs_loaded_pytest_and_marker() -> None:
    assert _is_pytest_process({}, "test_case (call)") is False
    assert _is_pytest_process({"pytest": object()}, None) is False
    assert _is_pytest_process({"pytest": object()}, "test_case (call)") is True


def test_pytest_harness_is_explicitly_bypassed(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_TEST_HARNESS", "1")
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "test_case (call)")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    validate_otp_provider_configuration()


def test_console_is_rejected_when_environment_contradicts_development(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_OTP_CONSOLE", "true")
    monkeypatch.setenv("SOFRA_ENV", "development")
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    with pytest.raises(RuntimeError):
        validate_otp_provider_configuration()

    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    with pytest.raises(RuntimeError):
        validate_otp_provider_configuration()

    monkeypatch.setenv("SOFRA_ENVIRONMENT", "development")
    validate_otp_provider_configuration()


def test_console_is_allowed_only_in_development(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_OTP_CONSOLE", "true")
    monkeypatch.setenv("SOFRA_ENV", "development")
    validate_otp_provider_configuration()

    monkeypatch.setenv("SOFRA_ENV", "production")
    with pytest.raises(RuntimeError):
        validate_otp_provider_configuration()
