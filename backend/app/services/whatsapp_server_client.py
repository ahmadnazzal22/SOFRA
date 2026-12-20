from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


def _base_url() -> str:
    return os.getenv("SOFRA_WHATSAPP_SERVER_URL", "").strip().rstrip("/")


def _token() -> str:
    return os.getenv("SOFRA_WHATSAPP_INTERNAL_TOKEN", "").strip()


def _enabled() -> bool:
    return bool(_base_url() and _token())


def _post(path: str, payload: dict[str, Any]) -> bool:
    if not _enabled():
        return False
    url = f"{_base_url()}{path}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {_token()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return 200 <= response.status < 300
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("WhatsApp server call failed: %s", exc)
        return False


def enqueue_text(
    recipient: str,
    body: str,
    *,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> bool:
    payload: dict[str, Any] = {"recipient": recipient, "body": body}
    if idempotency_key:
        payload["idempotency_key"] = idempotency_key
    if correlation_id:
        payload["correlation_id"] = correlation_id
    return _post("/v1/messages/text", payload)


def enqueue_template(
    recipient: str,
    template_name: str,
    *,
    language: str = "ar",
    variables: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> bool:
    payload: dict[str, Any] = {
        "recipient": recipient,
        "template_name": template_name,
        "language": language,
        "variables": variables or {},
    }
    if idempotency_key:
        payload["idempotency_key"] = idempotency_key
    if correlation_id:
        payload["correlation_id"] = correlation_id
    return _post("/v1/messages/template", payload)


def health() -> bool:
    if not _enabled():
        return False
    try:
        with urllib.request.urlopen(f"{_base_url()}/health", timeout=3) as response:
            return response.status == 200
    except Exception:
        return False