"""OTP provider layer tests (no real provider is ever contacted)."""

from __future__ import annotations

import json
import urllib.error
from urllib.parse import parse_qs

import pytest

from app.services.otp import (
    DisabledOtpProvider,
    OtpDeliveryError,
    OtpDispatcher,
)
from app.services.otp_providers import (
    HttpResult,
    TwilioSmsProvider,
    WahaOtpProvider,
    generate_message_id,
    providers_from_environment,
)


class FakeTransport:
    """Records POST requests; returns scripted results or raises errors."""

    def __init__(self, script: list[object]) -> None:
        self.script = list(script)
        self.requests: list[tuple[str, dict, bytes]] = []

    def __call__(
        self, url: str, headers: dict, body: bytes, timeout: float
    ) -> HttpResult:
        self.requests.append((url, dict(headers), body))
        if not self.script:
            raise AssertionError(f"unexpected POST {url}")
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, HttpResult):
            return step
        return HttpResult(int(step), _message_body())


class FakeGet:
    """Records GET requests; defaults to a healthy WORKING session."""

    def __init__(self, script: list[object] | None = None) -> None:
        self.script = list(script or [])
        self.requests: list[tuple[str, dict]] = []

    def __call__(self, url: str, headers: dict, timeout: float) -> HttpResult:
        self.requests.append((url, dict(headers)))
        if not self.script:
            return HttpResult(200, _session_body())
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, HttpResult):
            return step
        return HttpResult(int(step), _session_body())


def _message_body(
    message_id: str = "true_962790000201@c.us_ABC123",
    *,
    ack: int = 1,
    ack_name: str = "SERVER",
) -> bytes:
    return json.dumps(
        {
            "id": message_id,
            "fromMe": True,
            "source": "api",
            "ack": ack,
            "ackName": ack_name,
            "_data": {"Status": 2},
        }
    ).encode("utf-8")


def _session_body(
    status: str = "WORKING", reachout: object = None
) -> bytes:
    return json.dumps(
        {
            "name": "sofra-test",
            "status": status,
            "me": {
                "id": "970593664057@c.us",
                "reachoutTimelock": reachout,
            },
        }
    ).encode("utf-8")


@pytest.fixture
def phone() -> str:
    return "+962790000201"


@pytest.fixture
def code() -> str:
    return "428193"


def _whatsapp(
    transport: FakeTransport, get: FakeGet | None = None
) -> WahaOtpProvider:
    return WahaOtpProvider(
        base_url="http://waha.example.test:3000",
        api_key="not-a-real-token",
        session_name="sofra-test",
        post_json=transport,
        get_json=get or FakeGet(),
        retry_backoff_seconds=0.0,
    )


def _sms(transport: FakeTransport) -> TwilioSmsProvider:
    return TwilioSmsProvider(
        account_sid="AC-not-real",
        auth_token="not-a-real-token",
        from_number="+962790000000",
        api_url="https://sms.example.test",
        post_json=transport,
        retry_backoff_seconds=0.0,
    )


def test_whatsapp_success_payload_and_channel(phone: str, code: str) -> None:
    transport = FakeTransport([HttpResult(201, _message_body())])
    provider = _whatsapp(transport)
    dispatcher = OtpDispatcher(provider, DisabledOtpProvider())
    result = dispatcher.send(phone, code)
    assert result.channel == "whatsapp"
    assert result.message_id == "true_962790000201@c.us_ABC123"
    assert result.reconcilable is True
    url, headers, body = transport.requests[0]
    assert url == "http://waha.example.test:3000/api/sendText"
    assert headers["X-Api-Key"] == "not-a-real-token"
    payload = json.loads(body)
    assert payload["chatId"] == "962790000201@c.us"
    assert payload["session"] == "sofra-test"
    assert code in payload["text"]
    # A caller-supplied id makes a lost response reconcilable.
    assert payload["id"].startswith("3EB0")
    assert len(payload["id"]) == 22


