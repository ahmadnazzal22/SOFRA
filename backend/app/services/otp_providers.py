"""OTP delivery providers (WhatsApp primary, SMS fallback).

This module is the integration layer for real delivery providers. It is
strictly credential-driven: every provider reads its configuration from
environment variables, is disabled when anything is missing, and never logs
or embeds OTP codes, credentials or phone numbers in messages or log records.

Real providers are NOT called in tests and must never be enabled with real
credentials without an explicit approval. Tests inject a fake transport.

Environment variables (all optional; absence disables the provider):

WhatsApp (Meta Cloud API):
  AUTH_WHATSAPP_ENABLED          "true" to enable
  AUTH_WHATSAPP_API_URL          e.g. https://graph.facebook.com/v21.0
  AUTH_WHATSAPP_ACCESS_TOKEN     Meta access token
  AUTH_WHATSAPP_PHONE_NUMBER_ID  sender phone number id
  AUTH_WHATSAPP_TEMPLATE_NAME    approved authentication template name
  AUTH_WHATSAPP_TEMPLATE_LANGUAGE  template locale (default en_US)

WhatsApp delivery rule: a business may only send free-form text inside the
24-hour customer service window. An OTP sent to a number that has not written
to the business first is *business-initiated* and must use an approved
authentication template; without ``AUTH_WHATSAPP_TEMPLATE_NAME`` the provider
sends plain text, which Meta rejects outside that window. Configure the
template name before enabling WhatsApp in any environment where recipients
are not already in an open conversation.

SMS fallback (one provider, selected by AUTH_SMS_PROVIDER):
  AUTH_SMS_ENABLED               "true" to enable
  AUTH_SMS_PROVIDER              "vendel" or "twilio" (default: twilio)

  Vendel (self-hosted open-source SMS gateway, MIT licensed):
  AUTH_VENDEL_BASE_URL           e.g. https://sms.example.org
  AUTH_VENDEL_API_KEY            integration key (vk_...)
  AUTH_VENDEL_DEVICE_ID          optional fixed gateway device

  Twilio:
  AUTH_SMS_API_URL               optional, defaults to Twilio API
  AUTH_TWILIO_ACCOUNT_SID
  AUTH_TWILIO_AUTH_TOKEN
  AUTH_TWILIO_FROM_NUMBER        e.g. +962XXXXXXXXX

Shared:
  AUTH_OTP_PROVIDER_TIMEOUT_SECONDS  per-attempt timeout (default 5)
  AUTH_OTP_PROVIDER_MAX_ATTEMPTS    transport-error retries + 1 (default 2)

Delivery semantics: a success here means the provider *accepted* the message
(``queued``/``accepted``), never that it reached the handset. Delivery
confirmation needs provider webhooks or status polling, which SOFRA does not
consume yet.

Transport errors and 5xx/timeout answers have an ambiguous delivery outcome:
a provider may have accepted a message before the response was lost. Retries
and WhatsApp-to-SMS fallback therefore improve availability but cannot
guarantee single delivery. The code sent is always the same one, so a
duplicate can only repeat the current OTP, never issue a second code.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlsplit

from app.services.otp import DisabledOtpProvider, OtpDeliveryError

logger = logging.getLogger(__name__)

# A provider response body is only ever inspected for a status/error marker;
# cap it so an unexpected large body cannot exhaust memory.
_MAX_RESPONSE_BYTES = 64 * 1024

# International E.164: "+" then 7-15 digits, no leading zero.
_E164_PATTERN = re.compile(r"^\+[1-9]\d{6,14}$")


@dataclass(frozen=True)
class TransportResponse:
    """Minimal HTTP response: status plus a body/headers used for parsing."""

    status: int
    body: bytes = b""
    headers: Mapping[str, str] = field(default_factory=dict)


Transport = Callable[[str, Mapping[str, str], bytes, float], TransportResponse]
"""Sends one HTTP POST and returns its response.

