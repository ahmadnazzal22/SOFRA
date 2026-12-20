"""Reconciliation scheduler: no overlap, bounds, backoff, control, idempotency.

The pure tests replace ``FinanceService`` with a scripted double and use a stub
session, so no database is touched. One integration test runs the real sweep
against the isolated finance database and a scripted provider to prove a
scheduled run settles a pending refund exactly once.

Central pause is exercised in ``test_scheduler_control.py`` against real
cross-session databases; here the control snapshot is injected so the sweep
mechanics stay deterministic.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select

from app.models.finance import (
    FinanceJournalEntry,
    FinanceJournalLine,
    FinanceRefund,
)
from app.services.finance import reconciliation_scheduler as scheduler
from app.services.finance.scheduler_control import ControlState
from tests.finance.conftest import FinanceFixture

NOW = datetime.now(timezone.utc)
RUNNING = ControlState(paused=False, version=1)


@pytest.fixture(autouse=True)
def _reset_scheduler_state():
    scheduler.reset_state()
    yield
    scheduler.reset_state()


def _settings(**overrides: Any) -> scheduler.SchedulerSettings:
    base: dict[str, Any] = {
        "enabled": True,
        "interval_seconds": 300.0,
        "batch_limit": 20,
        "max_rows_per_run": 100,
        "max_runtime_seconds": 60.0,
        "backoff_base_seconds": 30.0,
        "backoff_cap_seconds": 900.0,
    }
    base.update(overrides)
    return scheduler.SchedulerSettings(**base)


@dataclass
class _Result:
    attempted: tuple[str, ...]
    changed: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()


class _Session:
    """Minimal session double: records commit/rollback/close and lock calls."""

    def __init__(
        self,
        *,
        dialect: str = "sqlite",
        lock_available: bool = True,
        control: ControlState | None = None,
    ) -> None:
        bind = (
            None
            if dialect == "sqlite"
            else SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        )
        self.bind = bind
        self._lock_available = lock_available
        self._control = control
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.lock_keys: list[int] = []
        self.added: list[Any] = []

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True

    def add(self, row: Any) -> None:
        self.added.append(row)

    def flush(self) -> None:
        return None

    def get(self, model: Any, key: Any, **kwargs: Any) -> Any:
        del key, kwargs
        if self._control is None:
            return None
        if getattr(model, "__name__", "") != "FinanceSchedulerControl":
            return None  # no worker row yet: the double inserts a new one
        return SimpleNamespace(
            state="paused" if self._control.paused else "running",
            state_version=self._control.version,
            reason=self._control.reason,
            updated_by=self._control.updated_by,
            updated_at=self._control.updated_at,
        )

    def scalar(self, statement: Any, params: dict[str, Any] | None = None) -> bool:
        del statement
        key = (params or {}).get("key")
        if key is not None:
            self.lock_keys.append(int(key))
        return self._lock_available


def _install_service(
    monkeypatch: pytest.MonkeyPatch,
    *,
    calls: list[tuple[str, int]],
    per_batch: int = 20,
    error: BaseException | None = None,
    gate: threading.Event | None = None,
    entered: threading.Event | None = None,
) -> None:
    """Replace the sweep service with one that reports ``per_batch`` rows."""

    class _Service:
        def __init__(self, session: Any, actor: str | None = None) -> None:
            self.session = session
            self.actor = actor

        def _run(self, kind: str, limit: int) -> _Result:
            calls.append((kind, limit))
            if entered is not None:
                entered.set()
            if gate is not None:
                assert gate.wait(5), "test gate was never released"
            if error is not None:
                raise error
            rows = tuple(f"row-{kind}-{index}" for index in range(per_batch))
            return _Result(attempted=rows)

        def reconcile_provider_pending_intents(self, *, limit: int) -> _Result:
            return self._run("intents", limit)

        def reconcile_provider_pending_refunds(self, *, limit: int) -> _Result:
            return self._run("refunds", limit)

    monkeypatch.setattr(scheduler, "FinanceService", _Service)


# --------------------------------------------------------------------- defaults
def test_scheduler_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(scheduler.ENABLED_VARIABLE, raising=False)
    assert scheduler.load_settings().enabled is False


def test_settings_are_clamped_to_safe_ranges(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(scheduler.ENABLED_VARIABLE, "yes")
    monkeypatch.setenv(scheduler.INTERVAL_VARIABLE, "5")
    monkeypatch.setenv(scheduler.BATCH_VARIABLE, "5000")
    monkeypatch.setenv(scheduler.MAX_ROWS_VARIABLE, "0")
    monkeypatch.setenv(scheduler.MAX_RUNTIME_VARIABLE, "not-a-number")
    settings = scheduler.load_settings()
    assert settings.enabled is True
    assert settings.interval_seconds == scheduler.MIN_INTERVAL_SECONDS
    assert settings.batch_limit == scheduler.MAX_BATCH_LIMIT
    assert settings.max_rows_per_run == 1
    assert settings.max_runtime_seconds == scheduler.DEFAULT_MAX_RUNTIME_SECONDS


def test_disabled_scheduler_never_calls_the_sweep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    _install_service(monkeypatch, calls=calls)
    report = scheduler.run_once(
        settings=_settings(enabled=False),
        session_factory=_Session,
        trigger="schedule",
        control=RUNNING,
    )
    assert report.status == scheduler.SKIPPED_DISABLED
    assert calls == []


def test_a_paused_control_skips_the_schedule_but_manual_runs_still_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    _install_service(monkeypatch, calls=calls)
    paused = ControlState(paused=True, version=7, reason="provider outage")

    skipped = scheduler.run_once(
        settings=_settings(),
        session_factory=_Session,
        trigger="schedule",
        honor_pause=True,
        control=paused,
    )
    assert skipped.status == scheduler.SKIPPED_PAUSED
    assert calls == []

    manual = scheduler.run_once(
        settings=_settings(batch_limit=20, max_rows_per_run=40),
        session_factory=_Session,
        trigger="manual",
        control=paused,
    )
    assert manual.status == scheduler.COMPLETED
    assert calls == [("intents", 20), ("refunds", 20)]


def test_run_is_bounded_by_batch_and_row_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    # 20 payments + 20 refunds per iteration, 80 allowed -> exactly two batches.
    _install_service(monkeypatch, calls=calls, per_batch=20)
    report = scheduler.run_once(
        settings=_settings(batch_limit=20, max_rows_per_run=80),
        session_factory=_Session,
        control=RUNNING,
    )
    assert report.status == scheduler.COMPLETED
    assert report.batches == 2
    assert report.attempted_total == 80
    assert calls == [
        ("intents", 20),
        ("refunds", 20),
        ("intents", 20),
        ("refunds", 20),
    ]


def test_idle_sweep_stops_after_one_empty_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    _install_service(monkeypatch, calls=calls, per_batch=0)
    report = scheduler.run_once(
        settings=_settings(), session_factory=_Session, control=RUNNING
    )
    assert report.status == scheduler.COMPLETED
    assert report.batches == 1
    assert report.attempted_total == 0
    assert len(calls) == 2


# ------------------------------------------------------------------- overlap
def test_overlapping_run_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, int]] = []
    gate = threading.Event()
    entered = threading.Event()
    _install_service(monkeypatch, calls=calls, gate=gate, entered=entered)
    outcome: dict[str, Any] = {}

    def _first() -> None:
        outcome["report"] = scheduler.run_once(
            settings=_settings(),
            session_factory=_Session,
            trigger="schedule",
            control=RUNNING,
        )

    thread = threading.Thread(target=_first, daemon=True)
    thread.start()
    assert entered.wait(5), "the first sweep never started"
    second = scheduler.run_once(
        settings=_settings(),
        session_factory=_Session,
        trigger="schedule",
        control=RUNNING,
    )
    assert second.status == scheduler.SKIPPED_OVERLAP
    assert len(calls) == 1  # the second run touched nothing

    gate.set()
    thread.join(timeout=5)
    assert outcome["report"].status == scheduler.COMPLETED


def test_second_deployment_is_blocked_by_the_postgres_advisory_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    _install_service(monkeypatch, calls=calls)
    session = _Session(dialect="postgresql", lock_available=False)
    report = scheduler.run_once(
        settings=_settings(), session_factory=lambda: session, control=RUNNING
    )
    assert report.status == scheduler.SKIPPED_OVERLAP
    assert report.attempted_total == 0
    assert calls == []
    assert session.lock_keys == [scheduler.ADVISORY_LOCK_KEY]
    assert session.closed is True


def test_advisory_lock_is_released_after_a_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    _install_service(monkeypatch, calls=calls, per_batch=0)
    session = _Session(dialect="postgresql")
    report = scheduler.run_once(
        settings=_settings(), session_factory=lambda: session, control=RUNNING
    )
    assert report.status == scheduler.COMPLETED
    # Try-lock then unlock, same key, same session.
    assert session.lock_keys == [
        scheduler.ADVISORY_LOCK_KEY,
        scheduler.ADVISORY_LOCK_KEY,
    ]
    assert session.closed is True


# -------------------------------------------------------------------- failures
def test_failure_records_only_the_exception_class(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    _install_service(
        monkeypatch,
        calls=calls,
        error=RuntimeError("sk_live_secret customer@example.com"),
    )
    session = _Session()
    report = scheduler.run_once(
        settings=_settings(), session_factory=lambda: session, control=RUNNING
    )
    assert report.status == scheduler.FAILED
    assert report.failure_reason == "RuntimeError"
    assert session.rollbacks == 1
    assert session.closed is True
    rendered = json.dumps(report.as_dict())
    for forbidden in ("sk_live", "customer@example.com", "secret"):
        assert forbidden not in rendered


def test_backoff_grows_and_resets() -> None:
    settings = _settings(backoff_base_seconds=10.0, backoff_cap_seconds=25.0)
    failed = scheduler.ReconciliationRunReport(
        trigger="schedule",
        status=scheduler.FAILED,
        started_at=NOW,
        finished_at=NOW,
        duration_seconds=0.0,
        batches=0,
        failure_reason="RuntimeError",
    )
    delays = [scheduler._note_outcome(failed, settings) for _ in range(4)]
    assert delays == [10.0, 20.0, 25.0, 25.0]
    assert scheduler.status()["backoff"]["consecutive_failures"] == 4

    completed = scheduler.ReconciliationRunReport(
        trigger="schedule",
        status=scheduler.COMPLETED,
        started_at=NOW,
        finished_at=NOW,
        duration_seconds=0.0,
        batches=1,
    )
    assert scheduler._note_outcome(completed, settings) is None
    assert scheduler.status()["backoff"]["consecutive_failures"] == 0
    assert scheduler.status()["backoff"]["next_delay_seconds"] is None


def test_status_exposes_no_rows_or_references(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []
    _install_service(monkeypatch, calls=calls, per_batch=2)
    scheduler.run_once(
        settings=_settings(batch_limit=2, max_rows_per_run=4),
        session_factory=_Session,
        control=RUNNING,
    )
    payload = scheduler.status()
    assert payload["last_report"]["attempted_total"] == 4
    rendered = json.dumps(payload)
    assert "row-" not in rendered
    assert payload["last_report"]["payments"]["attempted"] == 2


# ---------------------------------------------------------- real sweep, once
def test_scheduled_sweep_settles_a_pending_refund_exactly_once(
    finance_db: FinanceFixture,
    monkeypatch: pytest.MonkeyPatch,
    refund_provider,
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="20.000")
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.sched", provider_code="paytabs"
    )
    service.mark_payment_captured(intent.id, "capture.sched")
    refund_provider.status = "pending"
    requested = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("20.000"),
        reason="scheduled sweep fixture",
        commission_policy="keep",
        idempotency_key="refund.sched",
    )
    service.approve_refund(requested.id)
    submitted = service.submit_refund(requested.id)
    finance_db.commit()
    assert submitted.status == "processing"
    journals_before = len(
        list(finance_db.session.scalars(select(FinanceJournalEntry)))
    )

    refund_provider.restage(submitted.provider_reference, status="succeeded")
    settings = _settings(batch_limit=10, max_rows_per_run=50)

    first = scheduler.run_once(
        settings=settings,
        session_factory=finance_db.factory,
        trigger="schedule",
    )
    assert first.status == scheduler.COMPLETED
    assert first.refunds["changed"] == 1

    second = scheduler.run_once(
        settings=settings,
        session_factory=finance_db.factory,
        trigger="schedule",
    )
    assert second.status == scheduler.COMPLETED
    assert second.refunds["attempted"] == 0

    finance_db.session.expire_all()
    settled = finance_db.session.get(FinanceRefund, requested.id)
    assert settled.status == "succeeded"
    journals_after = len(
        list(finance_db.session.scalars(select(FinanceJournalEntry)))
    )
    assert journals_after == journals_before + 1
    lines = list(
        finance_db.session.scalars(
            select(FinanceJournalLine).where(
                FinanceJournalLine.transaction_id == settled.journal_entry_id
            )
        )
    )
    debit = sum(line.amount for line in lines if line.side == "debit")
    credit = sum(line.amount for line in lines if line.side == "credit")
    assert debit == credit == Decimal("20.000")
