"""OTP delivery policy tests: template payload, fallback rules, error mapping.

Every test here is DB-free and contacts nothing: transports are injected fakes
and the environment is monkeypatched. Covers the P0-1 (Meta authentication
template), P0-3 (classification, HTTP mapping, redaction) and the P0-2 decision
logic that does not need a database session.
"""

from __future__ import annotations

import json
import logging
import urllib.error

import pytest

from app.api.routes.auth import (
    OTP_DELIVERY_RETRY_AFTER_SECONDS,
    OtpHttpError,
    _log_delivery_failure,
    delivery_http_error,
)
from app.services.otp import (
    DisabledOtpProvider,
    OtpConfigurationError,
    OtpDeliveryError,
    OtpDispatcher,
    OtpErrorCategory,
)
from app.services.otp_providers import (
    MetaCloudWhatsAppProvider,
    TransportResponse,
    TwilioSmsProvider,
    VendelSmsProvider,
    providers_from_environment,
    validate_provider_configuration,
)

TEMPLATE_NAME = "sofra_otp_auth"
TEMPLATE_LANGUAGE = "ar"


def _json(status: int, payload: object) -> TransportResponse:
    return TransportResponse(status=status, body=json.dumps(payload).encode("utf-8"))


class FakeTransport:
    """Records requests; returns scripted responses or raises scripted errors."""

    def __init__(self, script: list[object] | None = None) -> None:
        self.script = list(script or [])
        self.requests: list[tuple[str, dict, bytes]] = []

    def __call__(
        self, url: str, headers: dict, body: bytes, timeout: float
    ) -> TransportResponse:
        self.requests.append((url, dict(headers), body))
        step: object = self.script.pop(0) if self.script else 200
        if isinstance(step, Exception):
            raise step
        if isinstance(step, TransportResponse):
            return step
        return TransportResponse(status=int(step))  # type: ignore[arg-type]


def _whatsapp(
    transport: FakeTransport,
    *,
    template_name: str = TEMPLATE_NAME,
    template_language: str = TEMPLATE_LANGUAGE,
    template_button: str = "copy_code",
) -> MetaCloudWhatsAppProvider:
    return MetaCloudWhatsAppProvider(
        api_url="https://graph.example.test/v21.0",
        access_token="not-a-real-token",
        phone_number_id="1234567890",
        template_name=template_name,
        template_language=template_language,
        template_button=template_button,
        post_json=transport,
        retry_backoff_seconds=0.0,
    )


def _twilio(transport: FakeTransport, **overrides: object) -> TwilioSmsProvider:
    options: dict[str, object] = {
        "account_sid": "AC-not-real",
        "auth_token": "not-a-real-token",
        "from_number": "+962790000000",
        "api_url": "https://sms.example.test",
        "post_json": transport,
        "retry_backoff_seconds": 0.0,
    }
    options.update(overrides)
    return TwilioSmsProvider(**options)  # type: ignore[arg-type]


def _vendel(transport: FakeTransport, **overrides: object) -> VendelSmsProvider:
    options: dict[str, object] = {
        "base_url": "https://sms.example.test",
        "api_key": "vk_not-a-real-key",
        "post_json": transport,
        "retry_backoff_seconds": 0.0,
    }
    options.update(overrides)
    return VendelSmsProvider(**options)  # type: ignore[arg-type]


def _accepted() -> TransportResponse:
    return _json(200, {"status": "accepted"})


@pytest.fixture
def phone() -> str:
    return "+962790000201"


@pytest.fixture
def code() -> str:
    return "428193"


# ---------------------------------------------------------------------------
# P0-1: Meta authentication template payload
# ---------------------------------------------------------------------------


