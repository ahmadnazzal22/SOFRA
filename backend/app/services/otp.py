from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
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
    pass


class OtpProvider(Protocol):
    enabled: bool

    def send(self, phone_e164: str, code: str) -> None: ...


class DisabledOtpProvider:
    enabled = False

    def send(self, phone_e164: str, code: str) -> None:
        raise OtpDeliveryError("OTP provider is not configured.")


class FakeOtpProvider:
    enabled = True

    def __init__(self) -> None:
        if os.getenv("SOFRA_TESTING") != "1":
            raise RuntimeError("Fake OTP providers are available only in tests.")
        self.deliveries: list[tuple[str, str]] = []

    def send(self, phone_e164: str, code: str) -> None:
        self.deliveries.append((phone_e164, code))


class OtpDispatcher:
    def __init__(self, whatsapp: OtpProvider, sms: OtpProvider) -> None:
        self.whatsapp = whatsapp
        self.sms = sms

    def send(self, phone_e164: str, code: str) -> str:
        if self.whatsapp.enabled:
            try:
                self.whatsapp.send(phone_e164, code)
                return "whatsapp"
            except OtpDeliveryError:
                pass
        if self.sms.enabled:
            self.sms.send(phone_e164, code)
            return "sms"
        raise OtpDeliveryError("No OTP delivery provider is configured.")


def default_otp_dispatcher() -> OtpDispatcher:
    from app.services.whatsapp import WhatsAppOtpProvider

    return OtpDispatcher(WhatsAppOtpProvider(), DisabledOtpProvider())


def _locked_limit(session: Session, phone: str, purpose: str) -> PhoneVerificationLimit:
    session.execute(
        insert(PhoneVerificationLimit)
        .values(phone_e164=phone, purpose=purpose)
        .on_conflict_do_nothing(index_elements=["phone_e164", "purpose"])
    )
    return session.scalar(
        select(PhoneVerificationLimit)
        .where(
            PhoneVerificationLimit.phone_e164 == phone,
            PhoneVerificationLimit.purpose == purpose,
        )
        .with_for_update()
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
    if limit.blocked_until and limit.blocked_until > instant:
        raise OtpRateLimited("OTP requests are temporarily delayed.")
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
    record = session.get(PhoneVerificationCode, record_id, with_for_update=True)
    if record is not None and record.consumed_at is None:
        record.consumed_at = datetime.now(timezone.utc)
        session.commit()