def test_whatsapp_destination_is_derived_from_the_submitted_number(
    phone: str, code: str
) -> None:
    transport = FakeTransport([HttpResult(201, _message_body())])
    _whatsapp(transport).send(phone, code)
    _, _, body = transport.requests[0]
    assert json.loads(body)["chatId"] == "962790000201@c.us"


def test_whatsapp_http_failure_is_ambiguous_and_suppresses_sms(
    phone: str, code: str
) -> None:
    whatsapp = FakeTransport([HttpResult(500, b'{"error":"boom"}')])
    get = FakeGet([HttpResult(200, _session_body()), HttpResult(404, b"")])
    sms = FakeTransport([HttpResult(201)])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp, get), _sms(sms))
    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.ambiguous is True
    assert len(whatsapp.requests) == 1
    assert len(sms.requests) == 0


def test_definitive_whatsapp_rejection_falls_back_to_sms(
    phone: str, code: str
) -> None:
    whatsapp = FakeTransport([HttpResult(403)])
    sms = FakeTransport([HttpResult(201)])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _sms(sms))
    result = dispatcher.send(phone, code)
    assert result.channel == "sms"
    assert len(whatsapp.requests) == 1
    assert len(sms.requests) == 1


def test_both_providers_failing_raises_delivery_error(phone: str, code: str) -> None:
    whatsapp = FakeTransport([HttpResult(403)])
    sms = FakeTransport([HttpResult(401)])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _sms(sms))
    with pytest.raises(OtpDeliveryError):
        dispatcher.send(phone, code)
    assert len(whatsapp.requests) == 1
    assert len(sms.requests) == 1


def test_whatsapp_2xx_without_message_id_is_rejected(phone: str, code: str) -> None:
    """A 2xx with no message id must not be treated as a real send."""
    transport = FakeTransport([HttpResult(200, b"{}")])
    provider = _whatsapp(transport)
    with pytest.raises(OtpDeliveryError) as exc_info:
        provider.send(phone, code)
    assert "unreadable" in str(exc_info.value)
    # The message may have been created without a usable id, so the outcome is
    # uncertain and must not fall back to SMS.
    assert exc_info.value.ambiguous is True
    assert code not in str(exc_info.value)


def test_whatsapp_empty_2xx_body_is_rejected(phone: str, code: str) -> None:
    transport = FakeTransport([HttpResult(201, b"")])
    with pytest.raises(OtpDeliveryError):
        _whatsapp(transport).send(phone, code)


def test_whatsapp_2xx_with_ack_error_is_rejected(phone: str, code: str) -> None:
    body = json.dumps(
        {
            "id": "true_962790000201@c.us_ABC123",
            "ack": -1,
            "ackName": "ERROR",
            "_data": {"isSendFailure": True},
        }
    ).encode()
    transport = FakeTransport([HttpResult(201, body)])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _whatsapp(transport).send(phone, code)
    assert "failed" in str(exc_info.value)
    assert exc_info.value.ambiguous is False


def test_transport_timeout_is_reconciled_by_id_not_retried(
    phone: str, code: str
) -> None:
    transport = FakeTransport([urllib.error.URLError("timed out")])
    get = FakeGet([HttpResult(200, _session_body()), HttpResult(404, b"")])
    provider = _whatsapp(transport, get)
    with pytest.raises(OtpDeliveryError) as exc_info:
        provider.send(phone, code)
    message = str(exc_info.value)
    assert exc_info.value.ambiguous is True
    assert "not-a-real-token" not in message
    assert code not in message
    # Exactly one POST: a lost response is looked up, never blindly repeated.
    assert len(transport.requests) == 1
    assert "new-message-id" not in get.requests[0][0]