def test_payload_is_an_authentication_template_with_body_and_button(
    phone: str, code: str
) -> None:
    transport = FakeTransport([200])
    _whatsapp(transport).send(phone, code)

    body = transport.requests[0][2]
    payload = json.loads(body)

    assert payload["messaging_product"] == "whatsapp"
    assert payload["recipient_type"] == "individual"
    assert payload["to"] == "962790000201"
    assert payload["type"] == "template"
    # A free-form service message would be rejected outside the 24h window.
    assert "text" not in payload
    assert "interactive" not in payload

    template = payload["template"]
    assert template["name"] == TEMPLATE_NAME
    assert template["language"] == {"code": TEMPLATE_LANGUAGE}
    assert template["components"] == [
        {"type": "body", "parameters": [{"type": "text", "text": code}]},
        {
            "type": "button",
            "sub_type": "url",
            "index": "0",
            "parameters": [{"type": "text", "text": code}],
        },
    ]
    # Meta requires the code as both the body and the button parameter.
    assert body.decode("utf-8").count(code) == 2


def test_template_name_and_language_are_configurable(phone: str, code: str) -> None:
    transport = FakeTransport([200])
    _whatsapp(
        transport,
        template_name="another_template_2",
        template_language="en_US",
    ).send(phone, code)
    template = json.loads(transport.requests[0][2])["template"]
    assert template["name"] == "another_template_2"
    assert template["language"] == {"code": "en_US"}


def test_buttonless_template_omits_the_button_component(
    phone: str, code: str
) -> None:
    transport = FakeTransport([200])
    _whatsapp(transport, template_button="none").send(phone, code)
    payload = json.loads(transport.requests[0][2])
    assert [component["type"] for component in payload["template"]["components"]] == [
        "body"
    ]
    assert transport.requests[0][2].decode("utf-8").count(code) == 1


def test_one_tap_button_uses_the_same_url_component(phone: str, code: str) -> None:
    transport = FakeTransport([200])
    _whatsapp(transport, template_button="one_tap").send(phone, code)
    payload = json.loads(transport.requests[0][2])
    assert payload["template"]["components"][1] == {
        "type": "button",
        "sub_type": "url",
        "index": "0",
        "parameters": [{"type": "text", "text": code}],
    }


def test_missing_template_configuration_fails_closed() -> None:
    with pytest.raises(OtpConfigurationError) as exc_info:
        MetaCloudWhatsAppProvider(
            api_url="https://graph.example.test/v21.0",
            access_token="not-a-real-token",
            phone_number_id="1234567890",
        )
    assert "AUTH_WHATSAPP_TEMPLATE_NAME" in str(exc_info.value)
    assert "not-a-real-token" not in str(exc_info.value)


def test_missing_template_language_fails_closed() -> None:
    with pytest.raises(OtpConfigurationError, match="TEMPLATE_LANGUAGE"):
        MetaCloudWhatsAppProvider(
            api_url="https://graph.example.test/v21.0",
            access_token="not-a-real-token",
            phone_number_id="1234567890",
            template_name=TEMPLATE_NAME,
        )


@pytest.mark.parametrize(
    ("template_name", "template_language", "template_button"),
    [
        ("Sofra OTP", TEMPLATE_LANGUAGE, "copy_code"),
        ("sofra_otp", "AR", "copy_code"),
        ("sofra_otp", "ar-JO", "copy_code"),
        ("sofra_otp", TEMPLATE_LANGUAGE, "autofill"),
        ("", TEMPLATE_LANGUAGE, "copy_code"),
    ],
)
def test_invalid_template_configuration_is_rejected(
    template_name: str, template_language: str, template_button: str
) -> None:
    with pytest.raises(OtpConfigurationError):
        MetaCloudWhatsAppProvider(
            api_url="https://graph.example.test/v21.0",
            access_token="not-a-real-token",
            phone_number_id="1234567890",
            template_name=template_name,
            template_language=template_language,
            template_button=template_button,
        )


def test_template_validation_is_skipped_while_whatsapp_is_disabled() -> None:
    provider = MetaCloudWhatsAppProvider(
        api_url="", access_token="", phone_number_id=""
    )
    assert provider.enabled is False
    with pytest.raises(OtpDeliveryError) as exc_info:
        provider.send("+962790000201", "428193")
    assert exc_info.value.category is OtpErrorCategory.NOT_CONFIGURED


def test_a_template_less_provider_cannot_fall_back_to_free_form_text(
    phone: str, code: str
) -> None:
    """Second line of defence: blanking the template must not send anything."""
    transport = FakeTransport([200])
    provider = _whatsapp(transport)
    provider._template_name = ""  # simulate a runtime-mutated misconfiguration
    with pytest.raises(OtpConfigurationError, match="template"):
        provider.send(phone, code)
    assert transport.requests == []


