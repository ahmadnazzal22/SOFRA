from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit
from decimal import Decimal
from typing import Protocol

import httpx

from app.services.money import DEFAULT_CURRENCY, quantize_money


@dataclass(frozen=True)
class PaymentIntentRequest:
    order_id: uuid.UUID
    intent_id: uuid.UUID
    amount: Decimal
    currency: str
    idempotency_key: str
    customer_name: str = ""
    customer_email: str = ""
    customer_phone: str = ""
    callback_url: str = ""
    return_url: str = ""


@dataclass(frozen=True)
class PaymentIntent:
    """Provider's view of one payment, sufficient for server-side verification.

    ``cart_id`` is the SOFRA ``FinancePaymentIntent.id`` used as the provider
    cart reference. ``order_reference`` is populated when the provider echoes a
    merchant order reference. Defaults keep older callers source-compatible.
    """

    provider_reference: str
    status: str
    checkout_url: str | None = None
    amount: Decimal | None = None
    currency: str = ""
    cart_id: str = ""
    order_reference: str = ""
    # PayTabs echoes this custom field back in callbacks/queries. It lets us
    # prove the provider is handling the same SOFRA idempotency key, but is not
    # a substitute for the database uniqueness guard.
    idempotency_key: str = ""


class PaymentProvider(Protocol):
    def create_intent(self, request: PaymentIntentRequest) -> PaymentIntent: ...

    def get_intent(self, provider_reference: str) -> PaymentIntent: ...

    def refund_intent(
        self,
        *,
        provider_reference: str,
        amount: Decimal,
        currency: str,
        reason: str = "",
        cart_id: str = "",
    ) -> "ProviderRefund": ...

    def get_refund(self, provider_reference: str) -> "ProviderRefund": ...


@dataclass(frozen=True)
class ProviderRefund:
    """The provider's answer for one refund transaction.

    ``provider_reference`` is the refund transaction reference (a *new*
    reference at PayTabs, not the original sale's). ``status`` is already
    normalised: ``succeeded`` means the provider reports the refund settled;
    ``pending`` means submitted but not final; ``failed`` is terminal.
    """

    provider_reference: str
    status: str
    amount: Decimal | None = None
    currency: str = ""
    original_reference: str = ""
    failure_code: str = ""
    # The merchant cart id echoed by the provider. SOFRA sends the refund id so
    # a queried refund can be bound to exactly one local refund row.
    cart_id: str = ""


class PaymentProviderNotConfigured(RuntimeError):
    pass


class PaymentProviderError(RuntimeError):
    """The provider rejected the request or returned an unusable response."""


def _paytabs_configured() -> bool:
    return bool(
        os.getenv("PAYTABS_ENABLED", "").lower() in {"1", "true", "yes"}
        and os.getenv("PAYTABS_PROFILE_ID")
        and os.getenv("PAYTABS_SERVER_KEY")
    )


# One explicit host per supported PayTabs region. There is deliberately no
# default: a typo or an unset region must fail closed instead of silently
# sending money to the Jordan gateway under an unrelated profile.
PAYTABS_REGION_HOSTS = {
    "jordan": "https://secure-jordan.paytabs.com",
    "sa": "https://secure.paytabs.sa",
    "uae": "https://secure.paytabs.com",
    "egypt": "https://secure-egypt.paytabs.com",
    "global": "https://secure-global.paytabs.com",
}


def _paytabs_host() -> str:
    """Resolve the PayTabs host, refusing to guess an unknown region.

    An empty or unrecognised ``PAYTABS_REGION`` raises
    :class:`PaymentProviderNotConfigured` so no payment or refund can be sent to
    the wrong regional gateway. The message lists the supported values and never
    echoes configuration beyond the region name.
    """
    region = (os.getenv("PAYTABS_REGION") or "").strip().lower()
    supported = ", ".join(sorted(PAYTABS_REGION_HOSTS))
    if not region:
        raise PaymentProviderNotConfigured(
            f"PAYTABS_REGION is not set; expected one of: {supported}."
        )
    host = PAYTABS_REGION_HOSTS.get(region)
    if host is None:
        raise PaymentProviderNotConfigured(
            f"Unsupported PAYTABS_REGION; expected one of: {supported}."
        )
    return _loopback_override() or host


