from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import PhoneVerificationCode, PhoneVerificationLimit


class OtpError(RuntimeError):
    pass


class OtpRateLimited(OtpError):
    pass


class InvalidOtp(OtpError):
    pass


class OtpDeliveryError(OtpError):
    """The code was not delivered.

    ``ambiguous`` marks an outcome where the provider may have accepted the
    message before the response was lost. Such an outcome must never trigger an
    automatic re-send or an SMS fallback: that is how duplicate messages and
    superseded codes are produced.
    """

    def __init__(self, *args: object, ambiguous: bool = False) -> None:
        super().__init__(*args)
        self.ambiguous = ambiguous


# M8: hard cap on guesses against a single issued code. The time-based
# backoff alone still allows a slow trickle of guesses; once a code has been
# guessed wrong this many times it is consumed (invalidated) so only a freshly
# requested code can be verified.
MAX_FAILED_ATTEMPTS_PER_CODE = 5


@dataclass(frozen=True)
class DeliveryResult:
    """What a provider reported after accepting a message.

    ``reconcilable`` means the message id can be looked up later to update the
    acknowledgement. ``ack`` follows WAHA's map: -1 ERROR, 0 PENDING, 1 SERVER,
    2 DEVICE, 3 READ, 4 PLAYED. A SERVER ack is *not* device delivery.
    """

    channel: str
    message_id: str | None = None
    ack: int | None = None
    ack_name: str | None = None
    chat_id: str | None = None
    reconcilable: bool = False


class OtpProvider(Protocol):
    enabled: bool

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> DeliveryResult: ...


class DisabledOtpProvider:
    enabled = False

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> DeliveryResult:
        raise OtpDeliveryError("OTP provider is not configured.")


class FakeOtpProvider:
    enabled = True

    def __init__(self) -> None:
        if os.getenv("SOFRA_TESTING") != "1":
            raise RuntimeError("Fake OTP providers are available only in tests.")
        self.deliveries: list[tuple[str, str]] = []

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> DeliveryResult:
        self.deliveries.append((phone_e164, code))
        return DeliveryResult(
            channel="fake",
            message_id=message_id or f"fake-{uuid.uuid4().hex}",
            ack=1,
            ack_name="SERVER",
            chat_id=f"{phone_e164.lstrip('+')}@c.us",
            reconcilable=True,
        )


class OtpDispatcher:
    def __init__(self, whatsapp: OtpProvider, sms: OtpProvider) -> None:
        self.whatsapp = whatsapp
        self.sms = sms

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> DeliveryResult:
        whatsapp_error: OtpDeliveryError | None = None
        if self.whatsapp.enabled:
            try:
                result = self.whatsapp.send(
                    phone_e164, code, message_id=message_id
                )
                return replace(result, channel="whatsapp")
            except OtpDeliveryError as exc:
                # An ambiguous WhatsApp outcome may already be on its way to
                # the recipient. Sending an SMS as well would deliver two
                # codes, so fallback is allowed only for definite failures.
                if exc.ambiguous:
                    raise
                whatsapp_error = exc
        if self.sms.enabled:
            result = self.sms.send(phone_e164, code, message_id=message_id)
            return replace(result, channel="sms")
        if whatsapp_error is not None:
            raise whatsapp_error
        raise OtpDeliveryError("No OTP delivery provider is configured.")


def default_otp_dispatcher() -> OtpDispatcher:
    # Real providers are strictly opt-in through environment variables; with
    # no approved credentials configured this still returns two disabled
    # providers, preserving the pre-M4 behaviour exactly.
    from app.services.otp_providers import providers_from_environment

    whatsapp, sms = providers_from_environment()
    return OtpDispatcher(whatsapp, sms)


