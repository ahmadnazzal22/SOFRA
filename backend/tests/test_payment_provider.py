import pytest

from app.services.payments import (
    PaymentProviderNotConfigured,
    get_payment_provider,
)


def test_payment_provider_fails_closed_until_one_is_approved() -> None:
    with pytest.raises(
        PaymentProviderNotConfigured,
        match="No payment provider has been approved or configured",
    ):
        get_payment_provider()