def _loopback_override() -> str:
    """Test-only endpoint override used to run the full cycle locally.

    A payment cycle can only be proven end to end against a provider endpoint.
    Merchant sandbox credentials are external, so the suite points the adapter at
    a loopback stand-in. The override is honoured **only** when
    ``SOFRA_ENVIRONMENT=test`` and **only** for plain-HTTP loopback, so no
    deployment can be redirected away from the pinned PayTabs host.
    """
    raw = (os.getenv("PAYTABS_API_URL") or "").strip()
    if not raw:
        return ""
    parsed = urlsplit(raw)
    if (
        (os.getenv("SOFRA_ENVIRONMENT") or "").strip().lower() != "test"
        or parsed.scheme != "http"
        or (parsed.hostname or "") not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username
        or parsed.password
        or parsed.fragment
    ):
        raise PaymentProviderNotConfigured(
            "PAYTABS_API_URL is only accepted as a loopback HTTP URL in the "
            "test environment."
        )
    return raw.rstrip("/")


_PAYTABS_STATUS = {
    "A": "captured",
    "P": "pending",
    "D": "failed",
    "E": "failed",
    "V": "cancelled",
    "X": "expired",
}

# Refund transactions use the same response codes but a different vocabulary:
# there is no "captured" refund, and a declined refund is never retried by us.
_PAYTABS_REFUND_STATUS = {
    "A": "succeeded",
    "P": "pending",
    "D": "failed",
    "E": "failed",
    "V": "failed",
    "X": "failed",
}


def _paytabs_profile_id(raw: str) -> int | str:
    return int(raw) if raw.isdigit() else raw


def _paytabs_intent(
    data: dict,
    *,
    provider_reference: str | None = None,
    fallback_amount: Decimal | None = None,
    fallback_currency: str = "",
    fallback_cart_id: str = "",
) -> PaymentIntent:
    """Normalise a PayTabs request/query response without trusting the client."""
    result = data.get("payment_result") or {}
    status_code = str(result.get("response_status", data.get("status", ""))).upper()
    status = _PAYTABS_STATUS.get(status_code, "pending")
    tran_ref = data.get("tran_ref") or data.get("transaction_id") or provider_reference
    if not tran_ref:
        raise PaymentProviderError(
            "PayTabs response did not include a transaction reference."
        )
    raw_amount = data.get("cart_amount")
    currency = data.get("cart_currency") or fallback_currency
    try:
        amount = (
            quantize_money(
                raw_amount,
                str(currency or DEFAULT_CURRENCY),
                label="cart_amount",
            )
            if raw_amount is not None
            else fallback_amount
        )
    except (TypeError, ValueError):
        amount = fallback_amount
    cart_id = data.get("cart_id") or data.get("cartId") or fallback_cart_id
    order_reference = (
        data.get("order_id")
        or data.get("merchant_reference")
        or data.get("cart_description")
        or ""
    )
    user_defined = data.get("user_defined") or {}
    echoed_key = user_defined.get("udf1") if isinstance(user_defined, dict) else None
    return PaymentIntent(
        provider_reference=str(tran_ref),
        status=status,
        amount=amount,
        currency=str(currency or ""),
        cart_id=str(cart_id or ""),
        order_reference=str(order_reference or ""),
        idempotency_key=str(echoed_key or ""),
    )


