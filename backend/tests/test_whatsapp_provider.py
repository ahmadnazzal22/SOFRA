"""اختبارات مزوّد واتساب (WhatsApp OTP provider) عبر WAHA.

لا تُرسَل رسائل حقيقية في هذه الاختبارات؛ يتم محاكاة الاستجابة من الخادم.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch
from urllib.error import URLError

import pytest

from app.services.otp import OtpDeliveryError
from app.services.whatsapp import WhatsAppOtpProvider


class _FakeResponse:
    """استجابة HTTP מזוيفة لاختبار مزوّد واتساب بدون إرسال رسائل حقيقية."""

    def __init__(self, status: int, body: str = "") -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body.encode("utf-8")

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: Any) -> None:
        return None


def _env(monkeypatch: pytest.MonkeyPatch, **kwargs: str) -> None:
    for key, value in kwargs.items():
        monkeypatch.setenv(key, value)


def _provider(monkeypatch: pytest.MonkeyPatch) -> WhatsAppOtpProvider:
    _env(
        monkeypatch,
        AUTH_WHATSAPP_ENABLED="true",
        AUTH_WHATSAPP_API_URL="http://127.0.0.1:3100",
        AUTH_WHATSAPP_API_KEY="test-key-123",
        AUTH_WHATSAPP_SESSION="sofra-test",
    )
    return WhatsAppOtpProvider()


# --- عدم التهيئة عند عدم وجود متغيرات البيئة ---


def test_provider_not_configured_without_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """المزوّد غير مفعّل عند غياب متغيرات البيئة المطلوبة."""
    monkeypatch.delenv("AUTH_WHATSAPP_ENABLED", raising=False)
    monkeypatch.delenv("AUTH_WHATSAPP_API_URL", raising=False)
    monkeypatch.delenv("AUTH_WHATSAPP_API_KEY", raising=False)
    monkeypatch.delenv("AUTH_WHATSAPP_SESSION", raising=False)
    provider = WhatsAppOtpProvider()
    assert provider.enabled is False
    with pytest.raises(OtpDeliveryError):
        provider.send("+962790000001", "123456")


def test_provider_enabled_only_when_all_vars_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """يُفعّل المزوّد فقط عند ضبط كل المتغيرات."""
    _env(
        monkeypatch,
        AUTH_WHATSAPP_ENABLED="true",
        AUTH_WHATSAPP_API_URL="http://127.0.0.1:3100",
        AUTH_WHATSAPP_API_KEY="test-key",
    )
    monkeypatch.delenv("AUTH_WHATSAPP_SESSION", raising=False)
    provider = WhatsAppOtpProvider()
    assert provider.enabled is False


# --- المسار الصحيح وشكل الـ payload ---


def test_send_uses_correct_endpoint_and_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """يُستدعى نقطة النهاية الصحيحة مع الجسم الصحيح (session, chatId, text)."""
    provider = _provider(monkeypatch)

    captured: dict[str, Any] = {}

    def fake_urlopen(request, timeout=None):
        captured["url"] = request.full_url
        captured["method"] = request.method
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(200, '{"id":"msg-1"}')

    with patch(
        "app.services.whatsapp.urllib.request.urlopen",
        side_effect=fake_urlopen,
    ):
        provider.send("+962790000001", "123456")

    assert captured["url"] == "http://127.0.0.1:3100/api/sendText"
    assert captured["method"] == "POST"
    headers = {k.lower(): v for k, v in captured["headers"].items()}
    assert headers["x-api-key"] == "test-key-123"
    assert headers["content-type"] == "application/json"
    assert captured["body"]["session"] == "sofra-test"
    assert captured["body"]["chatId"] == "+962790000001"
    assert "123456" in captured["body"]["text"]
    assert "verification code" in captured["body"]["text"]


# --- عنونة API key في الرأس (ليس في الكود) ---


def test_api_key_in_header_not_in_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """المفتاح السري يُرسل فقط في رأس X-Api-Key وليس في جسم الطلب."""
    provider = _provider(monkeypatch)

    captured: dict[str, Any] = {}

    def fake_urlopen(request, timeout=None):
        captured["headers"] = dict(request.header_items())
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(200, '{"id":"msg-1"}')

    with patch(
        "app.services.whatsapp.urllib.request.urlopen",
        side_effect=fake_urlopen,
    ):
        provider.send("+962790000001", "123456")

    assert "authorization" not in {k.lower() for k in captured["headers"]}
    headers = {k.lower(): v for k, v in captured["headers"].items()}
    assert "x-api-key" in headers
    assert "api_key" not in captured["body"]
    assert "token" not in captured["body"]


# --- معالجة الأخطاء ---


def test_non_2xx_response_raises_delivery_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """استجابة غير ناجحة من WAHA تُترجم إلى OtpDeliveryError."""
    provider = _provider(monkeypatch)

    def fake_urlopen(request, timeout=None):
        return _FakeResponse(500, "Internal Server Error")

    with patch(
        "app.services.whatsapp.urllib.request.urlopen",
        side_effect=fake_urlopen,
    ):
        with pytest.raises(OtpDeliveryError) as exc:
            provider.send("+962790000001", "123456")
    assert "500" in str(exc.value)


def test_connection_failure_raises_delivery_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """فشل الاتصال بواجهة WAHA يُترجم إلى OtpDeliveryError."""
    provider = _provider(monkeypatch)

    def fake_urlopen(request, timeout=None):
        raise URLError("connection refused")

    with patch(
        "app.services.whatsapp.urllib.request.urlopen",
        side_effect=fake_urlopen,
    ):
        with pytest.raises(OtpDeliveryError) as exc:
            provider.send("+962790000001", "123456")
    assert "unreachable" in str(exc.value).lower()


def test_timeout_raises_delivery_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """انتهاز المهلة يُترجم إلى OtpDeliveryError."""
    provider = _provider(monkeypatch)

    def fake_urlopen(request, timeout=None):
        raise TimeoutError("timed out")

    with patch(
        "app.services.whatsapp.urllib.request.urlopen",
        side_effect=fake_urlopen,
    ):
        with pytest.raises(OtpDeliveryError) as exc:
            provider.send("+962790000001", "123456")
    assert "timed out" in str(exc.value).lower()


def test_successful_200_returns_normally(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """استجابة 200 من WAHA تُنجز الإرسال بنجاح."""
    provider = _provider(monkeypatch)

    def fake_urlopen(request, timeout=None):
        return _FakeResponse(200, '{"id":"msg-1"}')

    with patch(
        "app.services.whatsapp.urllib.request.urlopen",
        side_effect=fake_urlopen,
    ):
        provider.send("+962790000001", "123456")
