"""Payment provider integration (PayTabs Jordan sandbox/test mode).

The module is credential-driven and fails closed: until an approved merchant
profile and credentials exist, ``get_payment_provider()`` raises
``PaymentProviderNotConfigured`` exactly as before, so no order can be charged.

PayTabs contract used here (https://support.paytabs.com/en/support/solutions/):

* ``POST {base}/payment/request`` with the merchant ``authorization`` header
  creates a hosted payment page and answers a ``tran_ref`` plus ``redirect_url``.
* ``POST {base}/payment/query`` returns the authoritative status of a
  transaction. Callback/return URLs are *not* trusted for state changes: they
  are user-controlled redirects, so the server always re-queries PayTabs.

Amounts are sent as major units with the currency's real exponent. JOD (and
KWD/OMR/BHD) use three decimals; sending "12.5" for JOD would be charged as
12.500 JOD by some integrations and rejected by others, so the amount is
quantised explicitly and any extra precision is rejected rather than rounded
silently.

Environment variables (absence disables the provider):

  PAYMENTS_PROVIDER          must be "paytabs" to enable this provider
  PAYTABS_PROFILE_ID         merchant profile id
  PAYTABS_SERVER_KEY         server key (never logged)
  PAYTABS_REGION             JOR (default), ARE, SAU, OMN, EGY or GLOBAL
  PAYTABS_API_URL            optional override, https:// only
  PAYMENTS_CALLBACK_URL      https:// callback URL (server-to-server)
  PAYMENTS_RETURN_URL        https:// return URL shown to the customer
  PAYMENTS_TIMEOUT_SECONDS   per-attempt timeout (default 10)
  PAYMENTS_MAX_ATTEMPTS      transport-error retries + 1 (default 2)

Currencies: SOFRA orders are priced in JOD, so the provider only accepts
currencies in ``ALLOWED_CURRENCIES``. Enabling another market requires an
explicit code change plus merchant onboarding, not an environment flag.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Protocol
from urllib.parse import urlsplit

from app.services.otp_providers import Transport, TransportResponse, stdlib_post

logger = logging.getLogger(__name__)

_MAX_RESPONSE_BYTES = 64 * 1024

# ISO 4217 exponents that differ from the usual two decimals.
_CURRENCY_EXPONENTS = {
    "BHD": 3,
    "IQD": 3,
    "JOD": 3,
    "KWD": 3,
    "LYD": 3,
    "OMR": 3,
    "TND": 3,
}
_DEFAULT_EXPONENT = 2

# SOFRA prices orders in JOD; other currencies are a product decision, not a
# deployment setting.
ALLOWED_CURRENCIES = frozenset({"JOD"})

# PayTabs regions and their API hosts.
_REGION_HOSTS = {
    "ARE": "https://secure.paytabs.com",
    "SAU": "https://secure.paytabs.sa",
    "OMN": "https://secure-oman.paytabs.com",
    "JOR": "https://secure-jordan.paytabs.com",
    "EGY": "https://secure-egypt.paytabs.com",
    "GLOBAL": "https://secure-global.paytabs.com",
}

# PayTabs payment_result.response_status values
# (https://support.paytabs.com/en/support/solutions/articles/60000711358).
_RESPONSE_STATUS_MAP = {
    "A": "authorised",
    "H": "pending",  # authorised but held for anti-fraud review: not settled
    "P": "pending",
    "V": "cancelled",
    "E": "failed",
    "D": "declined",
    "X": "expired",
}


@dataclass(frozen=True)
class PaymentIntentRequest:
    order_id: uuid.UUID
    amount: Decimal
    currency: str
    idempotency_key: str


@dataclass(frozen=True)
class PaymentIntent:
    provider_reference: str
    status: str
    checkout_url: str | None = None
    # Present on query results. Callers must compare these with the order they
    # are reconciling; a status alone never proves the amount that was paid.
    amount: Decimal | None = None
    currency: str | None = None
    # PayTabs echoes the merchant cart id, which SOFRA sets to the order id.
    cart_reference: str | None = None


class PaymentProvider(Protocol):
    def create_intent(self, request: PaymentIntentRequest) -> PaymentIntent: ...

    def get_intent(self, provider_reference: str) -> PaymentIntent: ...

    def verify_callback_signature(
        self, raw_body: bytes, signature: str
    ) -> bool: ...


class PaymentProviderNotConfigured(RuntimeError):
    pass


class PaymentProviderError(RuntimeError):
    """A configured provider failed or rejected the request."""


class PaymentConfigurationError(RuntimeError):
    """The provider is selected but its configuration is invalid."""


def _currency_exponent(currency: str) -> int:
    return _CURRENCY_EXPONENTS.get(currency.upper(), _DEFAULT_EXPONENT)


def format_amount(amount: Decimal, currency: str) -> str:
    """Return the major-unit amount string PayTabs expects.

    Extra precision is rejected instead of rounded: silently changing a price
    by a rounding step is not acceptable for money.
    """
    exponent = _currency_exponent(currency)
    try:
        value = Decimal(amount)
    except (InvalidOperation, TypeError):
        raise PaymentProviderError("The payment amount is not a decimal.") from None
    if not value.is_finite():
        raise PaymentProviderError("The payment amount must be a finite number.")
    if value <= 0:
        raise PaymentProviderError("The payment amount must be positive.")
    quantum = Decimal(1).scaleb(-exponent)
    try:
        quantised = value.quantize(quantum, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise PaymentProviderError(
            "The payment amount cannot be represented in this currency."
        ) from None
    if value != quantised:
        raise PaymentProviderError(
            f"{currency} amounts support at most {exponent} decimal places."
        )
    return f"{quantised:.{exponent}f}"


def _https_url(name: str, value: str) -> str:
    if not value:
        return ""
    parsed = urlsplit(value)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise PaymentConfigurationError(f"{name} must be an HTTPS URL.")
    return value


def _optional_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _optional_currency(value: Any) -> str | None:
    if isinstance(value, str) and len(value.strip()) == 3:
        return value.strip().upper()
    return None


def _positive_int(name: str, default: int, maximum: int) -> int:
    raw = os.getenv(name)
    try:
        value = default if raw is None else int(raw)
    except ValueError:
        raise PaymentConfigurationError(f"{name} must be an integer.") from None
    if value < 1 or value > maximum:
        raise PaymentConfigurationError(f"{name} is outside the supported range.")
    return value


class PayTabsPaymentProvider:
    """PayTabs hosted-payment provider (Jordan / JOD)."""

    name = "paytabs"
    _retry_statuses = frozenset({429, 500, 502, 503, 504})
    _STATUS_HINTS = {
        400: "The transaction request was rejected as invalid.",
        401: "The merchant credentials were rejected.",
        403: "This merchant profile may not create this transaction.",
        404: "The configured endpoint was not found.",
        429: "The PayTabs rate limit was reached.",
    }

    def __init__(
        self,
        *,
        profile_id: str,
        server_key: str,
        region: str = "JOR",
        api_url: str | None = None,
        callback_url: str = "",
        return_url: str = "",
        transport: Transport | None = None,
        timeout_seconds: float = 10.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.5,
    ) -> None:
        if not profile_id or not server_key:
            raise PaymentConfigurationError(
                "PayTabs requires PAYTABS_PROFILE_ID and PAYTABS_SERVER_KEY."
            )
        normalised_region = (region or "JOR").strip().upper()
        if normalised_region not in _REGION_HOSTS:
            raise PaymentConfigurationError(
                "PAYTABS_REGION must be one of "
                + ", ".join(sorted(_REGION_HOSTS))
                + "."
            )
        base = (api_url or _REGION_HOSTS[normalised_region]).rstrip("/")
        parsed = urlsplit(base)
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            raise PaymentConfigurationError("The PayTabs API URL must be HTTPS.")
        self._api_url = base
        self._profile_id = profile_id
        self._server_key = server_key
        self._callback_url = _https_url("PAYMENTS_CALLBACK_URL", callback_url)
        self._return_url = _https_url("PAYMENTS_RETURN_URL", return_url)
        self._transport = transport or stdlib_post
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_backoff_seconds = retry_backoff_seconds

    # -- public API ---------------------------------------------------------

    def create_intent(self, request: PaymentIntentRequest) -> PaymentIntent:
        currency = (request.currency or "").strip().upper()
        if currency not in ALLOWED_CURRENCIES:
            raise PaymentProviderError(
                f"{currency or 'The requested currency'} is not enabled for payments."
            )
        amount = format_amount(request.amount, currency)
        # PayTabs documents no idempotency-key field (only the request fields in
        # its API manual are accepted), so the order id is used as the stable
        # cart id: duplicate creates for the same order remain traceable, and
        # reconciliation is always by `tran_ref`/`cart_id`, never by retried
        # request bodies. `idempotency_key` is kept on the request type for the
        # future payment route that must persist it before calling out.
        payload: dict[str, Any] = {
            "profile_id": self._profile_id,
            "tran_type": "sale",
            "tran_class": "ecom",
            "cart_id": str(request.order_id),
            "cart_description": f"SOFRA order {request.order_id}",
            "cart_currency": currency,
            "cart_amount": amount,
        }
        if self._callback_url:
            payload["callback"] = self._callback_url
        if self._return_url:
            payload["return"] = self._return_url

        response = self._post("/payment/request", payload)
        body = self._require_object(response.body)
        tran_ref = body.get("tran_ref")
        if not isinstance(tran_ref, str) or not tran_ref:
            raise PaymentProviderError(
                "PayTabs accepted the request without a transaction reference."
            )
        redirect = body.get("redirect_url")
        return PaymentIntent(
            provider_reference=tran_ref,
            status="pending",
            checkout_url=redirect if isinstance(redirect, str) and redirect else None,
        )

    def verify_callback_signature(
        self, raw_body: bytes, signature: str
    ) -> bool:
        """Validate PayTabs' HMAC-SHA256 ``Signature`` header.

        Official contract: HMAC-SHA256 of the entire raw request body keyed by
        the profile server key, compared in constant time. The signature is
        checked before the JSON body is parsed or used.
        """
        if not signature:
            return False
        expected = hmac.new(
            self._server_key.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    def callback_signature(self, raw_body: bytes) -> str:
        return hmac.new(
            self._server_key.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()

    def get_intent(self, provider_reference: str) -> PaymentIntent:
        if not provider_reference:
            raise PaymentProviderError("A PayTabs transaction reference is required.")
        response = self._post(
            "/payment/query",
            {"profile_id": self._profile_id, "tran_ref": provider_reference},
        )
        body = self._require_object(response.body)
        tran_ref = body.get("tran_ref")
        if isinstance(tran_ref, str) and tran_ref and tran_ref != provider_reference:
            # A query must never silently adopt another transaction's state.
            raise PaymentProviderError(
                "PayTabs returned a different transaction reference."
            )
        status = self._normalise_status(body)
        cart_id = body.get("cart_id")
        return PaymentIntent(
            provider_reference=provider_reference,
            status=status,
            amount=_optional_decimal(body.get("cart_amount")),
            currency=_optional_currency(body.get("cart_currency")),
            cart_reference=cart_id if isinstance(cart_id, str) else None,
        )

    # -- internals ----------------------------------------------------------

    def _normalise_status(self, body: Mapping[str, Any]) -> str:
        result = body.get("payment_result")
        code = ""
        if isinstance(result, Mapping):
            raw = result.get("response_status")
            if isinstance(raw, str):
                code = raw.strip().upper()
        if code:
            # An unmapped code is never treated as pending (which would invite
            # endless polling) or as success: the caller must surface it.
            return _RESPONSE_STATUS_MAP.get(code, "unknown")
        # No payment_result yet: the hosted page has not been used.
        return "pending"

    def _post(self, path: str, payload: Mapping[str, Any]) -> TransportResponse:
        body = json.dumps(payload).encode("utf-8")
        headers = {
            "authorization": self._server_key,
            "content-type": "application/json",
            "accept": "application/json",
        }
        attempts = 0
        while True:
            attempts += 1
            try:
                response = self._transport(
                    f"{self._api_url}{path}", headers, body, self._timeout_seconds
                )
            except (OSError, TimeoutError) as exc:
                if attempts >= self._max_attempts:
                    logger.warning(
                        "PayTabs %s could not be reached (%s) after %d attempt(s).",
                        path,
                        type(exc).__name__,
                        attempts,
                    )
                    raise PaymentProviderError(
                        "The payment provider could not be reached."
                    ) from None
                time.sleep(self._retry_backoff_seconds)
                continue

            if 200 <= response.status < 300:
                return response

            hint = self._STATUS_HINTS.get(response.status)
            if (
                response.status in self._retry_statuses
                and attempts < self._max_attempts
            ):
                time.sleep(self._retry_backoff_seconds)
                continue
            message = f"PayTabs rejected the request (HTTP {response.status})." + (
                f" {hint}" if hint else ""
            )
            logger.warning(
                "PayTabs %s failed (HTTP %s) after %d attempt(s).",
                path,
                response.status,
                attempts,
            )
            raise PaymentProviderError(message)

    def _require_object(self, body: bytes) -> Mapping[str, Any]:
        if not body:
            raise PaymentProviderError("PayTabs returned an empty response.")
        if len(body) > _MAX_RESPONSE_BYTES:
            raise PaymentProviderError("PayTabs returned an oversized response.")
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise PaymentProviderError(
                "PayTabs returned a response that is not valid JSON."
            ) from None
        if not isinstance(payload, Mapping):
            raise PaymentProviderError("PayTabs returned an unexpected payload.")
        return payload


def provider_from_environment() -> PaymentProvider | None:
    """Build the configured provider, or ``None`` when none is selected.

    A partial configuration is a hard error: silently falling back to "no
    provider" would hide a deployment mistake until checkout.
    """
    selected = os.getenv("PAYMENTS_PROVIDER", "").strip().lower()
    if not selected:
        return None
    if selected != "paytabs":
        raise PaymentConfigurationError(
            "PAYMENTS_PROVIDER must be 'paytabs' (or unset to disable payments)."
        )
    profile_id = os.getenv("PAYTABS_PROFILE_ID", "").strip()
    server_key = os.getenv("PAYTABS_SERVER_KEY", "").strip()
    if not profile_id or not server_key:
        raise PaymentConfigurationError(
            "PAYTABS_PROFILE_ID and PAYTABS_SERVER_KEY are required when "
            "PAYMENTS_PROVIDER=paytabs."
        )
    return PayTabsPaymentProvider(
        profile_id=profile_id,
        server_key=server_key,
        region=os.getenv("PAYTABS_REGION", "JOR"),
        api_url=os.getenv("PAYTABS_API_URL") or None,
        callback_url=os.getenv("PAYMENTS_CALLBACK_URL", ""),
        return_url=os.getenv("PAYMENTS_RETURN_URL", ""),
        timeout_seconds=_positive_int("PAYMENTS_TIMEOUT_SECONDS", 10, 60),
        max_attempts=_positive_int("PAYMENTS_MAX_ATTEMPTS", 2, 5),
    )


def get_payment_provider() -> PaymentProvider:
    provider = provider_from_environment()
    if provider is None:
        raise PaymentProviderNotConfigured(
            "No payment provider has been approved or configured."
        )
    return provider
