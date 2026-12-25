from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings


@dataclass
class MetaSendResult:
    meta_message_id: str
    status: str = "sent"


class MetaApiError(Exception):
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


def verify_webhook_signature(app_secret: str, raw_body: bytes, signature_header: str | None) -> bool:
    if not app_secret:
        # If no secret configured, verification is disabled (development only).
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature_header[len("sha256=") :]
    return hmac.compare_digest(expected, provided)


class MetaClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport

    async def send_text(self, recipient: str, body: str, preview_url: bool = False) -> MetaSendResult:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient.lstrip("+"),
            "type": "text",
            "text": {"body": body, "preview_url": preview_url},
        }
        return await self._send(payload)

    async def send_template(
        self,
        recipient: str,
        template_name: str,
        language: str = "ar",
        components: list[dict[str, Any]] | None = None,
        variables: dict[str, Any] | None = None,
    ) -> MetaSendResult:
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": recipient.lstrip("+"),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language},
                "components": components or [],
            },
        }
        return await self._send(payload)

    async def _send(self, payload: dict[str, Any]) -> MetaSendResult:
        if self.settings.mock_meta or not self.settings.meta_configured:
            # Safe mock: no network, no real message.
            return MetaSendResult(meta_message_id=f"mock-{uuid.uuid4().hex}")

        url = (
            f"{self.settings.graph_api_base_url}/{self.settings.graph_api_version}/"
            f"{self.settings.meta_phone_number_id}/messages"
        )
        headers = {
            "Authorization": f"Bearer {self.settings.meta_access_token}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(transport=self._transport, timeout=20.0) as client:
            try:
                response = await client.post(url, headers=headers, json=payload)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                raise MetaApiError(0, f"network error: {exc}", None) from exc
        if 200 <= response.status_code < 300:
            data = response.json()
            messages = data.get("messages") or []
            meta_id = messages[0].get("id") if messages else f"meta-{uuid.uuid4().hex}"
            return MetaSendResult(meta_message_id=meta_id)
        retry_after = None
        try:
            retry_after = float(response.headers.get("retry-after", ""))
        except (TypeError, ValueError):
            retry_after = None
        try:
            detail = response.json()
        except Exception:  # noqa: BLE001
            detail = response.text
        raise MetaApiError(response.status_code, str(detail), retry_after)