# ---------------------------------------------------------------------------
# P0-1: startup / factory validation
# ---------------------------------------------------------------------------


def _clear_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "AUTH_WHATSAPP_ENABLED",
        "AUTH_WHATSAPP_API_URL",
        "AUTH_WHATSAPP_ACCESS_TOKEN",
        "AUTH_WHATSAPP_PHONE_NUMBER_ID",
        "AUTH_WHATSAPP_TEMPLATE_NAME",
        "AUTH_WHATSAPP_TEMPLATE_LANGUAGE",
        "AUTH_WHATSAPP_TEMPLATE_BUTTON",
        "AUTH_SMS_ENABLED",
        "AUTH_SMS_PROVIDER",
        "AUTH_SMS_API_URL",
        "AUTH_VENDEL_BASE_URL",
        "AUTH_VENDEL_API_KEY",
        "AUTH_VENDEL_DEVICE_ID",
        "AUTH_TWILIO_ACCOUNT_SID",
        "AUTH_TWILIO_AUTH_TOKEN",
        "AUTH_TWILIO_FROM_NUMBER",
        "AUTH_OTP_PROVIDER_TIMEOUT_SECONDS",
        "AUTH_OTP_PROVIDER_MAX_ATTEMPTS",
        "SOFRA_OTP_CONSOLE",
        "SOFRA_ENV",
        "SOFRA_ENVIRONMENT",
        "AUTH_OTP_CONSOLE_ALLOWED_NUMBERS",
    ):
        monkeypatch.delenv(name, raising=False)


def _enable_whatsapp(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> None:
    monkeypatch.setenv("AUTH_WHATSAPP_ENABLED", "true")
    values = {
        "AUTH_WHATSAPP_API_URL": "https://graph.example.test/v21.0",
        "AUTH_WHATSAPP_ACCESS_TOKEN": "not-a-real-token",
        "AUTH_WHATSAPP_PHONE_NUMBER_ID": "1234567890",
        "AUTH_WHATSAPP_TEMPLATE_NAME": TEMPLATE_NAME,
        "AUTH_WHATSAPP_TEMPLATE_LANGUAGE": TEMPLATE_LANGUAGE,
    }
    for name, value in {**values, **overrides}.items():
        if value:
            monkeypatch.setenv(name, value)
        else:
            monkeypatch.delenv(name, raising=False)


def test_startup_validation_is_a_noop_without_enabled_channels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)
    validate_provider_configuration()  # must not raise
    whatsapp, sms = providers_from_environment()
    assert isinstance(whatsapp, DisabledOtpProvider)
    assert isinstance(sms, DisabledOtpProvider)


def test_enabled_whatsapp_without_a_template_stops_the_deployment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)
    _enable_whatsapp(monkeypatch, AUTH_WHATSAPP_TEMPLATE_NAME="")
    with pytest.raises(OtpConfigurationError, match="AUTH_WHATSAPP_TEMPLATE_NAME"):
        validate_provider_configuration()


def test_enabled_whatsapp_with_bad_template_values_stops_the_deployment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)
    _enable_whatsapp(monkeypatch, AUTH_WHATSAPP_TEMPLATE_LANGUAGE="Arabic")
    with pytest.raises(OtpConfigurationError, match="TEMPLATE_LANGUAGE"):
        validate_provider_configuration()


