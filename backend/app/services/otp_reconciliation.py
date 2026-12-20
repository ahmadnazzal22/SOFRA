"""Reconcile OTP delivery acknowledgements after a provider accepts a send.

A provider 2xx (or a successful reconcile-by-id) proves the message was
accepted, not that it reached the device. WAHA reports the ack asynchronously:
``PENDING``/``SERVER`` first, then ``DEVICE``/``READ`` or ``ERROR``. This module
records one receipt per sent code and polls the provider by message id.

On a late ``ERROR`` the code is invalidated only when it is still the newest
unconsumed code for that phone/purpose, and the hour-window send slot is
refunded only in that same case. A code that was verified is never touched, and
a superseded code is already consumed by the replacement send.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.authentication import (
    OtpDeliveryReceipt,
    PhoneVerificationCode,
    PhoneVerificationLimit,
)
from app.services.otp import DeliveryResult

logger = logging.getLogger(__name__)

# Arbitrary application-wide key for pg_advisory_xact_lock. Only one process
# may reconcile at a time; the lock is released when the transaction ends.
_ADVISORY_LOCK_KEY = 0x534F4652414F5450

_PENDING = "pending"
_DELIVERED = "delivered"
_READ = "read"
_FAILED = "failed"
_UNKNOWN = "unknown"

_TERMINAL_STATUSES = {_DELIVERED, _READ, _FAILED, _UNKNOWN}

# WAHA ack map: -1 ERROR, 0 PENDING, 1 SERVER, 2 DEVICE, 3 READ, 4 PLAYED.
_ACK_ERROR = -1
_ACK_DEVICE = 2
_ACK_READ = 3
_ACK_PLAYED = 4


class StatusProvider(Protocol):
    """The reconciliation surface a provider must expose."""

    def fetch_status(self, chat_id: str, message_id: str) -> Any: ...


@dataclass(frozen=True)
class ReconciliationReport:
    checked: int = 0
    updated: int = 0
    failed: int = 0
    unknown: int = 0
    skipped: bool = False


_STOP = threading.Event()
_THREAD: threading.Thread | None = None
_SESSION_FACTORY: Callable[[], Session] | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def status_for_ack(ack: int | None, ack_name: str | None) -> str:
    """Map a provider acknowledgement onto a receipt status."""
    name = str(ack_name or "").strip().upper()
    if name == "ERROR" or (isinstance(ack, int) and ack < 0):
        return _FAILED
    if name == "PLAYED" or ack == _ACK_PLAYED:
        return _READ
    if name == "READ" or ack == _ACK_READ:
        return _READ
    if name == "DEVICE" or ack == _ACK_DEVICE:
        return _DELIVERED
    return _PENDING


def record_delivery_result(
    session: Session,
    code_id: Any,
    result: DeliveryResult,
) -> OtpDeliveryReceipt | None:
    """Persist the provider message id for a code that was accepted for send."""
    if not result.reconcilable or not result.message_id:
        return None
    provider = result.channel if result.channel in {"whatsapp", "sms"} else "whatsapp"
    receipt = OtpDeliveryReceipt(
        code_id=code_id,
        provider=provider,
        provider_message_id=result.message_id,
        chat_id=result.chat_id,
        ack=result.ack,
        ack_name=result.ack_name,
        status=status_for_ack(result.ack, result.ack_name),
    )
    session.add(receipt)
    return receipt


def _try_lock(session: Session) -> bool:
    if session.bind is None or session.bind.dialect.name != "postgresql":
        return True
    return bool(
        session.execute(
            text("SELECT pg_try_advisory_xact_lock(:key)"),
            {"key": _ADVISORY_LOCK_KEY},
        ).scalar()
    )


def _apply_failed(session: Session, receipt: OtpDeliveryReceipt, now: datetime) -> bool:
    """Invalidate a failed newest code and refund its send slot.

    Returns True only when the row was still usable and therefore changed.
    """
    code = session.scalar(
        select(PhoneVerificationCode)
        .where(PhoneVerificationCode.id == receipt.code_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if code is None:
        return False
    if code.consumed_at is not None:
        # Already verified, or already replaced/invalidated: do not refund.
        return False
    newer = session.scalar(
        select(PhoneVerificationCode.id)
        .where(
            PhoneVerificationCode.phone_e164 == code.phone_e164,
            PhoneVerificationCode.purpose == code.purpose,
            PhoneVerificationCode.created_at > code.created_at,
        )
        .limit(1)
    )
    if newer is not None:
        # A newer code exists; issuing it already consumed this one.
        return False
    code.consumed_at = now
    limit = session.scalar(
        select(PhoneVerificationLimit)
        .where(
            PhoneVerificationLimit.phone_e164 == code.phone_e164,
            PhoneVerificationLimit.purpose == code.purpose,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if limit is not None:
        limit.sends_in_window = max(0, limit.sends_in_window - 1)
        if limit.next_send_at is not None and limit.next_send_at > now:
            limit.next_send_at = now
    return True


def _advance(
    session: Session,
    receipt: OtpDeliveryReceipt,
    ack: int | None,
    ack_name: str | None,
    now: datetime,
) -> str:
    status = status_for_ack(ack, ack_name)
    receipt.ack = ack
    receipt.ack_name = ack_name
    receipt.status = status
    if status == _FAILED:
        _apply_failed(session, receipt, now)
    return status


def poll_once(
    session_factory: Callable[[], Session] | None = None,
    *,
    provider: StatusProvider | None = None,
    now: datetime | None = None,
    limit: int = 50,
    max_age_seconds: int = 900,
) -> ReconciliationReport:
    """Poll pending receipts once. Safe to call from tests and the worker."""
    instant = now or _now()
    if provider is None:
        provider = _default_provider()
    if provider is None:
        return ReconciliationReport(skipped=True)
    if session_factory is None:
        session_factory = _SESSION_FACTORY
    if session_factory is None:
        from app.db.session import get_session_factory

        session_factory = get_session_factory()

    checked = updated = failed = unknown = 0
    with session_factory() as session:
        if not _try_lock(session):
            session.rollback()
            return ReconciliationReport(skipped=True)
        oldest = instant - timedelta(seconds=max_age_seconds)
        # Nothing useful can be learned about a receipt this old; stop polling.
        stale = session.scalars(
            select(OtpDeliveryReceipt)
            .where(
                OtpDeliveryReceipt.status == _PENDING,
                OtpDeliveryReceipt.created_at < oldest,
            )
            .limit(limit)
        ).all()
        for receipt in stale:
            receipt.status = _UNKNOWN
            unknown += 1
        receipts = session.scalars(
            select(OtpDeliveryReceipt)
            .where(
                OtpDeliveryReceipt.status == _PENDING,
                OtpDeliveryReceipt.created_at >= oldest,
            )
            .order_by(OtpDeliveryReceipt.created_at)
            .limit(limit)
        ).all()
        for receipt in receipts:
            checked += 1
            receipt.check_attempts += 1
            receipt.last_checked_at = instant
            if not receipt.chat_id or not receipt.provider_message_id:
                receipt.status = _UNKNOWN
                unknown += 1
                continue
            try:
                state = provider.fetch_status(
                    receipt.chat_id, receipt.provider_message_id
                )
            except Exception as exc:  # pragma: no cover - provider guard
                logger.warning(
                    "otp.reconciliation.lookup_failed reason=%s",
                    type(exc).__name__,
                )
                continue
            if state is None:
                if receipt.created_at < instant - timedelta(
                    seconds=max_age_seconds
                ):
                    receipt.status = _UNKNOWN
                    unknown += 1
                continue
            status = _advance(
                session, receipt, state.ack, state.ack_name, instant
            )
            updated += 1
            if status == _FAILED:
                failed += 1
        session.commit()
    return ReconciliationReport(
        checked=checked,
        updated=updated,
        failed=failed,
        unknown=unknown,
    )


def _default_provider() -> StatusProvider | None:
    from app.services.otp_providers import WahaOtpProvider, providers_from_environment

    whatsapp, _ = providers_from_environment()
    if isinstance(whatsapp, WahaOtpProvider) and whatsapp.enabled:
        return whatsapp
    return None


def _interval_seconds() -> float:
    raw = os.getenv("AUTH_OTP_RECONCILIATION_INTERVAL_SECONDS", "10")
    try:
        value = float(raw)
    except ValueError:
        return 10.0
    return min(max(value, 2.0), 300.0)


def _enabled() -> bool:
    raw = os.getenv("AUTH_OTP_RECONCILIATION_ENABLED", "").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    return os.getenv("AUTH_WAHA_ENABLED", "").strip().lower() == "true"


def _worker_loop(interval: float) -> None:
    while not _STOP.is_set():
        try:
            report = poll_once()
            if report.failed:
                logger.warning(
                    "otp.reconciliation.failed_deliveries count=%d", report.failed
                )
        except Exception as exc:  # pragma: no cover - defensive thread guard
            logger.warning(
                "otp.reconciliation.tick_failed reason=%s", type(exc).__name__
            )
        _STOP.wait(interval)


def start_worker(*, session_factory: Callable[[], Session] | None = None) -> None:
    """Start the reconciliation thread when WAHA is enabled.

    ``session_factory`` exists for an isolated harness; production passes
    nothing and the process session factory is used.
    """
    global _THREAD, _SESSION_FACTORY
    if _THREAD is not None and _THREAD.is_alive():
        return
    if not _enabled():
        return
    if session_factory is None and os.getenv("SOFRA_TESTING") == "1":
        return
    _SESSION_FACTORY = session_factory
    _STOP.clear()
    _THREAD = threading.Thread(
        target=_worker_loop,
        args=(_interval_seconds(),),
        name="otp-reconciliation",
        daemon=True,
    )
    _THREAD.start()
    logger.info("otp.reconciliation.started interval_seconds=%s", _interval_seconds())


def stop_worker() -> None:
    global _THREAD, _SESSION_FACTORY
    _STOP.set()
    if _THREAD is not None:
        _THREAD.join(timeout=5)
    _THREAD = None
    _SESSION_FACTORY = None
