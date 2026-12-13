"""DB-free proof that the caller's idempotency key reaches PayTabs.

The HTTP client is replaced with a recorder: no network, no credentials and no
provider traffic. This test only inspects the exact JSON payload we would post.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.services import payments
from app.services.money import MoneyError
from app.services.payments import (
    PaymentIntentRequest,
    PaymentProviderError,
    PayTabsPaymentProvider,
)


class _Response:
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._data


class _RecordingClient:
    def __init__(self, data: dict[str, Any], calls: list[dict[str, Any]]) -> None:
        self._data = data
        self._calls = calls

    def __enter__(self) -> "_RecordingClient":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def post(self, url: str, *, json: dict[str, Any], headers: dict[str, str]) -> Any:
        self._calls.append({"url": url, "json": json, "headers": headers})
        return _Response(self._data)


def test_paytabs_payload_carries_caller_idempotency_key(monkeypatch: Any) -> None:
    monkeypatch.setenv("PAYTABS_ENABLED", "true")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "123456")
    monkeypatch.setenv("PAYTABS_SERVER_KEY", "local-server-key")
    monkeypatch.setenv("PAYTABS_REGION", "jordan")

    order_id = uuid.uuid4()
    intent_id = uuid.uuid4()
    key = "caller-key-42"
    calls: list[dict[str, Any]] = []
    response = {
        "tran_ref": "TST123",
        "redirect_url": "https://paytabs.invalid/checkout",
        "user_defined": {"udf1": key},
        "payment_result": {"response_status": "P"},
    }
    monkeypatch.setattr(
        payments.httpx,
        "Client",
        lambda *a, **k: _RecordingClient(response, calls),
    )

    provider = PayTabsPaymentProvider()
    result = provider.create_intent(
        PaymentIntentRequest(
            order_id=order_id,
            intent_id=intent_id,
            amount=Decimal("10.000"),
            currency="JOD",
            idempotency_key=key,
        )
    )

    assert len(calls) == 1
    payload = calls[0]["json"]
    assert payload["user_defined"] == {"udf1": key}
    assert payload["cart_id"] == str(intent_id)
    assert payload["cart_amount"] == "10.000"
    assert payload["cart_currency"] == "JOD"
    assert str(order_id) in payload["cart_description"]
    assert result.idempotency_key == key


def test_paytabs_amount_is_jod_half_up_and_rejects_float_or_bool(
    monkeypatch: Any,
) -> None:
    monkeypatch.setenv("PAYTABS_ENABLED", "true")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "123456")
    monkeypatch.setenv("PAYTABS_SERVER_KEY", "local-server-key")
    # The region is mandatory and has no implicit fallback; this test is about
    # amount rounding, so it declares the practice region explicitly.
    monkeypatch.setenv("PAYTABS_REGION", "jordan")
    calls: list[dict[str, Any]] = []
    response = {
        "tran_ref": "TST124",
        "redirect_url": "https://paytabs.invalid/checkout",
        "payment_result": {"response_status": "P"},
    }
    monkeypatch.setattr(
        payments.httpx,
        "Client",
        lambda *a, **k: _RecordingClient(response, calls),
    )
    provider = PayTabsPaymentProvider()

    provider.create_intent(
        PaymentIntentRequest(
            order_id=uuid.uuid4(),
            intent_id=uuid.uuid4(),
            amount=Decimal("10.0005"),
            currency="JOD",
            idempotency_key="half-up-key",
        )
    )
    assert calls[0]["json"]["cart_amount"] == "10.001"

    for bad in (10.0005, True):
        with pytest.raises(MoneyError):
            provider.create_intent(
                PaymentIntentRequest(
                    order_id=uuid.uuid4(),
                    intent_id=uuid.uuid4(),
                    amount=bad,
                    currency="JOD",
                    idempotency_key=f"bad-money-{bad}",
                )
            )
    assert len(calls) == 1


def _paytabs_env(monkeypatch: Any) -> None:
    monkeypatch.setenv("PAYTABS_ENABLED", "true")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "123456")
    monkeypatch.setenv("PAYTABS_SERVER_KEY", "local-server-key")
    monkeypatch.setenv("PAYTABS_REGION", "jordan")


def test_paytabs_refund_request_binds_the_original_sale(monkeypatch: Any) -> None:
    _paytabs_env(monkeypatch)
    refund_id = str(uuid.uuid4())
    calls: list[dict[str, Any]] = []
    response = {
        "tran_ref": "REF999",
        "cart_id": refund_id,
        "cart_amount": "3.000",
        "cart_currency": "JOD",
        "payment_result": {"response_status": "A"},
    }
    monkeypatch.setattr(
        payments.httpx, "Client", lambda *a, **k: _RecordingClient(response, calls)
    )

    result = PayTabsPaymentProvider().refund_intent(
        provider_reference="TST123",
        amount=Decimal("3.000"),
        currency="JOD",
        reason="customer return",
        cart_id=refund_id,
    )

    assert len(calls) == 1
    assert calls[0]["url"].endswith("/payment/request")
    payload = calls[0]["json"]
    assert payload["tran_type"] == "refund"
    assert payload["tran_ref"] == "TST123"
    assert payload["cart_amount"] == "3.000"
    assert payload["cart_currency"] == "JOD"
    assert payload["cart_id"] == refund_id
    assert result.provider_reference == "REF999"
    assert result.original_reference == "TST123"
    assert result.cart_id == refund_id
    assert result.status == "succeeded"
    assert result.amount == Decimal("3.000")
    assert result.failure_code == ""


def test_paytabs_refund_query_maps_pending_and_rejects_a_foreign_transaction(
    monkeypatch: Any,
) -> None:
    _paytabs_env(monkeypatch)
    pending = {
        "tran_ref": "REF999",
        "cart_id": str(uuid.uuid4()),
        "cart_amount": "3.000",
        "cart_currency": "JOD",
        "payment_result": {"response_status": "P"},
    }
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        payments.httpx, "Client", lambda *a, **k: _RecordingClient(pending, calls)
    )
    provider = PayTabsPaymentProvider()

    queried = provider.get_refund("REF999")
    assert calls[0]["url"].endswith("/payment/query")
    assert queried.status == "pending"
    assert queried.amount == Decimal("3.000")
    assert queried.cart_id == pending["cart_id"]

    declined = dict(pending)
    declined["payment_result"] = {"response_status": "D"}
    monkeypatch.setattr(
        payments.httpx, "Client", lambda *a, **k: _RecordingClient(declined, calls)
    )
    failed = provider.get_refund("REF999")
    assert failed.status == "failed"
    assert failed.failure_code == "paytabs_d"

    foreign = dict(pending)
    foreign["tran_ref"] = "TST-OTHER"
    monkeypatch.setattr(
        payments.httpx, "Client", lambda *a, **k: _RecordingClient(foreign, calls)
    )
    with pytest.raises(PaymentProviderError):
        provider.get_refund("REF999")