def test_enabled_whatsapp_with_missing_credentials_stops_the_deployment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It must not be silently disabled: that is what bills SMS instead."""
    _clear_environment(monkeypatch)
    _enable_whatsapp(monkeypatch, AUTH_WHATSAPP_ACCESS_TOKEN="")
    with pytest.raises(OtpConfigurationError, match="AUTH_WHATSAPP_ACCESS_TOKEN"):
        validate_provider_configuration()


def test_complete_whatsapp_configuration_validates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_environment(monkeypatch)
    _enable_whatsapp(monkeypatch)
    validate_provider_configuration()
    whatsapp, sms = providers_from_environment()
    assert isinstance(whatsapp, MetaCloudWhatsAppProvider)
    assert whatsapp.enabled is True
    assert isinstance(sms, DisabledOtpProvider)


# ---------------------------------------------------------------------------
# P0-2 decision logic (no database): uncertain outcomes are never refunded
# ---------------------------------------------------------------------------


def test_timeout_is_classified_as_an_uncertain_transient_failure(
    phone: str, code: str
) -> None:
    transport = FakeTransport(
        [urllib.error.URLError("timed out"), urllib.error.URLError("timed out")]
    )
    with pytest.raises(OtpDeliveryError) as exc_info:
        _whatsapp(transport).send(phone, code)
    error = exc_info.value
    assert error.category is OtpErrorCategory.TRANSIENT_OUTAGE
    assert error.delivery_uncertain is True
    assert error.fallback_allowed is True


def test_server_error_is_uncertain_but_retryable_by_fallback(
    phone: str, code: str
) -> None:
    transport = FakeTransport([500])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _whatsapp(transport).send(phone, code)
    assert exc_info.value.delivery_uncertain is True


def test_client_error_is_certain_and_blocks_fallback(phone: str, code: str) -> None:
    transport = FakeTransport([403])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _whatsapp(transport).send(phone, code)
    assert exc_info.value.delivery_uncertain is False
    assert exc_info.value.fallback_allowed is False


def test_uncertainty_from_an_earlier_retry_is_not_discarded(
    phone: str, code: str
) -> None:
    """A retried 503 may have delivered even if the retry is then rejected.

    Twilio retries 5xx, so the second answer decides the *category*; the first
    answer decides the *uncertainty*. Refunding here would hand back an
    allowance for a message that may already exist.
    """
    transport = FakeTransport([503, _json(400, {"code": 21614, "message": "bad"})])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _twilio(transport).send(phone, code)
    error = exc_info.value
    assert len(transport.requests) == 2
    assert error.category is OtpErrorCategory.DESTINATION_UNAVAILABLE
    assert error.delivery_uncertain is True
    # The client is told the outcome is unknown, not that it was misconfigured.
    assert delivery_http_error(error).status_code == 504


def test_transport_error_then_client_error_stays_uncertain(
    phone: str, code: str
) -> None:
    transport = FakeTransport([urllib.error.URLError("reset by peer"), 400])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _twilio(transport).send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.MISCONFIGURED
    assert exc_info.value.delivery_uncertain is True
    assert len(transport.requests) == 2


def test_single_client_error_without_a_prior_attempt_stays_definitive(
    phone: str, code: str
) -> None:
    """The taint rule must not turn every rejection into an unknown outcome."""
    transport = FakeTransport([400])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _twilio(transport).send(phone, code)
    error = exc_info.value
    assert len(transport.requests) == 1
    assert error.delivery_uncertain is False
    assert delivery_http_error(error).status_code == 503


def test_exhausted_server_error_retries_stay_uncertain(
    phone: str, code: str
) -> None:
    transport = FakeTransport([500, 500])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _twilio(transport).send(phone, code)
    assert len(transport.requests) == 2
    assert exc_info.value.delivery_uncertain is True


def test_vendel_no_devices_rejection_is_a_definitive_non_delivery(
    phone: str, code: str
) -> None:
    """Vendel's documented 503/no_devices creates no message, so it is refundable.

    The documented error response carries no ``message_ids`` (that belongs to
    the 200 success shape), so the send allowance must be returned instead of
    being charged for a message that never existed.
    """
    transport = FakeTransport([_json(503, {"error": "no_devices"})])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _vendel(transport, max_attempts=1).send(phone, code)
    error = exc_info.value
    assert error.category is OtpErrorCategory.TRANSIENT_OUTAGE
    assert error.delivery_uncertain is False
    # Still advertised as retryable (it is capacity, not a configuration bug).
    mapped = delivery_http_error(error)
    assert mapped.status_code == 503
    assert mapped.code == "otp_delivery_unavailable"


def test_vendel_generic_server_error_stays_uncertain(phone: str, code: str) -> None:
    """Only the documented marker proves non-delivery; any other 5xx does not."""
    transport = FakeTransport([_json(503, {"message": "upstream unavailable"})])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _vendel(transport, max_attempts=1).send(phone, code)
    assert exc_info.value.delivery_uncertain is True
    assert delivery_http_error(exc_info.value).status_code == 504


def test_vendel_no_devices_after_an_ambiguous_attempt_stays_uncertain(
    phone: str, code: str
) -> None:
    """A definitive rejection only proves non-delivery for *that* attempt."""
    transport = FakeTransport([_json(500, {}), _json(503, {"error": "no_devices"})])
    with pytest.raises(OtpDeliveryError) as exc_info:
        _vendel(transport, max_attempts=2).send(phone, code)
    assert len(transport.requests) == 2
    assert exc_info.value.delivery_uncertain is True


def test_rate_limit_and_outage_are_fallback_eligible(phone: str, code: str) -> None:
    for status in (429, 502):
        with pytest.raises(OtpDeliveryError) as exc_info:
            _whatsapp(FakeTransport([status])).send(phone, code)
        assert exc_info.value.fallback_allowed is True


# ---------------------------------------------------------------------------
# P0-3: fallback policy
# ---------------------------------------------------------------------------


def test_permanent_authentication_error_never_reaches_paid_sms(
    phone: str, code: str
) -> None:
    whatsapp = FakeTransport([_json(401, {"error": {"code": 190}})])
    sms = FakeTransport([_accepted()])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))

    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.MISCONFIGURED
    assert sms.requests == []


def test_invalid_template_error_never_reaches_paid_sms(
    phone: str, code: str
) -> None:
    # 132000: the template parameters do not match the approved template.
    whatsapp = FakeTransport([_json(400, {"error": {"code": 132000}})])
    sms = FakeTransport([_accepted()])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))

    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.TEMPLATE_INVALID
    assert exc_info.value.fallback_allowed is False
    assert sms.requests == []


def test_missing_template_window_error_never_reaches_paid_sms(
    phone: str, code: str
) -> None:
    # 131047: re-engagement required / outside the 24-hour window.
    whatsapp = FakeTransport([_json(400, {"error": {"code": 131047}})])
    sms = FakeTransport([_accepted()])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))
    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.TEMPLATE_INVALID
    assert sms.requests == []


def test_undeliverable_destination_never_reaches_paid_sms(
    phone: str, code: str
) -> None:
    whatsapp = FakeTransport([_json(400, {"error": {"code": 131026}})])
    sms = FakeTransport([_accepted()])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))
    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.DESTINATION_UNAVAILABLE
    assert sms.requests == []


def test_transient_outage_still_uses_the_fallback(phone: str, code: str) -> None:
    whatsapp = FakeTransport([503])
    sms = FakeTransport([_accepted()])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))
    assert dispatcher.send(phone, code) == "sms"
    assert len(sms.requests) == 1


def test_whatsapp_rate_limit_still_uses_the_fallback(phone: str, code: str) -> None:
    whatsapp = FakeTransport([429])
    sms = FakeTransport([_accepted()])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))
    assert dispatcher.send(phone, code) == "sms"


def test_disabled_primary_reports_the_sms_cause_directly(
    phone: str, code: str
) -> None:
    """With WhatsApp disabled there is no fallback miss: the SMS cause stands."""
    sms = FakeTransport([_json(400, {"error": "invalid_phone_number"})])
    dispatcher = OtpDispatcher(DisabledOtpProvider(), _vendel(sms))
    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.DESTINATION_UNAVAILABLE


def test_quota_exhaustion_is_its_own_class(phone: str, code: str) -> None:
    sms = FakeTransport([_json(402, {"error": "quota_exceeded"})])
    dispatcher = OtpDispatcher(DisabledOtpProvider(), _vendel(sms))
    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.QUOTA_EXHAUSTED
    assert exc_info.value.delivery_uncertain is False


def test_certain_primary_failure_then_certain_sms_failure_is_not_uncertain(
    phone: str, code: str
) -> None:
    whatsapp = FakeTransport([429])  # capacity, no retry, no ambiguity
    sms = FakeTransport([_json(401, {"error": "unauthorized"})])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))
    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.FALLBACK_FAILED
    assert exc_info.value.delivery_uncertain is False
    assert len(whatsapp.requests) == 1
    assert len(sms.requests) == 1


def test_uncertain_primary_failure_marks_the_fallback_failure_uncertain(
    phone: str, code: str
) -> None:
    whatsapp = FakeTransport(
        [urllib.error.URLError("timed out"), urllib.error.URLError("timed out")]
    )
    sms = FakeTransport([_json(401, {"error": "unauthorized"})])
    dispatcher = OtpDispatcher(_whatsapp(whatsapp), _vendel(sms))
    with pytest.raises(OtpDeliveryError) as exc_info:
        dispatcher.send(phone, code)
    assert exc_info.value.category is OtpErrorCategory.FALLBACK_FAILED
    assert exc_info.value.delivery_uncertain is True


def test_unverifiable_vendel_response_is_uncertain_and_single_shot(
    phone: str, code: str
) -> None:
    """A 2xx without a status is not a delivery claim; it may still have landed."""
    transport = FakeTransport([_json(200, {"message_ids": ["msg1"]})])
    with pytest.raises(OtpDeliveryError) as exc_info:
        VendelSmsProvider(
            base_url="https://sms.example.test",
            api_key="vk_not-a-real-key",
            post_json=transport,
            retry_backoff_seconds=0.0,
        ).send(phone, code)
    assert exc_info.value.delivery_uncertain is True
    assert len(transport.requests) == 1


# ---------------------------------------------------------------------------
# P0-3: stable HTTP mapping and Retry-After
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("category", "status_code", "code", "retry_after"),
    [
        (OtpErrorCategory.NOT_CONFIGURED, 503, "otp_delivery_not_configured", None),
        (OtpErrorCategory.MISCONFIGURED, 503, "otp_delivery_misconfigured", None),
        (OtpErrorCategory.TEMPLATE_INVALID, 503, "otp_delivery_misconfigured", None),
        (
            OtpErrorCategory.DESTINATION_UNAVAILABLE,
            422,
            "otp_destination_unavailable",
            None,
        ),
        (OtpErrorCategory.QUOTA_EXHAUSTED, 503, "otp_delivery_unavailable", 60),
        (OtpErrorCategory.TRANSIENT_OUTAGE, 503, "otp_delivery_unavailable", 60),
        (OtpErrorCategory.OUTCOME_UNKNOWN, 504, "otp_delivery_outcome_unknown", 60),
        (OtpErrorCategory.FALLBACK_FAILED, 503, "otp_delivery_unavailable", 60),
    ],
)
def test_every_category_maps_to_a_stable_http_response(
    category: OtpErrorCategory, status_code: int, code: str, retry_after: int | None
) -> None:
    mapped = delivery_http_error(
        OtpDeliveryError("provider detail", category=category)
    )
    assert isinstance(mapped, OtpHttpError)
    assert mapped.status_code == status_code
    assert mapped.code == code
    if retry_after is None:
        assert mapped.headers is None
    else:
        assert mapped.headers == {"Retry-After": str(retry_after)}
        assert retry_after == OTP_DELIVERY_RETRY_AFTER_SECONDS


def test_uncertain_outcome_maps_to_504_regardless_of_category() -> None:
    mapped = delivery_http_error(
        OtpDeliveryError(
            "timed out",
            category=OtpErrorCategory.TRANSIENT_OUTAGE,
            delivery_uncertain=True,
        )
    )
    assert mapped.status_code == 504
    assert mapped.code == "otp_delivery_outcome_unknown"
    assert mapped.headers == {"Retry-After": str(OTP_DELIVERY_RETRY_AFTER_SECONDS)}


def test_missing_configuration_is_distinct_from_provider_rejection() -> None:
    missing = delivery_http_error(
        OtpDeliveryError("", category=OtpErrorCategory.NOT_CONFIGURED)
    )
    rejected = delivery_http_error(
        OtpDeliveryError("", category=OtpErrorCategory.MISCONFIGURED)
    )
    outage = delivery_http_error(
        OtpDeliveryError("", category=OtpErrorCategory.TRANSIENT_OUTAGE)
    )
    assert missing.code == "otp_delivery_not_configured"
    assert rejected.code == "otp_delivery_misconfigured"
    assert outage.code == "otp_delivery_unavailable"
    assert len({missing.code, rejected.code, outage.code}) == 3


def test_error_bodies_never_echo_provider_text(phone: str, code: str) -> None:
    transport = FakeTransport(
        [_json(400, {"error": {"code": 132000, "message": f"bad param {phone}"}})]
    )
    with pytest.raises(OtpDeliveryError) as exc_info:
        _whatsapp(transport).send(phone, code)
    mapped = delivery_http_error(exc_info.value)
    body = json.dumps({"detail": mapped.detail, "code": mapped.code})
    assert phone not in body
    assert code not in body
    assert "bad param" not in body
    assert "not-a-real-token" not in body
    assert "graph.example.test" not in body


# ---------------------------------------------------------------------------
# P0-3: redacted structured logging
# ---------------------------------------------------------------------------


def test_failure_log_carries_no_otp_phone_or_credential(
    caplog: pytest.LogCaptureFixture,
) -> None:
    phone = "+962790000201"
    code = "428193"
    error = OtpDeliveryError(
        f"whatsapp-provider rejected {phone} while sending {code}",
        category=OtpErrorCategory.TEMPLATE_INVALID,
    )
    with caplog.at_level(logging.WARNING, logger="app.api.routes.auth"):
        _log_delivery_failure(error, "registration")
    logged = caplog.text
    assert "otp_delivery_failed" in logged
    assert phone not in logged
    assert code not in logged
    assert "not-a-real-token" not in logged
    record = caplog.records[-1]
    assert record.event == "otp.delivery_failed"  # type: ignore[attr-defined]
    assert record.error_category == "template_invalid"  # type: ignore[attr-defined]
    assert record.send_allowance_refunded is True  # type: ignore[attr-defined]


def test_application_startup_validates_the_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The FastAPI lifespan must fail closed before serving any request."""
    import asyncio

    from app.main import app

    async def boot() -> None:
        async with app.router.lifespan_context(app):
            pass

    _clear_environment(monkeypatch)
    asyncio.run(boot())  # no channel enabled: a normal boot

    _clear_environment(monkeypatch)
    _enable_whatsapp(monkeypatch, AUTH_WHATSAPP_TEMPLATE_NAME="")
    with pytest.raises(OtpConfigurationError, match="AUTH_WHATSAPP_TEMPLATE_NAME"):
        asyncio.run(boot())