class PayTabsPaymentProvider:
    """Hosted-checkout adapter for PayTabs (Jordan and other supported regions).

    PayTabs is selected because it is one of the few gateways that contract
    merchants registered in Jordan, supports JOD settlement, Visa/Mastercard,
    3-D Secure 2.0 and a hosted payment page (PCI SAQ A). No card data ever
    reaches SOFRA; only the hosted ``redirect_url`` is returned to the client.

    Required environment variables (never committed):
      PAYTABS_ENABLED=true
      PAYTABS_PROFILE_ID=<merchant profile id>
      PAYTABS_SERVER_KEY=<server key, sent as the Authorization header value>
      PAYTABS_REGION=<one of the supported regions, e.g. jordan>

    ``PAYTABS_REGION`` is required and must be a supported value: an unknown or
    missing region fails closed rather than falling back to another gateway.
    """

    provider_code = "paytabs"

    def __init__(self) -> None:
        if not _paytabs_configured():
            raise PaymentProviderNotConfigured(
                "No payment provider has been approved or configured."
            )
        self.profile_id = os.environ["PAYTABS_PROFILE_ID"]
        self.server_key = os.environ["PAYTABS_SERVER_KEY"]
        self.host = _paytabs_host()

    def _headers(self) -> dict[str, str]:
        # PayTabs expects the server key as the raw Authorization header value.
        return {
            "Authorization": self.server_key,
            "Content-Type": "application/json",
        }

    def create_intent(self, request: PaymentIntentRequest) -> PaymentIntent:
        amount = quantize_money(
            request.amount,
            request.currency or DEFAULT_CURRENCY,
            label="amount",
        )
        payload = {
            "profile_id": _paytabs_profile_id(self.profile_id),
            "tran_type": "sale",
            "tran_class": "ecom",
            # The stored intent id is the only stable cart reference: callbacks
            # and provider queries must map back to exactly one stored intent.
            "cart_id": str(request.intent_id),
            "cart_currency": request.currency or "JOD",
            "cart_amount": f"{amount:.3f}",
            "cart_description": (
                f"SOFRA order {request.order_id} intent {request.intent_id}"
            ),
            "paypage_lang": "ar",
            # PayTabs returns user_defined fields in callbacks and queries. The
            # caller's idempotency key travels with the transaction instead of
            # overloading cart_id/cart_description, which carry intent binding.
            "user_defined": {"udf1": request.idempotency_key},
            "customer_details": {
                "name": request.customer_name or "SOFRA customer",
                "email": request.customer_email or "customer@sofra.local",
                "phone": request.customer_phone or "0000000000",
                "street1": "n/a",
                "city": "Amman",
                "state": "Amman",
                "country": "JO",
                "zip": "11118",
            },
        }
        if request.callback_url:
            payload["callback"] = request.callback_url
        if request.return_url:
            payload["return"] = request.return_url
        with httpx.Client(timeout=15.0) as client:
            response = client.post(
                f"{self.host}/payment/request", json=payload, headers=self._headers()
            )
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"PayTabs request failed: {exc}") from exc
        data = response.json()
        result = data.get("payment_result") or {}
        if str(result.get("response_status", "")).upper() not in {"", "P", "A"}:
            raise PaymentProviderError(
                f"PayTabs rejected the payment request: "
                f"{result.get('response_message')}"
            )
        intent = _paytabs_intent(
            data,
            fallback_amount=amount,
            fallback_currency=request.currency or "JOD",
            fallback_cart_id=str(request.intent_id),
        )
        return PaymentIntent(
            provider_reference=intent.provider_reference,
            status=intent.status,
            checkout_url=data.get("redirect_url") or data.get("paypage_url"),
            amount=intent.amount,
            currency=intent.currency,
            cart_id=intent.cart_id,
            order_reference=intent.order_reference,
            idempotency_key=intent.idempotency_key,
        )

    def refund_intent(
        self,
        *,
        provider_reference: str,
        amount: Decimal,
        currency: str,
        reason: str = "",
        cart_id: str = "",
    ) -> ProviderRefund:
        """Create a full or partial refund against a settled PayTabs sale.

        PayTabs models a refund as a *new* transaction: ``tran_type=refund``
        plus the original ``tran_ref``. The response carries the refund's own
        ``tran_ref``; the original reference is kept in ``original_reference``
        so callers can bind the two. A ``pending`` refund is not success.
        """
        value = quantize_money(amount, currency or DEFAULT_CURRENCY, label="amount")
        payload = {
            "profile_id": _paytabs_profile_id(self.profile_id),
            "tran_type": "refund",
            "tran_class": "ecom",
            "tran_ref": provider_reference,
            "cart_currency": currency or DEFAULT_CURRENCY,
            "cart_amount": f"{value:.3f}",
            "cart_description": reason or f"SOFRA refund of {provider_reference}",
        }
        if cart_id:
            payload["cart_id"] = cart_id
        with httpx.Client(timeout=15.0) as client:
            response = client.post(
                f"{self.host}/payment/request", json=payload, headers=self._headers()
            )
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"PayTabs refund failed: {exc}") from exc
        data = response.json()
        result = data.get("payment_result") or {}
        code = str(result.get("response_status", data.get("status", ""))).upper()
        refund_reference = data.get("tran_ref") or data.get("transaction_id")
        if not refund_reference:
            raise PaymentProviderError(
                "PayTabs refund response did not include a transaction reference."
            )
        if refund_reference == provider_reference:
            raise PaymentProviderError(
                "PayTabs refund returned the original transaction reference."
            )
        raw_amount = data.get("cart_amount")
        resolved_amount = value
        if raw_amount is not None:
            try:
                resolved_amount = quantize_money(
                    raw_amount, str(data.get("cart_currency") or currency),
                    label="cart_amount",
                )
            except (TypeError, ValueError):
                resolved_amount = value
        return ProviderRefund(
            provider_reference=str(refund_reference),
            status=_PAYTABS_REFUND_STATUS.get(code, "pending"),
            amount=resolved_amount,
            currency=str(data.get("cart_currency") or currency),
            original_reference=provider_reference,
            failure_code=""
            if code in {"A", "P", ""}
            else f"paytabs_{code.lower()}",
            cart_id=str(data.get("cart_id") or data.get("cartId") or cart_id or ""),
        )

    def get_refund(self, provider_reference: str) -> ProviderRefund:
        """Query one refund transaction by its own reference."""
        payload = {
            "profile_id": _paytabs_profile_id(self.profile_id),
            "tran_ref": provider_reference,
        }
        with httpx.Client(timeout=15.0) as client:
            response = client.post(
                f"{self.host}/payment/query", json=payload, headers=self._headers()
            )
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"PayTabs refund query failed: {exc}") from exc
        data = response.json()
        result = data.get("payment_result") or {}
        code = str(result.get("response_status", data.get("status", ""))).upper()
        returned = data.get("tran_ref") or data.get("transaction_id")
        if not returned or str(returned) != provider_reference:
            raise PaymentProviderError(
                "PayTabs refund query returned a different transaction."
            )
        raw_amount = data.get("cart_amount")
        amount = None
        if raw_amount is not None:
            try:
                amount = quantize_money(
                    raw_amount,
                    str(data.get("cart_currency") or DEFAULT_CURRENCY),
                    label="cart_amount",
                )
            except (TypeError, ValueError):
                amount = None
        return ProviderRefund(
            provider_reference=str(returned),
            status=_PAYTABS_REFUND_STATUS.get(code, "pending"),
            amount=amount,
            currency=str(data.get("cart_currency") or ""),
            failure_code=""
            if code in {"A", "P", ""}
            else f"paytabs_{code.lower()}",
            cart_id=str(data.get("cart_id") or data.get("cartId") or ""),
        )

    def get_intent(self, provider_reference: str) -> PaymentIntent:
        payload = {
            "profile_id": _paytabs_profile_id(self.profile_id),
            "tran_ref": provider_reference,
        }
        with httpx.Client(timeout=15.0) as client:
            response = client.post(
                f"{self.host}/payment/query", json=payload, headers=self._headers()
            )
        try:
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"PayTabs query failed: {exc}") from exc
        data = response.json()
        intent = _paytabs_intent(
            data,
            provider_reference=provider_reference,
            fallback_cart_id="",
        )
        if intent.provider_reference != provider_reference:
            raise RuntimeError("PayTabs query returned a different transaction.")
        return PaymentIntent(
            provider_reference=intent.provider_reference,
            status=intent.status,
            checkout_url=None,
            amount=intent.amount,
            currency=intent.currency,
            cart_id=intent.cart_id,
            order_reference=intent.order_reference,
            idempotency_key=intent.idempotency_key,
        )


def get_payment_provider() -> PaymentProvider:
    if not _paytabs_configured():
        raise PaymentProviderNotConfigured(
            "No payment provider has been approved or configured."
        )
    return PayTabsPaymentProvider()