from __future__ import annotations

import json
import logging
from typing import Any

from app.core.logging import JsonFormatter, RedactingFilter, redact_value


def _record(
    msg: str,
    args: Any = (),
    exc_info: tuple[type[BaseException], BaseException, None] | None = None,
) -> logging.LogRecord:
    return logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=args,
        exc_info=exc_info,
    )


def test_redacting_filter_removes_secret(monkeypatch) -> None:
    monkeypatch.setenv("PAYTABS_SERVER_KEY", "super-secret-value-12345678")
    record = _record("key=super-secret-value-12345678")
    RedactingFilter().filter(record)
    assert "super-secret-value-12345678" not in record.getMessage()


def test_redacting_filter_removes_headers_pii_and_card_data() -> None:
    record = _record(
        "Authorization: Bearer opaque-access-token-123 "
        "x-finance-signature: signature-value-456 "
        "customer@example.com +962791234567 4111111111111111"
    )
    RedactingFilter().filter(record)
    rendered = record.getMessage()
    assert "opaque-access-token-123" not in rendered
    assert "signature-value-456" not in rendered
    assert "customer@example.com" not in rendered
    assert "+962791234567" not in rendered
    assert "4111111111111111" not in rendered
    assert "Authorization=[REDACTED]" in rendered
    assert "[REDACTED_EMAIL]" in rendered


def test_redacting_filter_redacts_structured_args_without_mutating_input() -> None:
    original = {
        "authorization": "Bearer opaque-access-token-123",
        "customer": {"email": "customer@example.com", "phone": "+962791234567"},
        "safe": "order-1",
    }
    record = _record("structured %s", ({"payload": original},))
    RedactingFilter().filter(record)
    rendered = record.getMessage()
    assert "opaque-access-token-123" not in rendered
    assert "customer@example.com" not in rendered
    assert "+962791234567" not in rendered
    assert "order-1" in rendered
    # The caller's object must not be modified by the log filter.
    assert original["authorization"] == "Bearer opaque-access-token-123"
    assert original["customer"]["email"] == "customer@example.com"


def test_json_formatter_redacts_exception_traceback() -> None:
    error = RuntimeError(
        "provider rejected Authorization: Bearer opaque-access-token-123 "
        "for customer@example.com"
    )
    record = _record(
        "webhook failed",
        exc_info=(RuntimeError, error, None),
    )
    RedactingFilter().filter(record)
    rendered = JsonFormatter().format(record)
    payload = json.loads(rendered)
    assert "opaque-access-token-123" not in rendered
    assert "customer@example.com" not in rendered
    assert "RuntimeError" in payload["exception"]


def test_redact_value_covers_lists_and_sensitive_keys() -> None:
    redacted = redact_value(
        [
            {"server_key": "secret-value-123456", "note": "card=4111111111111111"},
            "call customer@example.com",
        ]
    )
    assert redacted[0]["server_key"] == "[REDACTED]"
    assert "4111111111111111" not in str(redacted)
    assert "customer@example.com" not in str(redacted)
