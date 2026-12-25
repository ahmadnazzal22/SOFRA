import json
import uuid
from dataclasses import dataclass
from decimal import Decimal

import pytest

from app.services.payments import (
    PaymentConfigurationError,
    PaymentIntentRequest,
    PaymentProviderError,
    PayTabsPaymentProvider,
    format_amount,
    provider_from_environment,
)


@dataclass
class _Call:
    url: str
    headers: dict[str, str]
    body: dict[str, object]
    timeout: float


class _Transport:
    """Scripted transport: one response or exception per call."""

    def __init__(self, *responses):
        self._responses = list(responses)
        self.calls: list[_Call] = []

    def __call__(self, url, headers, body, timeout):
        from app.services.otp_providers import TransportResponse

        self.calls.append(
            _Call(
                url=url, headers=dict(headers), body=json.loads(body), timeout=timeout
            )
        )
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, TransportResponse):
            return response
        return TransportResponse(
            status=response[0],
            body=json.dumps(response[1]).encode("utf-8"),
        )


def _provider(transport, **overrides) -> PayTabsPaymentProvider:
    options = {
        "profile_id": "123456",
        "server_key": "SJTESTKEY-do-not-log",
        "region": "JOR",
        "callback_url": "https://api.sofra.test/payments/callback",
        "return_url": "https://app.sofra.test/payments/return",
        "transport": transport,
        "retry_backoff_seconds": 0,
    }
    options.update(overrides)
    return PayTabsPaymentProvider(**options)


def _request(amount: Decimal = Decimal("12.5"), currency: str = "JOD"):
    return PaymentIntentRequest(
        order_id=uuid.UUID("11111111-2222-4333-8444-555555555555"),
        amount=amount,
        currency=currency,
        idempotency_key="idem-key-1",
    )


def test_jod_amounts_are_quantised_to_three_decimals() -> None:
    assert format_amount(Decimal("12.5"), "JOD") == "12.500"
    assert format_amount(Decimal("0.001"), "JOD") == "0.001"
    assert format_amount(Decimal("12.50"), "USD") == "12.50"


def test_excess_precision_is_rejected_not_rounded() -> None:
    with pytest.raises(PaymentProviderError, match="at most 3 decimal places"):
        format_amount(Decimal("12.5555"), "JOD")


def test_non_positive_amounts_are_rejected() -> None:
    with pytest.raises(PaymentProviderError, match="positive"):
        format_amount(Decimal("0"), "JOD")


def test_create_intent_sends_the_documented_payload() -> None:
    transport = _Transport(
        (200, {"tran_ref": "TST2026001", "redirect_url": "https://pay.test/x"})
    )
    provider = _provider(transport)

    intent = provider.create_intent(_request())

    assert intent.provider_reference == "TST2026001"
    assert intent.checkout_url == "https://pay.test/x"
    assert intent.status == "pending"
    call = transport.calls[0]
    assert call.url == "https://secure-jordan.paytabs.com/payment/request"
    assert call.headers["authorization"] == "SJTESTKEY-do-not-log"
    assert call.body["profile_id"] == "123456"
    assert call.body["tran_type"] == "sale"
    assert call.body["tran_class"] == "ecom"
    assert call.body["cart_currency"] == "JOD"
    assert call.body["cart_amount"] == "12.500"
    assert call.body["cart_id"] == "11111111-2222-4333-8444-555555555555"
    assert call.body["callback"] == "https://api.sofra.test/payments/callback"
    assert call.body["return"] == "https://app.sofra.test/payments/return"
    # Only documented PayTabs request fields are sent; an unknown field would be
    # silently ignored today and could start being rejected without warning.
    assert "cart_idempotency_key" not in call.body


def test_only_jod_is_enabled() -> None:
    provider = _provider(_Transport())

    with pytest.raises(PaymentProviderError, match="not enabled"):
        provider.create_intent(_request(currency="USD"))


def test_credentials_are_never_echoed_in_errors() -> None:
    transport = _Transport((401, {"message": "bad key"}))
    provider = _provider(transport)

    with pytest.raises(PaymentProviderError) as error:
        provider.create_intent(_request())

    assert "SJTESTKEY" not in str(error.value)
    assert "merchant credentials" in str(error.value)


def test_a_transient_server_error_is_retried_once() -> None:
    transport = _Transport(
        (500, {}),
        (200, {"tran_ref": "TST2026002"}),
    )
    provider = _provider(transport, max_attempts=2)

    intent = provider.create_intent(_request())

    assert intent.provider_reference == "TST2026002"
    assert len(transport.calls) == 2


def test_a_4xx_is_not_retried() -> None:
    transport = _Transport((400, {}))
    provider = _provider(transport, max_attempts=3)

    with pytest.raises(PaymentProviderError):
        provider.create_intent(_request())

    assert len(transport.calls) == 1