def _locked_limit(session: Session, phone: str, purpose: str) -> PhoneVerificationLimit:
    session.execute(
        insert(PhoneVerificationLimit)
        .values(phone_e164=phone, purpose=purpose)
        .on_conflict_do_nothing(index_elements=["phone_e164", "purpose"])
    )
    # ``populate_existing`` matters: the limit row may already sit in this
    # session's identity map (an earlier issue/verify in the same request), and
    # a locked re-select would otherwise return that stale copy, hiding
    # concurrent limit updates (e.g. a parallel send setting ``next_send_at``).
    return session.scalar(
        select(PhoneVerificationLimit)
        .where(
            PhoneVerificationLimit.phone_e164 == phone,
            PhoneVerificationLimit.purpose == purpose,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _otp_hmac(phone: str, purpose: str, code: str, secret: bytes) -> str:
    payload = f"{phone}:{purpose}:{code}".encode()
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()


def issue_otp(
    session: Session,
    phone_e164: str,
    purpose: str,
    settings: AuthSettings,
    *,
    user_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> tuple[PhoneVerificationCode, str]:
    if purpose not in {
        "registration",
        "password_reset",
        "phone_change",
        "invitation_acceptance",
    }:
        raise ValueError("Unsupported OTP purpose.")
    instant = now or datetime.now(timezone.utc)
    limit = _locked_limit(session, phone_e164, purpose)
    # M8: send-side protection is exclusively ``next_send_at`` (60s) plus
    # ``sends_in_window`` (3/hour). ``blocked_until`` belongs to the
    # *verification* backoff only — a failed verify must never prevent the
    # user from requesting a fresh code (the old coupling made a handful of
    # wrong codes block sends for up to an hour).
    if (
        limit.window_started_at is None
        or instant - limit.window_started_at >= timedelta(hours=1)
    ):
        limit.window_started_at = instant
        limit.sends_in_window = 0
    if limit.next_send_at and limit.next_send_at > instant:
        raise OtpRateLimited("Please wait before requesting another code.")
    if limit.sends_in_window >= 3:
        raise OtpRateLimited("The hourly OTP send limit has been reached.")

    previous_codes = session.scalars(
        select(PhoneVerificationCode)
        .where(
            PhoneVerificationCode.phone_e164 == phone_e164,
            PhoneVerificationCode.purpose == purpose,
            PhoneVerificationCode.consumed_at.is_(None),
        )
        .with_for_update()
    )
    for previous in previous_codes:
        previous.consumed_at = instant

    code = f"{secrets.randbelow(1_000_000):06d}"
    record = PhoneVerificationCode(
        user_id=user_id,
        phone_e164=phone_e164,
        purpose=purpose,
        channel="whatsapp",
        code_hmac=_otp_hmac(phone_e164, purpose, code, settings.otp_hmac_secret),
        created_at=instant,
        expires_at=instant + timedelta(minutes=2),
    )
    limit.sends_in_window += 1
    limit.next_send_at = instant + timedelta(seconds=60)
    # Issuing a fresh code resets the *verification* backoff so the recipient
    # can actually try the new code. This is safe: sends are capped at
    # 3/hour and codes expire after 2 minutes, which bounds brute-force
    # guessing to a handful of attempts per code (see M8 analysis).
    limit.blocked_until = None
    session.add(record)
    session.flush()
    return record, code


def verify_otp(
    session: Session,
    phone_e164: str,
    purpose: str,
    submitted_code: str,
    settings: AuthSettings,
    *,
    user_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> PhoneVerificationCode:
    instant = now or datetime.now(timezone.utc)
    limit = _locked_limit(session, phone_e164, purpose)
    if limit.blocked_until and limit.blocked_until > instant:
        raise OtpRateLimited("OTP verification is temporarily delayed.")
    record = session.scalar(
        select(PhoneVerificationCode)
        .where(
            PhoneVerificationCode.phone_e164 == phone_e164,
            PhoneVerificationCode.purpose == purpose,
            PhoneVerificationCode.consumed_at.is_(None),
        )
        .with_for_update()
    )
    valid = (
        record is not None
        and record.expires_at > instant
        and (user_id is None or record.user_id in (None, user_id))
        and hmac.compare_digest(
            record.code_hmac,
            _otp_hmac(phone_e164, purpose, submitted_code, settings.otp_hmac_secret),
        )
    )
    if not valid or record is None:
        if record is not None:
            record.attempt_count += 1
            # M8: bound the guesses per issued code. Consuming the row on the
            # last allowed failure makes the code unusable even after the
            # time-based backoff expires; the recipient must request a new one.
            if record.attempt_count >= MAX_FAILED_ATTEMPTS_PER_CODE:
                record.consumed_at = instant
        limit.failed_attempts += 1
        backoff_seconds = min(2 ** min(limit.failed_attempts, 10), 3600)
        limit.blocked_until = instant + timedelta(seconds=backoff_seconds)
        session.flush()
        session.commit()
        raise InvalidOtp("The verification code is invalid or expired.")
    record.consumed_at = instant
    limit.failed_attempts = 0
    limit.blocked_until = None
    session.flush()
    return record


def consume_failed_delivery(session: Session, record_id: uuid.UUID) -> None:
    # Locked, non-stale read: ``session.get`` returns identity-map objects
    # without re-querying, so an explicitly locked select is used instead.
    record = session.scalar(
        select(PhoneVerificationCode)
        .where(PhoneVerificationCode.id == record_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if record is not None and record.consumed_at is None:
        record.consumed_at = datetime.now(timezone.utc)
        session.commit()
