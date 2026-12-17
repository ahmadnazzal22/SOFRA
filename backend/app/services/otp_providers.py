"""OTP delivery providers (WAHA WhatsApp primary, SMS fallback).

This module is strictly credential-driven: every provider reads its
configuration from environment variables, is disabled when anything is missing,
and never logs or embeds OTP codes or credentials in error messages.

WAHA is the only WhatsApp provider. Meta Cloud API is intentionally not used.
Real providers are NOT called in tests and must never be enabled with real
credentials without explicit approval.

Environment variables (all optional; absence disables the provider):

WhatsApp (WAHA - local/self-hosted WAHA session):
  AUTH_WAHA_ENABLED              "true" to enable
  AUTH_WAHA_BASE_URL             e.g. http://127.0.0.1:3100
  AUTH_WAHA_API_KEY              WAHA API key
  AUTH_WAHA_SESSION              WAHA session name (default: sofra-test)

SMS (Twilio) fallback:
  AUTH_SMS_ENABLED               "true" to enable
  AUTH_SMS_API_URL               optional, defaults to Twilio API
  AUTH_TWILIO_ACCOUNT_SID
  AUTH_TWILIO_AUTH_TOKEN
  AUTH_TWILIO_FROM_NUMBER        e.g. +962XXXXXXX

Shared:
  AUTH_OTP_PROVIDER_TIMEOUT_SECONDS  per-attempt timeout (default 5)
  AUTH_OTP_PROVIDER_MAX_ATTEMPTS    transport-error retries + 1 (default 2)

Delivery semantics
------------------
A successful ``sendText`` response only proves WAHA accepted the message, not
that the recipient device received or read it. The provider therefore returns a
message id and ack so the caller can persist a receipt and reconcile the ack by
id later.

A transport failure or 5xx on the send request has an *ambiguous* outcome: the
message may have been accepted before the response was lost. WAHA can be asked
for the message by id, which turns that ambiguity into a definite answer. If
the message cannot be found the send raises an ``ambiguous`` delivery error and
must not be retried automatically: retrying is what produces duplicate
messages. SMS fallback is also suppressed for an ambiguous WhatsApp outcome.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from app.services.otp import (
    DeliveryResult,
    DisabledOtpProvider,
    OtpDeliveryError,
    TestOtpProvider,
)


@dataclass(frozen=True)
class HttpResult:
    """The status code and raw body of a single HTTP attempt."""

    status: int
    body: bytes = b""


@dataclass(frozen=True)
class ProviderStatus:
    """The delivery state of one provider message, as reported by the provider."""

    message_id: str | None
    ack: int | None = None
    ack_name: str | None = None


Transport = Callable[[str, Mapping[str, str], bytes, float], HttpResult]
"""Sends one HTTP POST. Returns the HTTP status code and response body.