def test_lost_response_found_by_id_counts_as_accepted(
    phone: str, code: str
) -> None:
    transport = FakeTransport([urllib.error.URLError("reset by peer")])
    get = FakeGet(
        [
            HttpResult(200, _session_body()),
            HttpResult(200, _message_body("true_962790000201@c.us_ABC123")),
        ]
    )
    provider = _whatsapp(transport, get)
    result = provider.send(phone, code, message_id="3EB0AAAAAAAAAAAAAAAAAA")
    assert result.message_id == "true_962790000201@c.us_ABC123"
    assert result.ack == 1
    assert len(transport.requests) == 1
    # The lookup used the caller-supplied id that was sent.
    sent = json.loads(transport.requests[0][2])
    assert sent["id"] == "3EB0AAAAAAAAAAAAAAAAAA"
    assert "3EB0AAAAAAAAAAAAAAAAAA" in get.requests[-1][0]


def test_http_error_is_not_retried(phone: str, code: str) -> None:
    transport = FakeTransport([HttpResult(403)])
    provider = _whatsapp(transport)
    with pytest.raises(OtpDeliveryError) as exc_info:
        provider.send(phone, code)
    assert "HTTP 403" in str(exc_info.value)
    assert len(transport.requests) == 1


def test_preflight_refuses_non_working_session(phone: str, code: str) -> None:
    transport = FakeTransport([])
    get = FakeGet([HttpResult(200, _session_body(status="SCAN_QR_CODE"))])
    provider = _whatsapp(transport, get)
    with pytest.raises(OtpDeliveryError) as exc_info:
        provider.send(phone, code)
    assert "not working" in str(exc_info.value)
    assert exc_info.value.ambiguous is False
    assert len(transport.requests) == 0


def test_preflight_refuses_active_reachout_timelock(phone: str, code: str) -> None:
    transport = FakeTransport([])
    get = FakeGet(
        [
            HttpResult(
                200,
                _session_body(
                    reachout={
                        "enforcementType": "DEFAULT",
                        "isActive": True,
                        "timeEnforcementEnds": 1800000000,
                    }
                ),
            )
        ]
    )
    provider = _whatsapp(transport, get)
    with pytest.raises(OtpDeliveryError) as exc_info:
        provider.send(phone, code)
    assert "new chats" in str(exc_info.value)
    assert len(transport.requests) == 0


def test_preflight_transport_error_does_not_block_the_send(
    phone: str, code: str
) -> None:
    transport = FakeTransport([HttpResult(201, _message_body())])
    get = FakeGet([urllib.error.URLError("status endpoint down")])
    provider = _whatsapp(transport, get)
    result = provider.send(phone, code)
    assert result.message_id
    assert len(transport.requests) == 1


def test_status_lookup_maps_device_and_read_acks(phone: str, code: str) -> None:
    get = FakeGet([HttpResult(200, _message_body(ack=2, ack_name="DEVICE"))])
    provider = _whatsapp(FakeTransport([]), get)
    status = provider.fetch_status("962790000201@c.us", "ABC123")
    assert status is not None
    assert status.ack == 2


def test_disabled_provider_is_skipped_by_dispatcher(phone: str, code: str) -> None:
    sms = FakeTransport([HttpResult(201)])
    dispatcher = OtpDispatcher(DisabledOtpProvider(), _sms(sms))
    assert dispatcher.send(phone, code).channel == "sms"


def test_all_providers_disabled_raises(phone: str, code: str) -> None:
    dispatcher = OtpDispatcher(DisabledOtpProvider(), DisabledOtpProvider())
    with pytest.raises(OtpDeliveryError):
        dispatcher.send(phone, code)


def test_twilio_payload_uses_basic_auth_and_form_encoding(
    phone: str, code: str
) -> None:
    transport = FakeTransport([HttpResult(201)])
    _sms(transport).send(phone, code)
    url, headers, body = transport.requests[0]
    assert url == "https://sms.example.test/Accounts/AC-not-real/Messages.json"
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert headers["Authorization"].startswith("Basic ")
    form = parse_qs(body.decode("utf-8"))
    assert form["To"] == [phone]
    assert code in form["Body"][0]


def test_provider_disabled_without_credentials(phone: str, code: str) -> None:
    provider = WahaOtpProvider(base_url="", api_key="", session_name="")
    assert provider.enabled is False
    with pytest.raises(OtpDeliveryError):
        provider.send(phone, code)