def test_application_handler_renders_detail_and_code() -> None:
    """The response body keeps ``detail`` as a string and adds ``code``."""
    import asyncio

    from app.main import otp_delivery_error_handler

    uncertain = delivery_http_error(
        OtpDeliveryError(
            "timed out",
            category=OtpErrorCategory.TRANSIENT_OUTAGE,
            delivery_uncertain=True,
        )
    )
    handler = otp_delivery_error_handler
    response = asyncio.run(handler(None, uncertain))  # type: ignore[arg-type]
    assert response.status_code == 504
    assert json.loads(response.body) == {
        "detail": "Phone verification is temporarily unavailable.",
        "code": "otp_delivery_outcome_unknown",
    }
    assert response.headers["retry-after"] == str(OTP_DELIVERY_RETRY_AFTER_SECONDS)

    misconfigured = delivery_http_error(
        OtpDeliveryError("", category=OtpErrorCategory.TEMPLATE_INVALID)
    )
    response = asyncio.run(handler(None, misconfigured))  # type: ignore[arg-type]
    assert response.status_code == 503
    assert json.loads(response.body)["code"] == "otp_delivery_misconfigured"
    assert response.headers.get("retry-after") is None


def test_uncertain_failure_log_says_the_allowance_was_not_refunded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = OtpDeliveryError(
        "whatsapp-provider could not be reached.",
        category=OtpErrorCategory.TRANSIENT_OUTAGE,
        delivery_uncertain=True,
    )
    with caplog.at_level(logging.WARNING, logger="app.api.routes.auth"):
        _log_delivery_failure(error, "registration")
    record = caplog.records[-1]
    assert record.delivery_uncertain is True  # type: ignore[attr-defined]
    assert record.send_allowance_refunded is False  # type: ignore[attr-defined]
