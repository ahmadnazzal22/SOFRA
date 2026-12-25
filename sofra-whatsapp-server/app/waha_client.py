from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings
from app.meta_client import MetaApiError
from app.services.message_service import render_template_body
from app.storage import list_templates


@dataclass
class WahaSendResult:
    waha_message_id: str
    status: str = "sent"

    @property
    def meta_message_id(self) -> str:
        """Provider-agnostic alias used by the worker to store the outbound id."""
        return self.waha_message_id


class WahaApiError(MetaApiError):
    def __init__(self, status_code: int, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.retry_after = retry_after

    @property
    def retryable(self) -> bool:
        if self.status_code == 429:
            return True
        return 500 <= self.status_code < 600


def verify_waha_webhook_signature(secret: str, raw_body: bytes, signature_header: str | None) -> bool:
    if not secret:
        return False
    if not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip().lower())


class WahaClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport

    @property
    def _base_url(self) -> str:
        return self.settings.waha_base_url.rstrip("/")

    def _chat_id(self, recipient: str) -> str:
        digits = recipient.strip().lstrip("+").replace(" ", "")
        return f"{digits}@c.us"

    async def send_text(self, recipient: str, body: str, preview_url: bool = False) -> WahaSendResult:
        if self.settings.mock_meta or not self.settings.waha_configured:
            return WahaSendResult(waha_message_id=f"waha-mock-{uuid.uuid4().hex}")

        url = f"{self._base_url}/api/sendText"
        headers = {"Content-Type": "application/json"}
        if self.settings.waha_api_key:
            headers["X-Api-Key"] = self.settings.waha_api_key
        payload = {
            "session": self.settings.waha_session,
            "chatId": self._chat_id(recipient),
            "text": body,
        }
        async with httpx.AsyncClient(transport=self._transport, timeout=self.settings.waha_timeout_seconds) as client:
            try:
                response = await client.post(url, headers=headers, json=payload)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                raise WahaApiError(0, f"network error: {exc}", None) from exc
        if 200 <= response.status_code < 300:
            data = {}
            try:
                data = response.json()
            except Exception:  # noqa: BLE001
                data = {}
            msg_id = data.get("id") or data.get("messageId") or f"waha-{uuid.uuid4().hex}"
            return WahaSendResult(waha_message_id=str(msg_id))
        retry_after = None
        try:
            retry_after = float(response.headers.get("retry-after", ""))
        except (TypeError, ValueError):
            retry_after = None
        try:
            detail = response.json()
        except Exception:  # noqa: BLE001
            detail = response.text
        raise WahaApiError(response.status_code, str(detail), retry_after)

    async def send_template(
        self,
        recipient: str,
        template_name: str,
        language: str = "ar",
        components: list[dict[str, Any]] | None = None,
        variables: dict[str, Any] | None = None,
    ) -> WahaSendResult:
        templates = { (t["name"], t["language"]): t for t in list_templates(self.settings.db_path) }
        local = templates.get((template_name, language)) or templates.get((template_name, "ar"))
        if local is not None:
            body = render_template_body(local["body"], variables or {})
        else:
            body = template_name
        return await self.send_text(recipient, body)