@pytest.mark.parametrize(
    "base_url",
    [
        "http:///missing-host",
        "http://waha.example.test:3000?token=not-a-real-token",
        "http://user:pass@waha.example.test:3000",
        "http://waha.example.test:3000#fragment",
    ],
)
def test_whatsapp_rejects_ambiguous_api_urls(base_url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        WahaOtpProvider(
            base_url=base_url,
            api_key="not-a-real-token",
            session_name="sofra-test",
        )


def test_twilio_rejects_non_https_api_url() -> None:
    with pytest.raises(ValueError, match="HTTPS URL"):
        TwilioSmsProvider(
            account_sid="AC-not-real",
            auth_token="not-a-real-token",
            from_number="+962790000000",
            api_url="http://sms.example.test",
        )


def test_environment_factory_disables_providers_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTH_WAHA_ENABLED", raising=False)
    monkeypatch.delenv("AUTH_SMS_ENABLED", raising=False)
    whatsapp, sms = providers_from_environment()
    assert isinstance(whatsapp, DisabledOtpProvider)
    assert isinstance(sms, DisabledOtpProvider)


def test_invalid_provider_retry_configuration_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTH_WAHA_ENABLED", "true")
    monkeypatch.setenv("AUTH_WAHA_BASE_URL", "http://waha.example.test:3000")
    monkeypatch.setenv("AUTH_WAHA_API_KEY", "not-a-real-token")
    monkeypatch.setenv("AUTH_WAHA_SESSION", "sofra-test")
    monkeypatch.setenv("AUTH_OTP_PROVIDER_TIMEOUT_SECONDS", "not-an-integer")

    with pytest.raises(RuntimeError, match="must be an integer"):
        providers_from_environment()


def test_successful_whatsapp_suppresses_the_sms_fallback(phone: str, code: str) -> None:
    """Primary channel success must not produce a duplicate delivery."""
    whatsapp = FakeTransport([HttpResult(201, _message_body())])
    sms = FakeTransport([HttpResult(201)])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _sms(sms))
    assert dispatcher.send(phone, code).channel == "whatsapp"
    assert len(whatsapp.requests) == 1
    assert len(sms.requests) == 0


def test_generated_message_id_is_whatsapp_shaped() -> None:
    first = generate_message_id()
    second = generate_message_id()
    assert first != second
    assert first.startswith("3EB0")
    assert len(first) == 22
    assert all(char in "0123456789ABCDEF" for char in first[4:])


def test_sms_provider_errors_never_include_the_code_or_credentials(
    phone: str, code: str
) -> None:
    transport = FakeTransport([HttpResult(401)])
    provider = _sms(transport)
    with pytest.raises(OtpDeliveryError) as exc_info:
        provider.send(phone, code)
    message = str(exc_info.value)
    assert code not in message
    assert "not-a-real-token" not in message
    assert "AC-not-real" not in message
    assert phone not in message


def test_environment_factory_enables_only_complete_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUTH_WAHA_ENABLED", "true")
    monkeypatch.setenv("AUTH_WAHA_BASE_URL", "http://waha.example.test:3000")
    monkeypatch.delenv("AUTH_WAHA_API_KEY", raising=False)
    monkeypatch.setenv("AUTH_SMS_ENABLED", "true")
    monkeypatch.setenv("AUTH_TWILIO_ACCOUNT_SID", "AC-not-real")
    monkeypatch.setenv("AUTH_TWILIO_AUTH_TOKEN", "not-a-real-token")
    monkeypatch.setenv("AUTH_TWILIO_FROM_NUMBER", "+962790000000")
    whatsapp, sms = providers_from_environment()
    # WhatsApp misses credentials: stays disabled despite the flag.
    assert isinstance(whatsapp, DisabledOtpProvider)
    # Twilio has a complete configuration: enabled (but never contacted).
    assert isinstance(sms, TwilioSmsProvider)
    assert sms.enabled is True