Raises ``OSError``/``urllib.error.URLError``/``TimeoutError`` on transport
failures (including timeouts). HTTP error responses are returned normally so
the provider can classify them.
"""


def _read_limited(stream: Any) -> bytes:
    try:
        return stream.read(_MAX_RESPONSE_BYTES)
    except (OSError, ValueError, AttributeError):  # pragma: no cover - defensive
        return b""


def _stdlib_post(
    url: str, headers: Mapping[str, str], body: bytes, timeout: float
) -> TransportResponse:
    request = urllib.request.Request(
        url, data=body, headers=dict(headers), method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return TransportResponse(
                status=response.status,
                body=_read_limited(response),
                headers=dict(response.headers),
            )
    except urllib.error.HTTPError as exc:
        return TransportResponse(
            status=exc.code,
            body=_read_limited(exc),
            headers=dict(exc.headers or {}),
        )


# Public alias: the payment provider reuses the same bounded JSON transport.
stdlib_post = _stdlib_post


def _json_object(response: TransportResponse) -> Mapping[str, Any] | None:
    """Parse a JSON object body, or ``None`` when it is absent/unreadable."""
    if not response.body:
        return None
    try:
        payload = json.loads(response.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _require_e164(phone_e164: str) -> str:
    """Reject a malformed destination before any provider is contacted."""
    if not isinstance(phone_e164, str) or not _E164_PATTERN.match(phone_e164):
        # The number is deliberately not echoed: it is user data.
        raise OtpDeliveryError(
            "The destination phone number is not a valid E.164 number."
        )
    return phone_e164


DEFAULT_WHATSAPP_TEMPLATE_LANGUAGE = "en_US"
_TEMPLATE_LANGUAGE_PATTERN = re.compile(r"^[A-Za-z]{2}(?:_[A-Za-z]{2})?$")


class _HttpOtpProvider:
    """Shared behaviour for HTTP-based OTP providers."""

    name = "otp-provider"
    # HTTP statuses that mean "try again later" for this provider. Empty by
    # default: a 4xx is a configuration or payload problem, and retrying it
    # would only delay the SMS fallback.
    _retry_statuses: frozenset[int] = frozenset()

    def __init__(
        self,
        *,
        enabled: bool,
        post_json: Transport | None = None,
        timeout_seconds: float = 5.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self.enabled = enabled
        self._post_json = post_json or _stdlib_post
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_backoff_seconds = retry_backoff_seconds

    def send(self, phone_e164: str, code: str) -> None:
        if not self.enabled:
            raise OtpDeliveryError(f"{self.name} is not configured.")
        destination = _require_e164(phone_e164)
        url, headers, body = self._build_request(destination, code)
        attempts = 0
        while True:
            attempts += 1
            try:
                response = self._post_json(url, headers, body, self._timeout_seconds)
            except (OSError, TimeoutError) as exc:
                # Transport-level failure only (connect/timeout). HTTP error
                # responses arrive as status codes and are classified below.
                if attempts >= self._max_attempts:
                    logger.warning(
                        "%s could not be reached (%s) after %d attempt(s).",
                        self.name,
                        type(exc).__name__,
                        attempts,
                    )
                    raise OtpDeliveryError(
                        f"{self.name} could not be reached."
                    ) from None
                time.sleep(self._retry_backoff_seconds)
                continue
            failure = self._interpret(response)
            if failure is None:
                return
            message, retryable = failure
            if retryable and attempts < self._max_attempts:
                time.sleep(self._retry_backoff_seconds)
                continue
            # Only the provider name, the HTTP status and the attempt count are
            # logged: never the code, the recipient or a credential.
            logger.warning(
                "%s delivery failed (HTTP %s) after %d attempt(s).",
                self.name,
                response.status,
                attempts,
            )
            raise OtpDeliveryError(message)

    def _interpret(self, response: TransportResponse) -> tuple[str, bool] | None:
        """Map a response to ``None`` (accepted) or ``(message, retryable)``."""
        payload = _json_object(response)
        if 200 <= response.status < 300:
            return self._interpret_accepted(response, payload)
        hints: list[str] = []
        for hint in (
            self._describe_status(response.status),
            self._describe_payload_error(payload),
        ):
            if hint and hint not in hints:
                hints.append(hint)
        message = f"{self.name} rejected the delivery (HTTP {response.status})."
        if hints:
            message = f"{message} {' '.join(hints)}"
        return message, response.status in self._retry_statuses

    def _interpret_accepted(
        self,
        response: TransportResponse,
        payload: Mapping[str, Any] | None,
    ) -> tuple[str, bool] | None:
        """Validate an accepted (2xx) response; default trusts the status."""
        return None

    def _describe_status(self, status: int) -> str | None:
        """Static explanation for a rejected status code."""
        return None

    def _describe_payload_error(self, payload: Mapping[str, Any] | None) -> str | None:
        """Static explanation for a provider error marker in the body."""
        return None

    def _build_request(
        self, phone_e164: str, code: str
    ) -> tuple[str, Mapping[str, str], bytes]:
        raise NotImplementedError


class MetaCloudWhatsAppProvider(_HttpOtpProvider):
    """Meta Cloud API WhatsApp provider (primary OTP channel)."""

    name = "whatsapp-provider"
    _STATUS_HINTS = {
        400: "The request payload was rejected as invalid.",
        401: "The Meta access token was rejected.",
        403: "The Meta app is not permitted to send this message.",
        404: "The configured phone number id was not found.",
        429: "The WhatsApp Cloud API rate limit was reached.",
    }

    def __init__(
        self,
        *,
        api_url: str,
        access_token: str,
        phone_number_id: str,
        template_name: str = "",
        template_language: str = DEFAULT_WHATSAPP_TEMPLATE_LANGUAGE,
        post_json: Transport | None = None,
        timeout_seconds: float = 5.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        _validate_https_api_url("api_url", api_url)
        super().__init__(
            enabled=bool(api_url and access_token and phone_number_id),
            post_json=post_json,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            retry_backoff_seconds=retry_backoff_seconds,
        )
        self._api_url = api_url.rstrip("/")
        self._access_token = access_token
        self._phone_number_id = phone_number_id
        self._template_name = _validate_template_name(template_name)
        self._template_language = _validate_template_language(template_language)

    @property
    def using_template(self) -> bool:
        """Whether a configured authentication template drives delivery."""

        return bool(self._template_name)

    def _describe_status(self, status: int) -> str | None:
        return self._STATUS_HINTS.get(status)

    def _build_request(
        self, phone_e164: str, code: str
    ) -> tuple[str, Mapping[str, str], bytes]:
        payload: dict[str, object] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": phone_e164.lstrip("+"),
        }
        if self._template_name:
            # Business-initiated OTP: an approved authentication template with
            # the code as its single body parameter.
            payload["type"] = "template"
            payload["template"] = {
                "name": self._template_name,
                "language": {"code": self._template_language},
                "components": [
                    {
                        "type": "body",
                        "parameters": [{"type": "text", "text": code}],
                    }
                ],
            }
        else:
            # Free-form text is only delivered inside a 24-hour customer
            # service window; outside it Meta rejects the message.
            payload["type"] = "text"
            payload["text"] = {"body": f"Your SOFRA verification code is {code}."}
        return (
            f"{self._api_url}/{self._phone_number_id}/messages",
            {
                "Authorization": f"Bearer {self._access_token}",
                "Content-Type": "application/json",
            },
            json.dumps(payload).encode("utf-8"),
        )


class TwilioSmsProvider(_HttpOtpProvider):
    """Twilio SMS provider (fallback OTP channel).

    ``POST /2010-04-01/Accounts/{sid}/Messages.json`` with HTTP Basic auth and
    a form body answers ``201 Created`` whose ``status`` starts as ``queued``
    or ``accepted``. A ``2xx`` answer is authoritative for acceptance, because
    Twilio has already created the message resource at that point.

    Error codes (Twilio REST dictionary): 20003 credentials, 20005 account
    suspended/closed or out of credit, 21211/21614 invalid destination,
    21408 destination country not enabled, 21606/21612/21704 sender not
    permitted, 21610 recipient opted out, 21617 body too long, 20429 the
    documented rate limit (safe to retry).
    """

    name = "twilio-sms-provider"
    _retry_statuses = frozenset({429, 500, 502, 503, 504})
    _STATUS_HINTS = {
        400: "The request was rejected as invalid.",
        401: "The Twilio credentials were rejected.",
        403: "The Twilio account is not permitted to send this message.",
        404: "The configured Twilio account or resource was not found.",
        429: "The Twilio request rate limit was reached.",
    }
    _ERROR_HINTS = {
        10001: "The Twilio account is not active.",
        20003: "The Twilio credentials were rejected.",
        20005: (
            "The Twilio account is not active; it may be suspended, closed "
            "or out of credit."
        ),
        20429: "The Twilio request rate limit was reached.",
        21211: "The destination number is not valid.",
        21408: "SMS permission for the destination country is not enabled.",
        21606: "The configured sender cannot send SMS from this account.",
        21610: "The recipient has opted out of receiving messages.",
        21612: "The sender and recipient combination is not permitted.",
        21614: "The destination number is not a valid mobile number.",
        21617: "The message body exceeds the maximum length.",
        21704: "No messaging sender is configured for this account.",
    }

    def __init__(
        self,
        *,
        account_sid: str,
        auth_token: str,
        from_number: str,
        api_url: str = "https://api.twilio.com/2010-04-01",
        post_json: Transport | None = None,
        timeout_seconds: float = 5.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        _validate_https_api_url("api_url", api_url)
        super().__init__(
            enabled=bool(account_sid and auth_token and from_number),
            post_json=post_json,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            retry_backoff_seconds=retry_backoff_seconds,
        )
        self._account_sid = account_sid
        self._auth_token = auth_token
        self._from_number = from_number
        self._api_url = api_url.rstrip("/")

    def _describe_status(self, status: int) -> str | None:
        return self._STATUS_HINTS.get(status)

    def _describe_payload_error(self, payload: Mapping[str, Any] | None) -> str | None:
        if payload is None:
            return None
        code = _int_or_none(payload.get("code"))
        if code is None:
            return None
        # The provider's own numeric code is safe; its free-text message is
        # not (it can quote the recipient number), so it is never echoed.
        return self._ERROR_HINTS.get(code) or f"Twilio error code {code}."

    def _interpret_accepted(
        self,
        response: TransportResponse,
        payload: Mapping[str, Any] | None,
    ) -> tuple[str, bool] | None:
        if payload is None:
            # 201 Created is authoritative even if the body is unreadable.
            return None
        status = payload.get("status")
        if isinstance(status, str) and status.strip().lower() in {
            "failed",
            "undelivered",
        }:
            code = _int_or_none(payload.get("error_code"))
            hint = self._ERROR_HINTS.get(code) if code is not None else None
            message = f"{self.name} reported the message as {status.strip().lower()}."
            return (f"{message} {hint}" if hint else message), False
        return None

    def _build_request(
        self, phone_e164: str, code: str
    ) -> tuple[str, Mapping[str, str], bytes]:
        form = urlencode(
            {
                "To": phone_e164,
                "From": self._from_number,
                "Body": f"Your SOFRA verification code is {code}.",
            }
        ).encode("utf-8")
        credentials = base64.b64encode(
            f"{self._account_sid}:{self._auth_token}".encode("utf-8")
        ).decode("ascii")
        return (
            f"{self._api_url}/Accounts/{self._account_sid}/Messages.json",
            {
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            form,
        )


class VendelSmsProvider(_HttpOtpProvider):
    """Vendel SMS provider (self-hosted open-source gateway, MIT licensed).

    Contract: ``POST {base_url}/api/sms/send`` with ``X-API-Key`` and a JSON
    body ``{"recipients": [...], "body": "..."}``, answering ``200`` with
    ``status: accepted``. Documented rejections are 400 (invalid recipient),
    401 (invalid API key), 402 (monthly quota exceeded) and 503 (no gateway
    device available). 429 and 5xx are treated as transient and retried.

    ``accepted`` means the gateway queued the message, not that it reached the
    handset: delivery is confirmed later through the gateway dashboard, its
    status endpoint or HMAC-signed webhooks, which SOFRA does not consume yet.

    A 2xx answer without a recognisable message status is treated as a
    *failure*: SOFRA cannot otherwise claim the message was handed over, and
    reporting a failure is safer than recording an unverified channel.
    """

    name = "vendel-sms-provider"
    _retry_statuses = frozenset({429, 500, 502, 503, 504})
    # Gateway states that mean the message was created successfully.
    _ACCEPTED_STATUSES = frozenset(
        {"accepted", "pending", "assigned", "sending", "sent", "delivered"}
    )
    _STATUS_HINTS = {
        400: "The request was rejected as invalid.",
        401: "The API key was rejected.",
        402: "The monthly message quota is exhausted.",
        403: "The API key is not permitted to send.",
        429: "The gateway rate limit was reached.",
        503: "No gateway device is available.",
    }
    _ERROR_HINTS = {
        "invalid_phone_number": "The recipient number was rejected as invalid.",
        "unauthorized": "The API key was rejected.",
        "quota_exceeded": "The monthly message quota is exhausted.",
        "no_devices": "No gateway device is available.",
    }

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        device_id: str = "",
        post_json: Transport | None = None,
        timeout_seconds: float = 5.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        _validate_https_api_url("base_url", base_url)
        super().__init__(
            enabled=bool(base_url and api_key),
            post_json=post_json,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            retry_backoff_seconds=retry_backoff_seconds,
        )
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._device_id = device_id

    def _describe_status(self, status: int) -> str | None:
        return self._STATUS_HINTS.get(status)

    def _describe_payload_error(self, payload: Mapping[str, Any] | None) -> str | None:
        if payload is None:
            return None
        marker = payload.get("error")
        if not isinstance(marker, str):
            return None
        return self._ERROR_HINTS.get(marker.strip().lower())

    def _interpret_accepted(
        self,
        response: TransportResponse,
        payload: Mapping[str, Any] | None,
    ) -> tuple[str, bool] | None:
        if payload is None:
            return (f"{self.name} returned an unreadable response.", False)
        status = payload.get("status")
        if not isinstance(status, str):
            return (
                f"{self.name} returned a response without a message status.",
                False,
            )
        normalized = status.strip().lower()
        if normalized in self._ACCEPTED_STATUSES:
            return None
        if normalized == "failed":
            return (f"{self.name} reported the message as failed.", False)
        # The raw status string is provider-controlled: do not echo it.
        return (f"{self.name} returned an unrecognised message status.", False)

    def _build_request(
        self, phone_e164: str, code: str
    ) -> tuple[str, Mapping[str, str], bytes]:
        payload: dict[str, object] = {
            "recipients": [phone_e164],
            "body": f"Your SOFRA verification code is {code}.",
        }
        if self._device_id:
            payload["device_id"] = self._device_id
        return (
            f"{self._base_url}/api/sms/send",
            {
                "X-API-Key": self._api_key,
                "Content-Type": "application/json",
            },
            json.dumps(payload).encode("utf-8"),
        )


class ConsoleOtpProvider:
    """DEV ONLY: prints the OTP to the server terminal instead of sending it.

    Allowed only when SOFRA_ENV=development and SOFRA_OTP_CONSOLE=true.
    """

    name = "console-provider"
    enabled = True

    def send(self, phone_e164: str, code: str) -> None:
        masked = phone_e164[:6] + "***" + phone_e164[-2:]
        print(f"[DEV OTP] phone={masked} code={code}", file=sys.stderr, flush=True)


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() == "true"


def _validate_https_api_url(name: str, api_url: str) -> None:
    if not api_url:
        return
    parsed = urlsplit(api_url)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(f"{name} must be an HTTPS URL without user info or query.")




def _validate_template_name(name: str) -> str:
    """Accept only the lowercase snake_case form Meta uses for templates."""

    cleaned = (name or "").strip()
    if not cleaned:
        return ""
    if not re.match(r"^[a-z0-9_]{1,512}$", cleaned):
        raise ValueError(
            "The WhatsApp template name must be lowercase letters, digits or "
            "underscores."
        )
    return cleaned


def _validate_template_language(language: str) -> str:
    """Accept a Meta locale (``en``, ``en_US``, ``ar``)."""

    cleaned = (language or "").strip() or DEFAULT_WHATSAPP_TEMPLATE_LANGUAGE
    if not _TEMPLATE_LANGUAGE_PATTERN.match(cleaned):
        raise ValueError(
            "The WhatsApp template language must look like 'en', 'en_US' or 'ar'."
        )
    return cleaned


def _shared_options() -> dict[str, float | int]:
    def _positive_int(name: str, default: int, maximum: int) -> int:
        raw = os.getenv(name)
        try:
            value = default if raw is None else int(raw)
        except ValueError:
            raise RuntimeError(f"{name} must be an integer.") from None
        if value < 1 or value > maximum:
            raise RuntimeError(f"{name} is outside the supported range.")
        return value

    return {
        "timeout_seconds": _positive_int("AUTH_OTP_PROVIDER_TIMEOUT_SECONDS", 5, 60),
        "max_attempts": _positive_int("AUTH_OTP_PROVIDER_MAX_ATTEMPTS", 2, 5),
    }


DEFAULT_SMS_PROVIDER = "twilio"
_SMS_PROVIDERS = frozenset({"vendel", "twilio"})


def _warn_if_incomplete(provider: _HttpOtpProvider, missing: list[str]) -> None:
    """Name the absent variables (never their values) when a provider is off."""
    if missing and not provider.enabled:
        logger.warning(
            "%s is enabled but not fully configured: %s missing.",
            provider.name,
            ", ".join(missing),
        )


def providers_from_environment() -> tuple[
    MetaCloudWhatsAppProvider | DisabledOtpProvider,
    TwilioSmsProvider | VendelSmsProvider | DisabledOtpProvider,
]:
    """Build the WhatsApp and SMS providers from the environment.

    Missing credentials or disabled flags yield disabled providers, so the
    dispatcher keeps working exactly as before until real credentials are
    approved and configured. A misspelled ``AUTH_SMS_PROVIDER`` is a hard
    configuration error instead of a silently undelivering deployment.
    """
    whatsapp: MetaCloudWhatsAppProvider | DisabledOtpProvider
    sms: TwilioSmsProvider | VendelSmsProvider | DisabledOtpProvider

    if _env_flag("SOFRA_OTP_CONSOLE"):
        if os.getenv("SOFRA_ENV", "").strip().lower() != "development":
            raise RuntimeError(
                "SOFRA_OTP_CONSOLE is allowed only when SOFRA_ENV=development."
            )
        return ConsoleOtpProvider(), DisabledOtpProvider()  # type: ignore[return-value]

    selected = os.getenv("AUTH_SMS_PROVIDER", "").strip().lower()
    if selected and selected not in _SMS_PROVIDERS:
        raise RuntimeError("AUTH_SMS_PROVIDER must be 'vendel' or 'twilio'.")

    options = _shared_options()

    if _env_flag("AUTH_WHATSAPP_ENABLED"):
        whatsapp_url = os.getenv("AUTH_WHATSAPP_API_URL", "")
        access_token = os.getenv("AUTH_WHATSAPP_ACCESS_TOKEN", "")
        phone_number_id = os.getenv("AUTH_WHATSAPP_PHONE_NUMBER_ID", "")
        whatsapp = MetaCloudWhatsAppProvider(
            api_url=whatsapp_url,
            access_token=access_token,
            phone_number_id=phone_number_id,
            template_name=os.getenv("AUTH_WHATSAPP_TEMPLATE_NAME", ""),
            template_language=os.getenv(
                "AUTH_WHATSAPP_TEMPLATE_LANGUAGE",
                DEFAULT_WHATSAPP_TEMPLATE_LANGUAGE,
            ),
            **options,  # type: ignore[arg-type]
        )
        if whatsapp.enabled and not whatsapp.using_template:
            logger.warning(
                "%s is enabled without AUTH_WHATSAPP_TEMPLATE_NAME: plain text "
                "is rejected outside an open 24-hour conversation window.",
                whatsapp.name,
            )
        _warn_if_incomplete(
            whatsapp,
            [
                name
                for name, value in (
                    ("AUTH_WHATSAPP_API_URL", whatsapp_url),
                    ("AUTH_WHATSAPP_ACCESS_TOKEN", access_token),
                    ("AUTH_WHATSAPP_PHONE_NUMBER_ID", phone_number_id),
                )
                if not value
            ],
        )
        if not whatsapp.enabled:
            whatsapp = DisabledOtpProvider()
    else:
        whatsapp = DisabledOtpProvider()

    if _env_flag("AUTH_SMS_ENABLED"):
        sms = _sms_provider_from_environment(selected, options)
    else:
        sms = DisabledOtpProvider()
    return whatsapp, sms


def _sms_provider_from_environment(
    selected: str,
    options: dict[str, float | int],
) -> TwilioSmsProvider | VendelSmsProvider | DisabledOtpProvider:
    """Build the selected SMS fallback provider from the environment."""
    provider: TwilioSmsProvider | VendelSmsProvider
    if (selected or DEFAULT_SMS_PROVIDER) == "vendel":
        base_url = os.getenv("AUTH_VENDEL_BASE_URL", "")
        api_key = os.getenv("AUTH_VENDEL_API_KEY", "")
        provider = VendelSmsProvider(
            base_url=base_url,
            api_key=api_key,
            device_id=os.getenv("AUTH_VENDEL_DEVICE_ID", ""),
            **options,  # type: ignore[arg-type]
        )
        _warn_if_incomplete(
            provider,
            [
                name
                for name, value in (
                    ("AUTH_VENDEL_BASE_URL", base_url),
                    ("AUTH_VENDEL_API_KEY", api_key),
                )
                if not value
            ],
        )
    else:
        account_sid = os.getenv("AUTH_TWILIO_ACCOUNT_SID", "")
        auth_token = os.getenv("AUTH_TWILIO_AUTH_TOKEN", "")
        from_number = os.getenv("AUTH_TWILIO_FROM_NUMBER", "")
        provider = TwilioSmsProvider(
            account_sid=account_sid,
            auth_token=auth_token,
            from_number=from_number,
            api_url=os.getenv("AUTH_SMS_API_URL", "https://api.twilio.com/2010-04-01"),
            **options,  # type: ignore[arg-type]
        )
        _warn_if_incomplete(
            provider,
            [
                name
                for name, value in (
                    ("AUTH_TWILIO_ACCOUNT_SID", account_sid),
                    ("AUTH_TWILIO_AUTH_TOKEN", auth_token),
                    ("AUTH_TWILIO_FROM_NUMBER", from_number),
                )
                if not value
            ],
        )
    return provider if provider.enabled else DisabledOtpProvider()
