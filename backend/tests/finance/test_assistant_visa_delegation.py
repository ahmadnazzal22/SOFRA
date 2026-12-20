"""The assistant Visa tool must use the canonical finance start path."""

from __future__ import annotations

import uuid
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from app.schemas.assistant import StartVisaPaymentToolInput
from app.services import assistant_tools
from app.services.finance.service import FinanceService
from app.services.payments import PaymentIntent


def test_assistant_visa_payment_delegates_to_canonical_service(
    monkeypatch: Any,
) -> None:
    user = SimpleNamespace(id=uuid.uuid4(), global_role=SimpleNamespace(key="customer"))
    order_id = uuid.uuid4()
    order = SimpleNamespace(id=order_id, customer_id=user.id)
    session = SimpleNamespace(
        get=lambda _model, key: order if key == order_id else None
    )
    calls: dict[str, Any] = {}

    def fake_start(self: Any, **kwargs: Any) -> tuple[Any, PaymentIntent]:
        assert self is not None
        calls.update(kwargs)
        intent = SimpleNamespace(
            id=uuid.uuid4(),
            order_id=order_id,
            customer_id=user.id,
            amount=Decimal("10.000"),
            currency="JOD",
            status="pending",
            provider_reference="paytabs-ref",
            metadata_json={
                "checkout_url": "https://paytabs.invalid/checkout",
                "provider_status": "pending",
            },
        )
        result = PaymentIntent(
            provider_reference="paytabs-ref",
            status="pending",
            checkout_url="https://paytabs.invalid/checkout",
        )
        return intent, result

    monkeypatch.setattr(FinanceService, "start_visa_payment", fake_start)
    result = assistant_tools._start_visa_payment(
        session,
        StartVisaPaymentToolInput(order_id=order_id, idempotency_key="assistant-key"),
        user,
    )

    assert calls["order_id"] == order_id
    assert calls["idempotency_key"] == "assistant-key"
    assert calls["customer_id"] == user.id
    assert calls["metadata"] == {"source": "assistant", "method": "visa"}
    assert set(result) == {
        "payment_intent_id",
        "order_id",
        "amount",
        "currency",
        "status",
        "checkout_url",
        "provider_reference",
    }
    assert result["checkout_url"] == "https://paytabs.invalid/checkout"
    assert result["provider_reference"] == "paytabs-ref"
