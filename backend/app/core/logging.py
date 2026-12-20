"""Structured logging for SOFRA.

The formatter emits one JSON object per line so logs can be ingested by any
monitoring stack without a vendor-specific agent.  Sensitive values are redacted
before they reach a handler, and request/correlation identifiers are attached
from the per-request context variables.
"""

from __future__ import annotations

import json
import logging
import os
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

REQUEST_ID: ContextVar[str | None] = ContextVar("sofra_request_id", default=None)
CORRELATION_ID: ContextVar[str | None] = ContextVar(
    "sofra_correlation_id", default=None
)

_SENSITIVE_ENV_MARKERS = ("SECRET", "KEY", "TOKEN", "PASSWORD", "PASSWD")
_SENSITIVE_KEY_MARKERS = (
    "SECRET",
    "KEY",
    "TOKEN",
    "PASSWORD",
    "PASSWD",
    "AUTHORIZATION",
    "SIGNATURE",
    "EMAIL",
    "PHONE",
    "CARD",
)
_SENSITIVE_VALUE_PATTERNS = (
    # Header values and credential assignments. Authorization/Signature are
    # never safe to log, even when they do not carry an env-backed secret.
    (
        re.compile(
            r"(?i)\b(authorization|x-finance-signature|signature)\s*[:=]\s*"
            r"(?:bearer\s+[A-Za-z0-9\-._~+/]+=*|\S+)"
        ),
        r"\1=[REDACTED]",
    ),
    (
        re.compile(
            r"(?i)\b(password|secret|token|api[_-]?key|server[_-]?key)\s*[:=]\s*\S+"
        ),
        r"\1=[REDACTED]",
    ),
    (
        re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*"),
        "Bearer [REDACTED_TOKEN]",
    ),
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"), "[REDACTED_CARD_NUMBER]"),
    (re.compile(r"(?<!\d)\+?\d[\d\s\-()]{7,18}\d(?!\d)"), "[REDACTED_PHONE]"),
)


def redact_text(value: str) -> str:
    """Redact secrets and personal/payment identifiers from free-form text."""
    redacted = value
    for name, env_value in os.environ.items():
        if not env_value or len(env_value) < 8:
            continue
        if any(marker in name.upper() for marker in _SENSITIVE_ENV_MARKERS):
            redacted = redacted.replace(env_value, "[REDACTED]")
    for pattern, replacement in _SENSITIVE_VALUE_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def redact_value(value: Any) -> Any:
    """Recursively redact log/audit structured values without mutating inputs."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            key: (
                "[REDACTED]"
                if any(
                    marker in str(key).upper() for marker in _SENSITIVE_KEY_MARKERS
                )
                else redact_value(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact_value(item) for item in value]
    return value


_redact_text = redact_text


class RedactingFilter(logging.Filter):
    """Redact known secret values from every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact_text(str(record.msg))
            if record.args:
                record.args = redact_value(record.args)
            if record.exc_text:
                record.exc_text = redact_text(record.exc_text)
        except Exception:  # pragma: no cover - logging must never fail
            return True
        return True


def _safe_get_message(record: logging.LogRecord) -> str:
    """Safely format a log record's message.

    Logging must never fail: if the message format string and arguments don't
    match, fall back to the raw message string rather than crashing the
    application.
    """
    try:
        return record.getMessage()
    except Exception:  # pragma: no cover - defensive logging
        return str(record.msg)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _safe_get_message(record),
        }
        request_id = REQUEST_ID.get()
        correlation_id = CORRELATION_ID.get()
        if request_id is not None:
            payload["request_id"] = request_id
        if correlation_id is not None:
            payload["correlation_id"] = correlation_id
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        # Copy a small, safe set of extra fields.
        for key in ("method", "path", "status_code", "duration_ms"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging() -> None:
    level_name = os.getenv("SOFRA_LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    root = logging.getLogger()
    root.setLevel(level)
    # Remove handlers installed by basicConfig or test harnesses so structured
    # output is consistent.
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactingFilter())
    root.addHandler(handler)
    # Keep noisy third-party loggers at WARNING.
    for name in ("uvicorn.access", "sqlalchemy.engine"):
        logging.getLogger(name).setLevel(logging.WARNING)