Raises ``OSError``/``urllib.error.URLError``/``TimeoutError`` on transport
failures (including timeouts). HTTP error responses are returned as results.
"""

GetTransport = Callable[[str, Mapping[str, str], float], HttpResult]
"""Sends one HTTP GET. Same error contract as ``Transport``."""


def _stdlib_post(
    url: str, headers: Mapping[str, str], body: bytes, timeout: float
) -> HttpResult:
    request = urllib.request.Request(
        url, data=body, headers=dict(headers), method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return HttpResult(response.status, response.read())
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read()
        except Exception:  # pragma: no cover - defensive, body already gone
            payload = b""
        return HttpResult(exc.code, payload)


def _stdlib_get(url: str, headers: Mapping[str, str], timeout: float) -> HttpResult:
    request = urllib.request.Request(url, headers=dict(headers), method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return HttpResult(response.status, response.read())
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read()
        except Exception:  # pragma: no cover - defensive, body already gone
            payload = b""
        return HttpResult(exc.code, payload)


def generate_message_id() -> str:
    """Return a WhatsApp-shaped message id the provider is asked to reuse.

    WAHA's ``sendText`` accepts a caller-supplied ``id`` and forwards it to the
    engine as the message id. Supplying it up front is what makes a lost
    response reconcilable: the same id can be looked up instead of blindly
    re-sending.
    """

    return "3EB0" + uuid.uuid4().hex[:18].upper()


class _HttpOtpProvider:
    """Shared behaviour for HTTP-based OTP providers."""

    name = "otp-provider"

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

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> DeliveryResult:
        if not self.enabled:
            raise OtpDeliveryError(f"{self.name} is not configured.")
        url, headers, body = self._build_request(phone_e164, code, message_id)
        attempts = 0
        while True:
            attempts += 1
            try:
                result = self._post_json(url, headers, body, self._timeout_seconds)
            except (OSError, TimeoutError):
                # Transport-level failure only (connect/timeout). HTTP error
                # responses are returned as results and never retried here: a
                # 4xx is a configuration problem, not transience.
                if attempts >= self._max_attempts:
                    raise OtpDeliveryError(
                        f"{self.name} could not be reached."
                    ) from None
                time.sleep(self._retry_backoff_seconds)
                continue
            if not 200 <= result.status < 300:
                raise OtpDeliveryError(
                    f"{self.name} rejected the delivery (HTTP {result.status})."
                )
            # A 2xx from some providers only means "request accepted"; the body
            # must still prove a real message was created. A silent failure here
            # is exactly what produces a database OTP with no WhatsApp message.
            self._validate_response(result)
            return DeliveryResult(channel=self.name)

    def _validate_response(self, result: HttpResult) -> None:
        """Hook for providers whose 2xx response can still be a failure."""

    def _build_request(
        self,
        phone_e164: str,
        code: str,
        message_id: str | None,
    ) -> tuple[str, Mapping[str, str], bytes]:
        raise NotImplementedError


def _ack_is_error(ack: object, ack_name: object, payload: Mapping[str, object]) -> bool:
    if isinstance(ack, int) and ack < 0:
        return True
    if str(ack_name or "").strip().upper() == "ERROR":
        return True
    data = payload.get("_data")
    data = data if isinstance(data, Mapping) else {}
    return (
        payload.get("isSendFailure") is True
        or data.get("isSendFailure") is True
    )


def _reachout_timelock_active(value: object) -> bool:
    if value is None or value is False:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, Mapping):
        # WAHA normalises the engine payload to {enforcementType, isActive, ...}.
        return value.get("isActive") is True
    if isinstance(value, str):
        return value.strip().lower() not in {"", "none", "null", "false", "0"}
    return bool(value)


class WahaOtpProvider(_HttpOtpProvider):
    """WAHA WhatsApp provider (primary OTP channel).

    Uses WAHA ``POST /api/sendText``. A 2xx response means WAHA accepted the
    send request (server-side acceptance), not proof of device delivery/read.
    """

    name = "waha-whatsapp-provider"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        session_name: str,
        post_json: Transport | None = None,
        get_json: GetTransport | None = None,
        timeout_seconds: float = 5.0,
        max_attempts: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        _validate_http_api_url("base_url", base_url)
        super().__init__(
            enabled=bool(base_url and api_key and session_name),
            post_json=post_json,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            retry_backoff_seconds=retry_backoff_seconds,
        )
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._session_name = session_name
        self._get_json = get_json or _stdlib_get

    def _headers(self) -> dict[str, str]:
        return {
            "X-Api-Key": self._api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _session_url(self) -> str:
        session = urllib.parse.quote(self._session_name, safe="")
        return f"{self._base_url}/api/sessions/{session}"

    def _chat_id(self, phone_e164: str) -> str:
        # WAHA expects chatId like <digits>@c.us; number is already E.164 (+...).
        return f"{phone_e164.lstrip('+')}@c.us"

    def _build_request(
        self,
        phone_e164: str,
        code: str,
        message_id: str | None,
    ) -> tuple[str, Mapping[str, str], bytes]:
        payload: dict[str, object] = {
            "session": self._session_name,
            "chatId": self._chat_id(phone_e164),
            "text": (
                f"SOFRA verification code: {code}\n"
                "Expires in 2 minutes.\n"
                "Do not share this code with anyone."
            ),
        }
        if message_id:
            # Caller-supplied id: WAHA forwards it to the engine, allowing the
            # message to be found again if this response is lost.
            payload["id"] = message_id
        return (
            f"{self._base_url}/api/sendText",
            self._headers(),
            json.dumps(payload).encode("utf-8"),
        )

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> DeliveryResult:
        if not self.enabled:
            raise OtpDeliveryError(f"{self.name} is not configured.")
        chat_id = self._chat_id(phone_e164)
        message_id = message_id or generate_message_id()
        self._check_session_ready()
        url, headers, body = self._build_request(phone_e164, code, message_id)
        try:
            result = self._post_json(url, headers, body, self._timeout_seconds)
        except (OSError, TimeoutError):
            return self._reconcile(chat_id, message_id)
        if result.status == 408 or result.status >= 500:
            # The request may have been accepted before the response was lost.
            # Reconcile by id instead of re-sending blindly.
            return self._reconcile(chat_id, message_id)
        if not 200 <= result.status < 300:
            raise OtpDeliveryError(
                f"{self.name} rejected the delivery (HTTP {result.status})."
            )
        status = self._parse_message(result.body)
        if status is None or not status.message_id:
            # A 2xx without a usable id may still have produced a message;
            # without an id it cannot be reconciled, so treat it as uncertain.
            raise OtpDeliveryError(
                f"{self.name} returned an unreadable send result.",
                ambiguous=True,
            )
        if _ack_is_error(status.ack, status.ack_name, _raw_payload(result.body)):
            raise OtpDeliveryError(f"{self.name} reported the message as failed.")
        return DeliveryResult(
            channel=self.name,
            message_id=status.message_id or message_id,
            ack=status.ack,
            ack_name=status.ack_name,
            chat_id=chat_id,
            reconcilable=True,
        )

    def _check_session_ready(self) -> None:
        """Fail before sending when WAHA is provably unable to deliver.

        A transport error here is deliberately tolerated: the send itself is
        the authoritative check and a flaky status endpoint must not take OTP
        delivery down. A *definite* answer (non-working session, active
        reach-out timelock, missing/unauthorised session) fails closed.
        """
        try:
            result = self._get_json(
                self._session_url(), self._headers(), self._timeout_seconds
            )
        except (OSError, TimeoutError):
            return
        if result.status in {401, 403, 404}:
            raise OtpDeliveryError(
                f"{self.name} session is not available (HTTP {result.status})."
            )
        if not 200 <= result.status < 300:
            return
        try:
            payload = json.loads(result.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        session_status = str(payload.get("status") or "").strip().upper()
        if session_status and session_status != "WORKING":
            raise OtpDeliveryError(
                f"{self.name} session is not working."
            )
        me = payload.get("me")
        me = me if isinstance(me, dict) else {}
        if _reachout_timelock_active(me.get("reachoutTimelock")):
            raise OtpDeliveryError(
                f"{self.name} cannot start new chats right now."
            )

    def _reconcile(self, chat_id: str, message_id: str) -> DeliveryResult:
        status = self.fetch_status(chat_id, message_id)
        if status is not None:
            return DeliveryResult(
                channel=self.name,
                message_id=status.message_id or message_id,
                ack=status.ack,
                ack_name=status.ack_name,
                chat_id=chat_id,
                reconcilable=True,
            )
        raise OtpDeliveryError(
            f"{self.name} did not confirm the delivery.",
            ambiguous=True,
        )

    def fetch_status(
        self, chat_id: str, message_id: str
    ) -> ProviderStatus | None:
        """Look up one message by id. ``None`` means "not found or unknown"."""
        chat = urllib.parse.quote(chat_id, safe="")
        message = urllib.parse.quote(message_id, safe="")
        session = urllib.parse.quote(self._session_name, safe="")
        url = f"{self._base_url}/api/{session}/chats/{chat}/messages/{message}"
        try:
            result = self._get_json(url, self._headers(), self._timeout_seconds)
        except (OSError, TimeoutError):
            return None
        if result.status != 200:
            return None
        return self._parse_message(result.body)

    def _parse_message(self, body: bytes) -> ProviderStatus | None:
        if not body:
            return None
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        message_id = payload.get("id")
        if not isinstance(message_id, str) or not message_id.strip():
            message_id = None
        ack = payload.get("ack")
        ack = ack if isinstance(ack, int) else None
        ack_name = payload.get("ackName")
        ack_name = str(ack_name).strip().upper() or None if ack_name else None
        return ProviderStatus(message_id=message_id, ack=ack, ack_name=ack_name)

    def _validate_response(self, result: HttpResult) -> None:
        """Kept for the shared provider contract; WAHA validates in ``send``."""


def _raw_payload(body: bytes) -> Mapping[str, object]:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


class TwilioSmsProvider(_HttpOtpProvider):
    """Twilio SMS provider (fallback OTP channel)."""

    name = "sms-provider"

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

    def _build_request(
        self,
        phone_e164: str,
        code: str,
        message_id: str | None,
    ) -> tuple[str, Mapping[str, str], bytes]:
        del message_id
        form = urllib.parse.urlencode(
            {
                "To": phone_e164,
                "From": self._from_number,
                "Body": (
                    f"SOFRA | سفرة: رمز التحقق {code}. "
                    "صالح لدقيقتين. لا تشاركه مع أي شخص."
                ),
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


class ConsoleOtpProvider:
    """DEV ONLY: prints the OTP to the server terminal instead of sending it.

    Allowed only when SOFRA_ENV=development and SOFRA_OTP_CONSOLE=true.
    """

    name = "console-provider"
    enabled = True

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> DeliveryResult:
        del message_id
        masked = phone_e164[:6] + "***" + phone_e164[-2:]
        print(f"[DEV OTP] phone={masked} code={code}", file=sys.stderr, flush=True)
        return DeliveryResult(channel=self.name)


def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() == "true"


def _validate_https_api_url(name: str, api_url: str) -> None:
    if not api_url:
        return
    parsed = urllib.parse.urlsplit(api_url)
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(f"{name} must be an HTTPS URL without user info or query.")


def _validate_http_api_url(name: str, api_url: str) -> None:
    """Allow http/https for WAHA (often local). Still reject userinfo/query."""
    if not api_url:
        return
    parsed = urllib.parse.urlsplit(api_url)
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(f"{name} must be an http(s) URL without user info or query.")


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
        "timeout_seconds": _positive_int("AUTH_OTP_PROVIDER_TIMEOUT_SECONDS", 4, 60),
        "max_attempts": _positive_int("AUTH_OTP_PROVIDER_MAX_ATTEMPTS", 2, 5),
    }


def providers_from_environment() -> tuple[
    WahaOtpProvider | DisabledOtpProvider | TestOtpProvider,
    TwilioSmsProvider | DisabledOtpProvider,
]:
    """Build the WAHA WhatsApp and SMS providers from the environment.

    WAHA is the only WhatsApp provider. Missing credentials or disabled flags
    yield disabled providers so delivery fails closed (no fake success).

    In the isolated test deployment (SOFRA_ENVIRONMENT=test with verified
    Neon project/branch/database), the TestOtpProvider is used as the primary
    channel. It stores OTPs for retrieval via the protected test-only endpoint.
    """
    if _env_flag("SOFRA_OTP_CONSOLE"):
        if os.getenv("SOFRA_ENV", "").strip().lower() != "development":
            raise RuntimeError(
                "SOFRA_OTP_CONSOLE is allowed only when SOFRA_ENV=development."
            )
        return ConsoleOtpProvider(), DisabledOtpProvider()  # type: ignore[return-value]

    # Test deployment: use TestOtpProvider as primary channel.
    if TestOtpProvider._is_test_environment():
        return TestOtpProvider(), DisabledOtpProvider()

    whatsapp: WahaOtpProvider | DisabledOtpProvider
    sms: TwilioSmsProvider | DisabledOtpProvider

    # Explicit WAHA-only WhatsApp path. Meta is intentionally unsupported.
    if _env_flag("AUTH_WAHA_ENABLED"):
        whatsapp = WahaOtpProvider(
            base_url=os.getenv("AUTH_WAHA_BASE_URL", ""),
            api_key=os.getenv("AUTH_WAHA_API_KEY", ""),
            session_name=os.getenv("AUTH_WAHA_SESSION", "sofra-test"),
            **_shared_options(),  # type: ignore[arg-type]
        )
        if not whatsapp.enabled:
            whatsapp = DisabledOtpProvider()
    else:
        whatsapp = DisabledOtpProvider()

    if _env_flag("AUTH_SMS_ENABLED"):
        sms_url = os.getenv("AUTH_SMS_API_URL", "https://api.twilio.com/2010-04-01")
        sms = TwilioSmsProvider(
            account_sid=os.getenv("AUTH_TWILIO_ACCOUNT_SID", ""),
            auth_token=os.getenv("AUTH_TWILIO_AUTH_TOKEN", ""),
            from_number=os.getenv("AUTH_TWILIO_FROM_NUMBER", ""),
            api_url=sms_url,
            **_shared_options(),  # type: ignore[arg-type]
        )
        if not sms.enabled:
            sms = DisabledOtpProvider()
    else:
        sms = DisabledOtpProvider()
    return whatsapp, sms
