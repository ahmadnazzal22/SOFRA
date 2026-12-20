"""Deployment-wide control state for the finance reconciliation scheduler.

The scheduler used to pause with a Python flag, which only paused the process
that received the request. This module puts the decision in the database so
every API worker reads the same state before it may start a sweep, and so a
restart cannot silently resume settling refunds.

Design, stated plainly:

* **One row per scheduler** (``finance_scheduler_control``). Its absence means
  "no operator has ever paused this deployment", which is the same as running.
  The environment flag is still the master switch: control can only *restrict*
  scheduled sweeps, never enable them.
* **Monotonic ``state_version``.** Every accepted change increments it, and a
  worker records the version it observed in its heartbeat. An operator can then
  see whether every worker has actually converged on a pause instead of
  assuming it.
* **Serialised changes.** A change is a compare-and-set on ``state_version``.
  A caller that passes ``expected_version`` loses with
  :class:`ControlVersionConflict` instead of overwriting a concurrent operator.
  Without an expected version the write still only applies to the version that
  was just read, and is retried a bounded number of times.
* **Fail closed.** If the control row cannot be read, a *scheduled* sweep does
  not start (:class:`ControlUnavailable` at the call site). Money never moves
  because a control read failed.
* **Secrets and PII.** Only an operator identifier, a short reason and
  operational counters are stored. No provider reference, amount or customer
  data belongs here.
"""

from __future__ import annotations

import logging
import os
import socket
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.finance import FinanceSchedulerControl, FinanceSchedulerWorker

logger = logging.getLogger(__name__)

CONTROL_KEY = "reconciliation_scheduler"
RUNNING = "running"
PAUSED = "paused"

# A worker that has not written a heartbeat for this long is reported as stale
# (crashed, partitioned or never started), never as compliant by default.
DEFAULT_HEARTBEAT_TTL_SECONDS = 180
MAX_REASON_LENGTH = 256
MAX_ACTOR_LENGTH = 120
_CAS_ATTEMPTS = 4


class ControlUnavailable(RuntimeError):
    """The central control state could not be read or written."""


class ControlVersionConflict(RuntimeError):
    """A concurrent operator changed the control state first."""

    def __init__(self, expected: int, current: int) -> None:
        super().__init__(
            f"Scheduler control is at version {current}, not the expected "
            f"{expected}; re-read the state and retry deliberately."
        )
        self.expected = expected
        self.current = current


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class ControlState:
    """A snapshot of the deployment control row, safe to log or return."""

    paused: bool
    version: int
    reason: str | None = None
    updated_by: str | None = None
    updated_at: datetime | None = None
    exists: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "paused": self.paused,
            "state": PAUSED if self.paused else RUNNING,
            "version": self.version,
            "reason": self.reason,
            "updated_by": self.updated_by,
            "updated_at": (
                self.updated_at.isoformat() if self.updated_at is not None else None
            ),
            "explicit": self.exists,
        }


def _row_state(row: FinanceSchedulerControl) -> ControlState:
    return ControlState(
        paused=row.state == PAUSED,
        version=int(row.state_version),
        reason=row.reason,
        updated_by=row.updated_by,
        updated_at=_aware(row.updated_at),
        exists=True,
    )


def get_control(session: Session) -> ControlState:
    """Read the control row. Absence means "never paused", version 0."""
    try:
        row = session.get(FinanceSchedulerControl, CONTROL_KEY)
    except Exception as exc:  # pragma: no cover - depends on the database
        raise ControlUnavailable(type(exc).__name__) from exc
    if row is None:
        return ControlState(paused=False, version=0)
    return _row_state(row)


def _ensure_row(session: Session) -> None:
    if session.get(FinanceSchedulerControl, CONTROL_KEY) is not None:
        return
    try:
        with session.begin_nested():
            session.add(
                FinanceSchedulerControl(
                    key=CONTROL_KEY,
                    state=RUNNING,
                    state_version=1,
                    updated_by="system",
                )
            )
            session.flush()
    except IntegrityError:
        # Another process created it first; the row is all that matters.
        return