def test_unreachable_provider_is_reported() -> None:
    transport = _Transport(OSError("connect failed"), OSError("connect failed"))
    provider = _provider(transport, max_attempts=2)

    with pytest.raises(PaymentProviderError, match="could not be reached"):
        provider.create_intent(_request())

    assert len(transport.calls) == 2


def test_a_response_without_a_transaction_reference_is_rejected() -> None:
    provider = _provider(_Transport((200, {"redirect_url": "https://pay.test/x"})))

    with pytest.raises(PaymentProviderError, match="transaction reference"):
        provider.create_intent(_request())


def test_malformed_json_is_rejected() -> None:
    transport = _Transport()
    provider = _provider(transport)
    from app.services.otp_providers import TransportResponse

    transport._responses = [TransportResponse(status=200, body=b"<html>")]

    with pytest.raises(PaymentProviderError, match="not valid JSON"):
        provider.create_intent(_request())


@pytest.mark.parametrize(
    ("response_status", "expected"),
    [
        ("A", "authorised"),
        ("H", "pending"),
        ("P", "pending"),
        ("V", "cancelled"),
        ("E", "failed"),
        ("D", "declined"),
        ("X", "expired"),
        ("Z", "unknown"),
    ],
)
def test_query_maps_paytabs_statuses(response_status: str, expected: str) -> None:
    transport = _Transport(
        (
            200,
            {
                "tran_ref": "TST1",
                "payment_result": {"response_status": response_status},
            },
        )
    )
    provider = _provider(transport)

    intent = provider.get_intent("TST1")

    assert intent.status == expected
    assert transport.calls[0].url == "https://secure-jordan.paytabs.com/payment/query"
    assert transport.calls[0].body == {"profile_id": "123456", "tran_ref": "TST1"}


def test_an_unpaid_transaction_is_pending() -> None:
    provider = _provider(_Transport((200, {"tran_ref": "TST1"})))

    assert provider.get_intent("TST1").status == "pending"


def test_a_query_exposes_the_paid_amount_for_reconciliation() -> None:
    provider = _provider(
        _Transport(
            (
                200,
                {
                    "tran_ref": "TST1",
                    "cart_amount": "12.500",
                    "cart_currency": "jod",
                    "payment_result": {"response_status": "A"},
                },
            )
        )
    )

    intent = provider.get_intent("TST1")

    assert intent.amount == Decimal("12.500")
    assert intent.currency == "JOD"


def test_a_query_for_another_transaction_is_rejected() -> None:
    provider = _provider(_Transport((200, {"tran_ref": "TST-OTHER"})))

    with pytest.raises(PaymentProviderError, match="different transaction"):
        provider.get_intent("TST1")


def test_non_finite_amounts_are_rejected() -> None:
    for value in (Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
        with pytest.raises(PaymentProviderError):
            format_amount(value, "JOD")


def test_provider_is_disabled_without_environment_selection(monkeypatch) -> None:
    monkeypatch.delenv("PAYMENTS_PROVIDER", raising=False)

    assert provider_from_environment() is None


def test_an_unknown_provider_is_a_configuration_error(monkeypatch) -> None:
    monkeypatch.setenv("PAYMENTS_PROVIDER", "stripe")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "123456")
    monkeypatch.setenv("PAYTABS_SERVER_KEY", "key")

    with pytest.raises(PaymentConfigurationError, match="must be 'paytabs'"):
        provider_from_environment()


def test_partial_paytabs_configuration_fails_closed(monkeypatch) -> None:
    monkeypatch.setenv("PAYMENTS_PROVIDER", "paytabs")
    monkeypatch.delenv("PAYTABS_PROFILE_ID", raising=False)
    monkeypatch.delenv("PAYTABS_SERVER_KEY", raising=False)

    with pytest.raises(PaymentConfigurationError, match="PAYTABS_PROFILE_ID"):
        provider_from_environment()


def test_a_complete_environment_builds_the_provider(monkeypatch) -> None:
    monkeypatch.setenv("PAYMENTS_PROVIDER", "paytabs")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "123456")
    monkeypatch.setenv("PAYTABS_SERVER_KEY", "key")
    monkeypatch.setenv("PAYTABS_REGION", "JOR")
    monkeypatch.setenv("PAYMENTS_TIMEOUT_SECONDS", "5")

    provider = provider_from_environment()

    assert isinstance(provider, PayTabsPaymentProvider)


def test_insecure_callback_urls_are_rejected() -> None:
    with pytest.raises(PaymentConfigurationError, match="HTTPS"):
        _provider(_Transport(), callback_url="http://api.sofra.test/callback")


def test_unknown_regions_are_rejected() -> None:
    with pytest.raises(PaymentConfigurationError, match="PAYTABS_REGION"):
        _provider(_Transport(), region="ATLANTIS")
