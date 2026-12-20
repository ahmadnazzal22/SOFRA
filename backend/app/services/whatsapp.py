"""WhatsApp OTP delivery provider via the self-hosted WAHA gateway.

This provider calls WAHA at ``POST /api/sendText`` to send verification
codes through WhatsApp.  It is the *only* approved OTP channel -- there is
no SMS fallback, no Meta Cloud API, and no mock provider that pretends to
deliver without actually calling WAHA.

The provider is disabled by default and only becomes active when
``AUTH_WHATSAPP_ENABLED=true`` *and* ``AUTH_WHATSAPP_API_URL``,
``AUTH_WHATSAPP_API_KEY`` and ``AUTH_WHATSAPP_SESSION`` are all configured.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from app.services.otp import OtpDeliveryError

_API_TIMEOUT_SECONDS = 10


class WhatsAppOtpProvider:
    """Synchronous OTP provider that sends codes via the WAHA gateway."""

    def __init__(self) -> None:
        self.enabled = self._is_configured()

    @staticmethod
    def _is_configured() -> bool:
        enabled = os.getenv("AUTH_WHATSAPP_ENABLED", "").strip().lower() in {
            "1", "true", "yes", "on",
        }
        api_url = os.getenv("AUTH_WHATSAPP_API_URL", "").strip()
        api_key = os.getenv("AUTH_WHATSAPP_API_KEY", "").strip()
        session = os.getenv("AUTH_WHATSAPP_SESSION", "").strip()
        return bool(enabled and api_url and api_key and session)

    @property
    def api_url(self) -> str:
        return os.getenv("AUTH_WHATSAPP_API_URL", "").rstrip("/")

    @property
    def api_key(self) -> str:
        return os.getenv("AUTH_WHATSAPP_API_KEY", "")

    @property
    def session(self) -> str:
        return os.getenv("AUTH_WHATSAPP_SESSION", "")

    def _message_body(self, phone_e164: str, code: str) -> str:
        return (
            f"Your SOFRA verification code is: {code}\n"
            f"Do not share this code with anyone.\n"
            f"It expires in 2 minutes.\n"
            f"\n"
            f"---\n"
            f"SOFRA"
        )

    def send(self, phone_e164: str, code: str) -> None:
        """Send an OTP code via WhatsApp.

        Raises :class:`OtpDeliveryError` if WAHA does not accept the message.
        """
        if not self.enabled:
            raise OtpDeliveryError("WhatsApp OTP provider is not configured.")

        url = f"{self.api_url}/api/sendText"
        payload = {
            "session": self.session,
            "chatId": phone_e164,
            "text": self._message_body(phone_e164, code),
        }
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "X-Api-Key": self.api_key,
                "Accept": "application/json",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(
                request, timeout=_API_TIMEOUT_SECONDS
            ) as response:
                body = response.read().decode("utf-8")
                if not (200 <= response.status < 300):
                    raise OtpDeliveryError(
                        f"WhatsApp gateway returned HTTP {response.status}: {body}"
                    )
        except urllib.error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8")
            except Exception:  # pragma: no cover - best effort
                pass
            raise OtpDeliveryError(
                f"WhatsApp gateway returned HTTP {exc.code}: {body}"
            ) from exc
        except urllib.error.URLError as exc:
            raise OtpDeliveryError(
                f"WhatsApp gateway is unreachable: {exc}"
            ) from exc
        except TimeoutError as exc:
            raise OtpDeliveryError(
                "WhatsApp gateway request timed out."
            ) from exc
        except Exception as exc:  # pragma: no cover - unexpected
            raise OtpDeliveryError(
                f"WhatsApp delivery failed: {exc}"
            ) from exc
