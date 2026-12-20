"""Runtime validation for security-sensitive configuration.

The helpers here are intentionally *advisory*: they report missing configuration
instead of raising during import, so that test suites and non-security features
keep working.  Production deployments are expected to call
``validate_security_settings`` at startup and fail closed when a required secret
is absent.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


class SecurityConfigurationError(RuntimeError):
    """Raised at startup when a production deployment is missing a secret."""


@dataclass
class SecuritySettingsReport:
    missing: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing


_REQUIRED_WHEN_ENABLED = {
    "PAYTABS_ENABLED": [
        "PAYTABS_PROFILE_ID",
        "PAYTABS_SERVER_KEY",
    ],
    "AUTH_WHATSAPP_ENABLED": [
        "AUTH_WHATSAPP_API_URL",
        "AUTH_WHATSAPP_ACCESS_TOKEN",
        "AUTH_WHATSAPP_PHONE_NUMBER_ID",
    ],
    "AUTH_SMS_ENABLED": [
        "AUTH_SMS_API_URL",
        "AUTH_TWILIO_ACCOUNT_SID",
        "AUTH_TWILIO_AUTH_TOKEN",
        "AUTH_TWILIO_FROM_NUMBER",
    ],
}

_ALWAYS_REQUIRED = ("AUTH_JWT_SIGNING_SECRET", "AUTH_OTP_HMAC_SECRET")


def validate_security_settings() -> SecuritySettingsReport:
    report = SecuritySettingsReport()
    for name in _ALWAYS_REQUIRED:
        if not os.getenv(name):
            report.missing.append(name)
    for flag, keys in _REQUIRED_WHEN_ENABLED.items():
        if os.getenv(flag, "false").lower() in {"1", "true", "yes", "on"}:
            for key in keys:
                if not os.getenv(key):
                    report.missing.append(key)
    # MFA encryption: exactly one source.
    has_env = bool(os.getenv("AUTH_MFA_ENCRYPTION_KEY"))
    has_file = bool(os.getenv("AUTH_MFA_ENCRYPTION_KEY_FILE"))
    if not has_env and not has_file:
        report.missing.append("AUTH_MFA_ENCRYPTION_KEY or AUTH_MFA_ENCRYPTION_KEY_FILE")
    if has_env and has_file:
        report.warnings.append(
            "Both MFA encryption sources are set; the file source is preferred."
        )
    # Database URLs
    for name in ("DATABASE_URL", "TEST_DATABASE_URL"):
        if not os.getenv(name):
            report.missing.append(name)
    return report


def strict_security_mode() -> bool:
    """Production (or an explicit opt-in) must fail closed on missing secrets."""
    if os.getenv("SOFRA_SECURITY_STRICT", "").lower() in {"1", "true", "yes", "on"}:
        return True
    return os.getenv("SOFRA_ENV", "").strip().lower() in {"production", "prod"}


def enforce_security_settings(*, strict: bool | None = None) -> SecuritySettingsReport:
    """Validate configuration at startup without ever logging a value.

    Local development and the test suite only get a warning, so a missing
    optional provider key never blocks work.  A production process raises
    instead of serving traffic with an unset signing secret.
    """
    report = validate_security_settings()
    if strict is None:
        if os.getenv("SOFRA_TESTING") == "1":
            return report
        strict = strict_security_mode()
    if report.missing:
        names = ", ".join(sorted(set(report.missing)))
        if strict:
            # Names only: a value must never reach a log or an exception.
            raise SecurityConfigurationError(
                f"Missing required security configuration: {names}"
            )
        logger.warning("Missing security configuration (not fatal here): %s", names)
    for warning in report.warnings:
        logger.warning("Security configuration warning: %s", warning)
    return report