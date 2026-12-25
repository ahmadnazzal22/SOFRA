from __future__ import annotations

import re
import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.storage import get_message, get_message_by_idempotency, insert_message, now

_VALID_RECIPIENT = re.compile(r"^\+?[0-9]{7,15}$")


def _validate_recipient(recipient: str) -> str:
    normalized = recipient.strip()
    if not _VALID_RECIPIENT.fullmatch(normalized):
        raise ValueError("recipient must be an E.164-like phone number.")
    if not normalized.startswith("+"):
        normalized = "+" + normalized
    return normalized


def enqueue_message(
    settings: Settings,
    *,
    recipient: str,
    kind: str,
    payload: dict[str, Any],
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
    template_name: str | None = None,
) -> dict[str, Any]:
    db_path = settings.db_path
    recipient = _validate_recipient(recipient)
    if kind not in {"text", "template"}:
        raise ValueError("kind must be 'text' or 'template'.")
    if idempotency_key:
        existing = get_message_by_idempotency(db_path, idempotency_key)
        if existing is not None:
            return existing
    message_id = str(uuid.uuid4())
    instant = now()
    row = {
        "id": message_id,
        "idempotency_key": idempotency_key,
        "correlation_id": correlation_id,
        "recipient": recipient,
        "kind": kind,
        "template_name": template_name,
        "payload": payload,
        "status": "queued",
        "attempts": 0,
        "max_attempts": settings.max_attempts,
        "next_attempt_at": instant,
        "created_at": instant,
        "updated_at": instant,
    }
    try:
        insert_message(db_path, row)
    except sqlite3.IntegrityError:
        if idempotency_key:
            existing = get_message_by_idempotency(db_path, idempotency_key)
            if existing is not None:
                return existing
        raise
    return get_message(db_path, message_id)  # type: ignore[return-value]


def render_template_body(body: str, variables: dict[str, Any]) -> str:
    # Simple {{key}} substitution, safe for Arabic/Unicode.
    def replacer(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        value = variables.get(key, "")
        return str(value)

    return re.sub(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}", replacer, body)


def message_summary(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": message["id"],
        "recipient": message["recipient"],
        "kind": message["kind"],
        "template_name": message["template_name"],
        "status": message["status"],
        "attempts": message["attempts"],
        "meta_message_id": message["meta_message_id"],
        "error_code": message["error_code"],
        "error_message": message["error_message"],
        "correlation_id": message["correlation_id"],
        "created_at": datetime.fromtimestamp(message["created_at"], tz=UTC).isoformat(),
        "updated_at": datetime.fromtimestamp(message["updated_at"], tz=UTC).isoformat(),
    }