"""Opt-in, bounded reconciliation scheduler for the PayTabs payment/refund sweep.

The project has no broker or worker daemon. The WhatsApp and notification
outboxes each run one explicit module-level thread, started from the FastAPI
lifespan and gated by an environment flag. This scheduler follows that shape and
delegates every state change to the existing operator-driven sweeps
(:meth:`FinanceService.reconcile_provider_pending_intents` and
:meth:`FinanceService.reconcile_provider_pending_refunds`), so no second money
path is introduced.

Guarantees, and their limits, stated plainly:

* **off by default** — ``SOFRA_RECONCILIATION_SCHEDULER_ENABLED`` must be truthy;
* **one sweep at a time** per process (a thread lock) and per deployment (a
  PostgreSQL session advisory lock), so two overlapping runs cannot split a
  batch or post a refund twice;
* **central pause** — the decision lives in ``finance_scheduler_control``
  (:mod:`app.services.finance.scheduler_control`), not in a Python flag, so
  pausing one API worker pauses every worker that can read the database. A
  scheduled sweep that cannot read the control row does not start;
* **bounded** by batch size, rows per run and a wall-clock deadline, and a pause
  that arrives mid-run stops the *next* batch instead of aborting a committed
  one;
* **failures are isolated** — a failing run is logged and backed off; a row that
  fails inside a sweep is retried by a later *query*, never by a second provider
  refund (the refund state machine refuses resubmission);
* **observable** — a heartbeat per process records which control version it
  observed, so an operator can tell a paused-and-compliant worker from a stale
  or non-converged one;
* **no sensitive data in logs** — counts, durations, statuses and exception
  *class names* only. Never a provider key, reference, amount or customer field.

The advisory lock is session-scoped, so it is released explicitly at the end of
every run and again when the connection closes.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import text

from app.models.finance import FinanceSchedulerControl
from app.services.finance import scheduler_control
from app.services.finance.scheduler_control import (
    ControlState,
    ControlUnavailable,
    ControlVersionConflict,
)
from app.services.finance.service import FinanceService

logger = logging.getLogger(__name__)

ENABLED_VARIABLE = "SOFRA_RECONCILIATION_SCHEDULER_ENABLED"
INTERVAL_VARIABLE = "SOFRA_RECONCILIATION_INTERVAL_SECONDS"
BATCH_VARIABLE = "SOFRA_RECONCILIATION_BATCH_LIMIT"
MAX_ROWS_VARIABLE = "SOFRA_RECONCILIATION_MAX_ROWS_PER_RUN"
MAX_RUNTIME_VARIABLE = "SOFRA_RECONCILIATION_MAX_RUNTIME_SECONDS"
BACKOFF_BASE_VARIABLE = "SOFRA_RECONCILIATION_BACKOFF_BASE_SECONDS"
BACKOFF_CAP_VARIABLE = "SOFRA_RECONCILIATION_BACKOFF_CAP_SECONDS"
HEARTBEAT_TTL_VARIABLE = "SOFRA_RECONCILIATION_HEARTBEAT_TTL_SECONDS"

DEFAULT_INTERVAL_SECONDS = 300.0
DEFAULT_BATCH_LIMIT = 20
DEFAULT_MAX_ROWS_PER_RUN = 100
DEFAULT_MAX_RUNTIME_SECONDS = 60.0
DEFAULT_BACKOFF_BASE_SECONDS = 30.0
DEFAULT_BACKOFF_CAP_SECONDS = 900.0
# PayTabs rate limits a practice profile quickly, so a sub-minute cadence is
# never useful and is clamped rather than honoured.
MIN_INTERVAL_SECONDS = 30.0
MAX_BATCH_LIMIT = 100
# Poll cadence while the scheduler is disabled, so flipping the flag on takes
# effect without a restart.
DISABLED_POLL_SECONDS = 15.0
# Stable advisory-lock key ("SOFRRECO"); one sweep per database, not per table.
ADVISORY_LOCK_KEY = 0x534F46525245434F
ACTOR = "scheduler.reconciliation"

# Run outcome values, also used by the admin status endpoint.
COMPLETED = "completed"
FAILED = "failed"
SKIPPED_DISABLED = "skipped_disabled"
SKIPPED_PAUSED = "skipped_paused"
SKIPPED_OVERLAP = "skipped_overlap"
SKIPPED_CONTROL_UNAVAILABLE = "skipped_control_unavailable"


def _truthy(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _number(name: str, default: float, *, minimum: float) -> float:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Ignoring non-numeric scheduler setting %s", name)
        return default
    if value < minimum:
        return minimum
    return value


def _integer(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        logger.warning("Ignoring non-numeric scheduler setting %s", name)
        return default
    return max(minimum, min(maximum, value))


@dataclass(frozen=True)
class SchedulerSettings:
    enabled: bool
    interval_seconds: float
    batch_limit: int
    max_rows_per_run: int
    max_runtime_seconds: float
    backoff_base_seconds: float
    backoff_cap_seconds: float
    heartbeat_ttl_seconds: int = scheduler_control.DEFAULT_HEARTBEAT_TTL_SECONDS


def load_settings() -> SchedulerSettings:
    """Read the scheduler configuration; every value is clamped to a safe range."""
    return SchedulerSettings(
        enabled=_truthy(ENABLED_VARIABLE),
        interval_seconds=_number(
            INTERVAL_VARIABLE, DEFAULT_INTERVAL_SECONDS, minimum=MIN_INTERVAL_SECONDS
        ),
        batch_limit=_integer(
            BATCH_VARIABLE, DEFAULT_BATCH_LIMIT, minimum=1, maximum=MAX_BATCH_LIMIT
        ),
        max_rows_per_run=_integer(
            MAX_ROWS_VARIABLE, DEFAULT_MAX_ROWS_PER_RUN, minimum=1, maximum=1000
        ),
        max_runtime_seconds=_number(
            MAX_RUNTIME_VARIABLE, DEFAULT_MAX_RUNTIME_SECONDS, minimum=1.0
        ),
        backoff_base_seconds=_number(
            BACKOFF_BASE_VARIABLE, DEFAULT_BACKOFF_BASE_SECONDS, minimum=1.0
        ),
        backoff_cap_seconds=_number(
            BACKOFF_CAP_VARIABLE, DEFAULT_BACKOFF_CAP_SECONDS, minimum=1.0
        ),
        heartbeat_ttl_seconds=int(
            _number(
                HEARTBEAT_TTL_VARIABLE,
                scheduler_control.DEFAULT_HEARTBEAT_TTL_SECONDS,
                minimum=30.0,
            )
        ),
    )


@dataclass(frozen=True)
class ReconciliationRunReport:
    """One sweep attempt, safe to log or return over HTTP."""

    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime
    duration_seconds: float
    batches: int = 0
    payments: dict[str, int] = field(default_factory=dict)
    refunds: dict[str, int] = field(default_factory=dict)
    failure_reason: str | None = None
    control_version: int | None = None
    paused_mid_run: bool = False

    @property
    def attempted_total(self) -> int:
        return self.payments.get("attempted", 0) + self.refunds.get("attempted", 0)

    def as_dict(self) -> dict[str, Any]:
        return {
            "trigger": self.trigger,
            "status": self.status,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "duration_seconds": round(self.duration_seconds, 3),
            "batches": self.batches,
            "attempted_total": self.attempted_total,
            "payments": dict(self.payments),
            "refunds": dict(self.refunds),
            "failure_reason": self.failure_reason,
            "control_version": self.control_version,
            "paused_mid_run": self.paused_mid_run,
        }


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_RUN_LOCK = threading.Lock()
_STOP = threading.Event()
_THREAD: threading.Thread | None = None
# Set only when a caller injects one (isolated rehearsal); production leaves it
# None so the worker always resolves the process session factory.
_SESSION_FACTORY: Callable[[], Any] | None = None
_LAST_REPORT: ReconciliationRunReport | None = None
_CONSECUTIVE_FAILURES = 0
_NEXT_DELAY_SECONDS: float | None = None
# Operational counters for the alerts module. No money or customer data.
_DIAGNOSTICS: dict[str, int] = {
    "lock_release_failures": 0,
    "control_read_failures": 0,
    "heartbeat_failures": 0,
    "sweeps_started": 0,
    "sweeps_skipped_pause": 0,
    "sweeps_skipped_control": 0,
    "pauses_mid_run": 0,
}
# Per-process identity and start time, reported in the heartbeat.
_WORKER_ID = scheduler_control.new_worker_id()
_WORKER_STARTED_AT = _utcnow()


def _bump(name: str, amount: int = 1) -> None:
    _DIAGNOSTICS[name] = _DIAGNOSTICS.get(name, 0) + amount


def diagnostics() -> dict[str, int]:
    return dict(_DIAGNOSTICS)


def _supports_advisory_lock(session: Any) -> bool:
    bind = getattr(session, "bind", None)
    dialect = getattr(bind, "dialect", None)
    return getattr(dialect, "name", "") == "postgresql"


def _acquire_advisory_lock(session: Any) -> bool:
    """Take the deployment-wide sweep lock, or report that another run holds it."""
    if not _supports_advisory_lock(session):
        # SQLite (isolated test databases) has no advisory locks; the thread
        # lock is the only guard there and that is sufficient for one process.
        return True
    return bool(
        session.scalar(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY}
        )
    )


def _release_advisory_lock(session: Any) -> None:
    if not _supports_advisory_lock(session):
        return
    try:
        session.scalar(
            text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY}
        )
    except Exception as exc:  # pragma: no cover - connection already gone
        # The lock dies with the session anyway; log the class only.
        _bump("lock_release_failures")
        logger.warning(
            "reconciliation.scheduler.lock_release_failed reason=%s",
            type(exc).__name__,
        )


def _fresh_control(session: Any) -> ControlState:
    """Read the control row from the database, bypassing the identity map."""
    try:
        row = session.get(
            FinanceSchedulerControl,
            scheduler_control.CONTROL_KEY,
            populate_existing=True,
        )
    except Exception as exc:
        raise ControlUnavailable(type(exc).__name__) from exc
    if row is None:
        return ControlState(paused=False, version=0)
    return ControlState(
        paused=row.state == scheduler_control.PAUSED,
        version=int(row.state_version),
        reason=row.reason,
        updated_by=row.updated_by,
        updated_at=row.updated_at,
        exists=True,
    )


def read_control(session: Any) -> ControlState:
    """Public control read used by the routes and the alert evaluator."""
    return _fresh_control(session)


def _control_via(factory: Callable[[], Any]) -> ControlState:
    """Read the control state on its own short-lived session.

    A dedicated connection matters twice: the sweep's transaction keeps its own
    snapshot, and a pause committed by another worker must be seen by the next
    check rather than a stale snapshot. The control read never writes money.
    """
    session = factory()
    try:
        return _fresh_control(session)
    finally:
        try:
            session.close()
        except Exception:  # pragma: no cover - defensive
            pass


def _heartbeat(
    factory: Callable[[], Any],
    *,
    state: str,
    observed_version: int,
    report: ReconciliationRunReport | None = None,
) -> None:
    """Persist presence; a heartbeat failure must never fail a money sweep."""
    session = factory()
    try:
        scheduler_control.record_heartbeat(
            session,
            worker_id=_WORKER_ID,
            state=state,
            observed_version=observed_version,
            started_at=_WORKER_STARTED_AT,
            last_run_at=report.finished_at if report is not None else None,
            last_run_status=report.status if report is not None else None,
            last_run_duration_ms=(
                int(report.duration_seconds * 1000) if report is not None else None
            ),
            consecutive_failures=_CONSECUTIVE_FAILURES,
        )
        session.commit()
    except Exception as exc:
        _bump("heartbeat_failures")
        logger.warning(
            "reconciliation.scheduler.heartbeat_failed reason=%s",
            type(exc).__name__,
        )
        try:
            session.rollback()
        except Exception:  # pragma: no cover - defensive
            pass
    finally:
        try:
            session.close()
        except Exception:  # pragma: no cover - defensive
            pass


def _empty_counts() -> dict[str, int]:
    return {"attempted": 0, "changed": 0, "skipped": 0, "failed": 0}


def _accumulate(target: dict[str, int], result: Any) -> int:
    for key in ("attempted", "changed", "skipped", "failed"):
        target[key] += len(getattr(result, key, ()) or ())
    return len(getattr(result, "attempted", ()) or ())


def run_once(
    *,
    settings: SchedulerSettings | None = None,
    session_factory: Callable[[], Any] | None = None,
    trigger: str = "manual",
    honor_pause: bool = False,
    now: datetime | None = None,
    control: ControlState | None = None,
) -> ReconciliationRunReport:
    """Run one bounded sweep.

    ``honor_pause`` is set by the background loop only: an operator-triggered
    run (the admin endpoint) must still work while the schedule is paused, so a
    pause never blocks an incident response.

    ``control`` injects a known control snapshot (tests). When it is omitted the
    control row is read from the same session the sweep uses; if that read fails
    a scheduled run does not start at all.
    """
    settings = settings or load_settings()
    started_at = now or _utcnow()
    started = time.perf_counter()
    state = control

    def _report(status: str, **kwargs: Any) -> ReconciliationRunReport:
        report = ReconciliationRunReport(
            trigger=trigger,
            status=status,
            started_at=started_at,
            finished_at=_utcnow(),
            duration_seconds=time.perf_counter() - started,
            control_version=state.version if state is not None else None,
            **kwargs,
        )
        global _LAST_REPORT
        _LAST_REPORT = report
        if status in {COMPLETED, FAILED}:
            logger.info(
                "reconciliation.scheduler.run trigger=%s status=%s batches=%d "
                "attempted=%d payments_changed=%d refunds_changed=%d failed_rows=%d "
                "duration_ms=%d reason=%s paused_mid_run=%s",
                trigger,
                status,
                report.batches,
                report.attempted_total,
                report.payments.get("changed", 0),
                report.refunds.get("changed", 0),
                report.payments.get("failed", 0) + report.refunds.get("failed", 0),
                int(report.duration_seconds * 1000),
                report.failure_reason or "none",
                report.paused_mid_run,
            )
        return report

    if not settings.enabled:
        return _report(SKIPPED_DISABLED)
    if not _RUN_LOCK.acquire(blocking=False):
        # A sweep is already in flight in this process; never queue a second.
        return _report(SKIPPED_OVERLAP)

    session = None
    locked = False
    payments = _empty_counts()
    refunds = _empty_counts()
    batches = 0
    deadline = started + settings.max_runtime_seconds
    paused_mid_run = False
    try:
        if session_factory is None:
            from app.db.session import get_session_factory

            session_factory = get_session_factory()
        control_factory = session_factory
        session = session_factory()

        if state is None:
            try:
                state = _control_via(control_factory)
            except ControlUnavailable as exc:
                _bump("control_read_failures")
                _bump("sweeps_skipped_control")
                logger.error(
                    "reconciliation.scheduler.control_unavailable reason=%s",
                    exc.args[0] if exc.args else "unknown",
                )
                return _report(SKIPPED_CONTROL_UNAVAILABLE)

        if honor_pause and state.paused:
            _bump("sweeps_skipped_pause")
            _heartbeat(
                control_factory,
                state=scheduler_control.PAUSED,
                observed_version=state.version,
            )
            return _report(SKIPPED_PAUSED)

        locked = _acquire_advisory_lock(session)
        if not locked:
            # Another deployment is sweeping this database.
            return _report(SKIPPED_OVERLAP)

        if honor_pause:
            # Close the race between the first check and taking the lock: a
            # pause requested in that window must prevent this run entirely.
            state = _control_via(control_factory)
            if state.paused:
                _bump("sweeps_skipped_pause")
                _heartbeat(
                    control_factory,
                    state=scheduler_control.PAUSED,
                    observed_version=state.version,
                )
                return _report(SKIPPED_PAUSED)

        _bump("sweeps_started")
        while (
            payments["attempted"] + refunds["attempted"]
            < settings.max_rows_per_run
            and time.perf_counter() < deadline
        ):
            if honor_pause:
                # A pause lands between batches, never in the middle of one:
                # each batch is a committed, verified unit of work.
                refreshed = _control_via(control_factory)
                if refreshed.paused:
                    paused_mid_run = True
                    state = refreshed
                    _bump("pauses_mid_run")
                    break
                state = refreshed
            service = FinanceService(session, actor=ACTOR)
            payment_result = service.reconcile_provider_pending_intents(
                limit=settings.batch_limit
            )
            refund_result = service.reconcile_provider_pending_refunds(
                limit=settings.batch_limit
            )
            session.commit()
            batches += 1
            touched = _accumulate(payments, payment_result) + _accumulate(
                refunds, refund_result
            )
            if touched == 0:
                break
        completed = _report(
            COMPLETED,
            batches=batches,
            payments=payments,
            refunds=refunds,
            paused_mid_run=paused_mid_run,
        )
        if state is not None:
            # Carry the outcome into the heartbeat so an operator can see when
            # the last real sweep finished and how it ended, without logs.
            _heartbeat(
                control_factory,
                state=(
                    scheduler_control.PAUSED
                    if state.paused
                    else scheduler_control.RUNNING
                ),
                observed_version=state.version,
                report=completed,
            )
        return completed
    except ControlUnavailable as exc:
        _bump("control_read_failures")
        _bump("sweeps_skipped_control")
        if session is not None:
            try:
                session.rollback()
            except Exception:  # pragma: no cover - defensive
                pass
        logger.error(
            "reconciliation.scheduler.control_unavailable reason=%s",
            exc.args[0] if exc.args else "unknown",
        )
        return _report(SKIPPED_CONTROL_UNAVAILABLE)
    except Exception as exc:
        # Counts and the exception class only: provider text can echo secrets.
        if session is not None:
            try:
                session.rollback()
            except Exception:  # pragma: no cover - defensive
                pass
        return _report(
            FAILED,
            batches=batches,
            payments=payments,
            refunds=refunds,
            failure_reason=type(exc).__name__,
            paused_mid_run=paused_mid_run,
        )
    finally:
        if session is not None:
            if locked:
                _release_advisory_lock(session)
            try:
                session.close()
            except Exception:  # pragma: no cover - defensive
                pass
        _RUN_LOCK.release()


def tick(
    *,
    settings: SchedulerSettings | None = None,
    now: datetime | None = None,
    session_factory: Callable[[], Any] | None = None,
) -> ReconciliationRunReport:
    """One background scheduling decision: disable, then central pause, then sweep."""
    return run_once(
        settings=settings,
        trigger="schedule",
        honor_pause=True,
        now=now,
        session_factory=session_factory,
    )


def _note_outcome(
    report: ReconciliationRunReport, settings: SchedulerSettings
) -> float | None:
    """Update failure counters; return the backoff delay for the next tick.

    A failed run backs off exponentially (capped). A completed run clears the
    counter, so a single provider outage does not slow the schedule afterwards.
    """
    global _CONSECUTIVE_FAILURES, _NEXT_DELAY_SECONDS
    if report.status == FAILED:
        _CONSECUTIVE_FAILURES += 1
        backoff = min(
            settings.backoff_base_seconds * (2 ** (_CONSECUTIVE_FAILURES - 1)),
            settings.backoff_cap_seconds,
        )
        _NEXT_DELAY_SECONDS = backoff
        logger.warning(
            "reconciliation.scheduler.backoff failures=%d delay_seconds=%d",
            _CONSECUTIVE_FAILURES,
            int(backoff),
        )
        return backoff
    if report.status == COMPLETED and _CONSECUTIVE_FAILURES:
        logger.info(
            "reconciliation.scheduler.recovered failures=%d", _CONSECUTIVE_FAILURES
        )
        _CONSECUTIVE_FAILURES = 0
        _NEXT_DELAY_SECONDS = None
    return None


def evaluate_alerts(
    session_factory: Callable[[], Any] | None = None,
) -> dict[str, Any] | None:
    """Evaluate operational alerts with the process's own database session.

    Called after every scheduled tick so alerts fire without an external
    poller, and exposed for the admin health endpoint. Any failure is logged by
    class only and never affects a money sweep.
    """
    # Imported lazily: the alerts module registers Prometheus metrics, which no
    # unit test of the sweep mechanics needs.
    from app.services.finance import reconciliation_alerts

    try:
        if session_factory is None:
            from app.db.session import get_session_factory

            session_factory = get_session_factory()
        session = session_factory()
    except Exception as exc:
        logger.warning(
            "reconciliation.scheduler.alert_evaluation_failed reason=%s",
            type(exc).__name__,
        )
        return None
    try:
        payload = status(session=session)
        return reconciliation_alerts.health(payload, session=session)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning(
            "reconciliation.scheduler.alert_evaluation_failed reason=%s",
            type(exc).__name__,
        )
        return None
    finally:
        try:
            session.close()
        except Exception:  # pragma: no cover - defensive
            pass


def _worker_loop(session_factory: Callable[[], Any] | None = None) -> None:
    while not _STOP.is_set():
        settings = load_settings()
        delay = (
            _NEXT_DELAY_SECONDS
            if _NEXT_DELAY_SECONDS is not None
            else settings.interval_seconds
        )
        if not settings.enabled:
            delay = min(delay, DISABLED_POLL_SECONDS)
        if _STOP.wait(delay):
            return
        if not settings.enabled:
            continue
        report = tick(settings=settings, session_factory=session_factory)
        _note_outcome(report, settings)
        evaluate_alerts(session_factory=session_factory)


def start_worker(*, session_factory: Callable[[], Any] | None = None) -> None:
    """Start the scheduling thread. A no-op while the feature flag is off.

    ``session_factory`` exists so an isolated environment (a rehearsal or a test
    harness) can drive the real thread against a disposable database; production
    passes nothing and the process session factory is used.
    """
    global _THREAD, _SESSION_FACTORY
    if _THREAD is not None and _THREAD.is_alive():
        return
    _SESSION_FACTORY = session_factory
    _STOP.clear()
    _THREAD = threading.Thread(
        target=_worker_loop,
        args=(session_factory,),
        name="reconciliation-scheduler",
        daemon=True,
    )
    _THREAD.start()
    settings = load_settings()
    # Report the central state, never a local assumption: a deployment that was
    # paused before a restart stays paused until an operator resumes it.
    control_text = "unknown"
    try:
        factory = session_factory
        if factory is None:
            from app.db.session import get_session_factory

            factory = get_session_factory()
        with factory() as session:
            state = _fresh_control(session)
            control_text = "paused" if state.paused else "running"
    except Exception as exc:
        logger.warning(
            "reconciliation.scheduler.control_startup_read_failed reason=%s",
            type(exc).__name__,
        )
    logger.info(
        "reconciliation.scheduler.started enabled=%s interval_seconds=%d "
        "batch_limit=%d max_rows_per_run=%d control=%s worker=%s",
        settings.enabled,
        int(settings.interval_seconds),
        settings.batch_limit,
        settings.max_rows_per_run,
        control_text,
        _WORKER_ID,
    )


def stop_worker() -> None:
    global _SESSION_FACTORY
    _STOP.set()
    if _THREAD is not None:
        _THREAD.join(timeout=5)
    _SESSION_FACTORY = None


def pause(
    session: Any,
    *,
    actor: str,
    reason: str | None = None,
    expected_version: int | None = None,
) -> ControlState:
    """Pause scheduled sweeps deployment-wide. The caller commits the session."""
    return scheduler_control.set_state(
        session,
        paused=True,
        actor=actor,
        reason=reason,
        expected_version=expected_version,
    )


def resume(
    session: Any,
    *,
    actor: str,
    reason: str | None = None,
    expected_version: int | None = None,
) -> ControlState:
    """Resume scheduled sweeps and clear accumulated failure backoff."""
    global _CONSECUTIVE_FAILURES, _NEXT_DELAY_SECONDS
    state = scheduler_control.set_state(
        session,
        paused=False,
        actor=actor,
        reason=reason,
        expected_version=expected_version,
    )
    _CONSECUTIVE_FAILURES = 0
    _NEXT_DELAY_SECONDS = None
    return state


def status(session: Any | None = None) -> dict[str, Any]:
    """Scheduler state for the admin status endpoint; no secrets, no rows.

    Without a session only process-local state is reported and the central
    control is marked unavailable instead of guessed.
    """
    settings = load_settings()
    control: dict[str, Any]
    workers: list[dict[str, Any]] = []
    compliance: dict[str, int] = {}
    control_available = False
    if session is not None:
        try:
            state = _fresh_control(session)
            report = scheduler_control.worker_report(
                session,
                control=state,
                stale_after_seconds=settings.heartbeat_ttl_seconds,
            )
            control = report["control"]
            workers = report["workers"]
            compliance = report["compliance"]
            control_available = True
        except Exception as exc:
            logger.warning(
                "reconciliation.scheduler.status_control_failed reason=%s",
                type(exc).__name__,
            )
            control = {"available": False}
    else:
        control = {"available": False}
    return {
        "enabled": settings.enabled,
        "running": bool(_THREAD is not None and _THREAD.is_alive()),
        "worker_id": _WORKER_ID,
        "control_available": control_available,
        "paused": control.get("paused"),
        "control": control,
        "workers": workers,
        "compliance": compliance,
        "heartbeat_ttl_seconds": settings.heartbeat_ttl_seconds,
        "interval_seconds": settings.interval_seconds,
        "batch_limit": settings.batch_limit,
        "max_rows_per_run": settings.max_rows_per_run,
        "max_runtime_seconds": settings.max_runtime_seconds,
        "backoff": {
            "base_seconds": settings.backoff_base_seconds,
            "cap_seconds": settings.backoff_cap_seconds,
            "consecutive_failures": _CONSECUTIVE_FAILURES,
            "next_delay_seconds": _NEXT_DELAY_SECONDS,
        },
        "diagnostics": diagnostics(),
        "last_report": _LAST_REPORT.as_dict() if _LAST_REPORT is not None else None,
    }


def last_report() -> ReconciliationRunReport | None:
    return _LAST_REPORT


def worker_identity() -> dict[str, Any]:
    return {
        "worker_id": _WORKER_ID,
        "started_at": _WORKER_STARTED_AT.isoformat(),
        "thread_alive": bool(_THREAD is not None and _THREAD.is_alive()),
    }


def reset_state() -> None:
    """Clear in-process state. Tests only; production never calls this."""
    global _LAST_REPORT, _CONSECUTIVE_FAILURES, _NEXT_DELAY_SECONDS
    _STOP.clear()
    _LAST_REPORT = None
    _CONSECUTIVE_FAILURES = 0
    _NEXT_DELAY_SECONDS = None
    for key in _DIAGNOSTICS:
        _DIAGNOSTICS[key] = 0


__all__ = [
    "ACTOR",
    "COMPLETED",
    "ControlState",
    "ControlUnavailable",
    "ControlVersionConflict",
    "FAILED",
    "ReconciliationRunReport",
    "SKIPPED_CONTROL_UNAVAILABLE",
    "SKIPPED_DISABLED",
    "SKIPPED_OVERLAP",
    "SKIPPED_PAUSED",
    "SchedulerSettings",
    "diagnostics",
    "evaluate_alerts",
    "last_report",
    "load_settings",
    "pause",
    "read_control",
    "reset_state",
    "resume",
    "run_once",
    "scheduler_control",
    "start_worker",
    "status",
    "stop_worker",
    "tick",
    "worker_identity",
]