def _clean(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    return text[:limit]


def set_state(
    session: Session,
    *,
    paused: bool,
    actor: str,
    reason: str | None = None,
    expected_version: int | None = None,
    now: datetime | None = None,
) -> ControlState:
    """Pause or resume scheduled sweeps; the caller commits.

    ``expected_version`` turns the change into an explicit compare-and-set, so
    two operators cannot silently overwrite each other. A mismatch raises
    :class:`ControlVersionConflict` and changes nothing.
    """
    who = _clean(actor, MAX_ACTOR_LENGTH)
    if not who:
        raise ValueError("A scheduler control change needs an operator identity.")
    moment = _aware(now) or _utcnow()
    target = PAUSED if paused else RUNNING
    _ensure_row(session)

    for attempt in range(_CAS_ATTEMPTS):
        row = session.get(FinanceSchedulerControl, CONTROL_KEY)
        if row is None:  # pragma: no cover - _ensure_row just created it
            raise ControlUnavailable("control row is missing")
        session.refresh(row)
        current = int(row.state_version)
        if expected_version is not None and current != expected_version:
            raise ControlVersionConflict(expected_version, current)
        result = session.execute(
            FinanceSchedulerControl.__table__.update()
            .where(
                FinanceSchedulerControl.key == CONTROL_KEY,
                FinanceSchedulerControl.state_version == current,
            )
            .values(
                state=target,
                state_version=current + 1,
                reason=_clean(reason, MAX_REASON_LENGTH),
                updated_by=who,
                updated_at=moment,
            )
        )
        if result.rowcount == 1:
            session.expire(row)
            refreshed = session.get(FinanceSchedulerControl, CONTROL_KEY)
            assert refreshed is not None
            state = _row_state(refreshed)
            logger.warning(
                "reconciliation.control.changed state=%s version=%d actor=%s",
                state.as_dict()["state"],
                state.version,
                who,
            )
            return state
        # The row moved between the read and the write: re-read and retry.
        logger.info(
            "reconciliation.control.retry attempt=%d", attempt + 1
        )
        session.expire(row)

    raise ControlUnavailable("control update did not converge")


def record_heartbeat(
    session: Session,
    *,
    worker_id: str,
    state: str,
    observed_version: int,
    started_at: datetime,
    last_run_at: datetime | None = None,
    last_run_status: str | None = None,
    last_run_duration_ms: int | None = None,
    consecutive_failures: int = 0,
    now: datetime | None = None,
) -> None:
    """Persist this process's presence and the control version it observed."""
    moment = _aware(now) or _utcnow()
    row = session.get(FinanceSchedulerWorker, worker_id)
    if row is None:
        row = FinanceSchedulerWorker(
            worker_id=worker_id,
            hostname=socket.gethostname()[:120] or "unknown",
            pid=os.getpid(),
            started_at=_aware(started_at) or moment,
            heartbeat_at=moment,
            state=state,
            observed_version=observed_version,
        )
        session.add(row)
    row.heartbeat_at = moment
    row.state = state
    row.observed_version = observed_version
    row.consecutive_failures = max(0, int(consecutive_failures))
    if last_run_at is not None:
        row.last_run_at = _aware(last_run_at)
    if last_run_status is not None:
        row.last_run_status = last_run_status[:32]
    if last_run_duration_ms is not None:
        row.last_run_duration_ms = int(last_run_duration_ms)
    session.flush()


def worker_report(
    session: Session,
    *,
    control: ControlState | None = None,
    stale_after_seconds: int = DEFAULT_HEARTBEAT_TTL_SECONDS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Report each worker's compliance with the central control state.

    ``ok`` means the worker's last heartbeat observed the current control
    version. ``not_converged`` means it is still on an older version (for
    example it has not yet noticed a pause). ``stale`` means no heartbeat within
    the TTL, so its compliance is unknown rather than assumed.
    """
    moment = _aware(now) or _utcnow()
    state = control or get_control(session)
    rows = list(
        session.scalars(
            select(FinanceSchedulerWorker).order_by(
                FinanceSchedulerWorker.heartbeat_at.desc()
            )
        )
    )
    workers: list[dict[str, Any]] = []
    counts = {"total": 0, "ok": 0, "not_converged": 0, "stale": 0}
    for row in rows:
        heartbeat = _aware(row.heartbeat_at)
        age = max(0.0, (moment - heartbeat).total_seconds()) if heartbeat else None
        if age is None or age > stale_after_seconds:
            status = "stale"
        elif int(row.observed_version) < state.version:
            status = "not_converged"
        elif state.paused and row.state != PAUSED:
            # It reports itself running although it claims the paused version.
            status = "not_converged"
        else:
            status = "ok"
        counts["total"] += 1
        counts[status] += 1
        workers.append(
            {
                "worker_id": row.worker_id,
                "hostname": row.hostname,
                "pid": row.pid,
                "state": row.state,
                "observed_version": int(row.observed_version),
                "heartbeat_age_seconds": int(age) if age is not None else None,
                "status": status,
                "last_run_at": (
                    _aware(row.last_run_at).isoformat()
                    if row.last_run_at is not None
                    else None
                ),
                "last_run_status": row.last_run_status,
                "last_run_duration_ms": row.last_run_duration_ms,
                "consecutive_failures": int(row.consecutive_failures),
            }
        )
    return {
        "control": state.as_dict(),
        "heartbeat_ttl_seconds": stale_after_seconds,
        "workers": workers,
        "compliance": counts,
        "all_compliant": bool(workers) and counts["ok"] == counts["total"],
    }


def new_worker_id() -> str:
    """A per-process identifier; generated once by the scheduler module."""
    return uuid.uuid4().hex


def heartbeat_age(
    heartbeat_at: datetime, *, now: datetime | None = None
) -> timedelta | None:
    moment = _aware(now) or _utcnow()
    value = _aware(heartbeat_at)
    if value is None:
        return None
    return moment - value


__all__ = [
    "CONTROL_KEY",
    "ControlState",
    "ControlUnavailable",
    "ControlVersionConflict",
    "DEFAULT_HEARTBEAT_TTL_SECONDS",
    "PAUSED",
    "RUNNING",
    "get_control",
    "heartbeat_age",
    "new_worker_id",
    "record_heartbeat",
    "set_state",
    "worker_report",
]
