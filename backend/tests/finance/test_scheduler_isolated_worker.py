"""The real scheduler thread, driven against a disposable database.

These tests start the production worker thread (``start_worker``) with an
injected session factory pointing at a temporary SQLite file. The control row,
the pause checks, the heartbeat rows and the single-flight guard are the real
ones; only the provider-facing sweep is replaced by a counter so no money call
is made. Nothing here touches a shared database or the network.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.models.finance import FinanceSchedulerControl, FinanceSchedulerWorker
from app.services.finance import reconciliation_scheduler as sched


class _FakeService:
    """Counts sweep calls and can be held open to test overlap."""

    calls: list[str] = []
    gate: threading.Event | None = None

    def __init__(self, session: Session, actor: str) -> None:
        self.session = session
        self.actor = actor

    def reconcile_provider_pending_intents(self, *, limit: int) -> SimpleNamespace:
        _FakeService.calls.append("payments")
        if _FakeService.gate is not None:
            _FakeService.gate.wait(timeout=5)
        return SimpleNamespace(attempted=(), changed=(), skipped=(), failed=())

    def reconcile_provider_pending_refunds(self, *, limit: int) -> SimpleNamespace:
        _FakeService.calls.append("refunds")
        return SimpleNamespace(attempted=(), changed=(), skipped=(), failed=())


def _settings(**overrides: Any) -> sched.SchedulerSettings:
    base = sched.SchedulerSettings(
        enabled=True,
        interval_seconds=0.1,
        batch_limit=5,
        max_rows_per_run=10,
        max_runtime_seconds=5.0,
        backoff_base_seconds=1.0,
        backoff_cap_seconds=2.0,
    )
    return sched.SchedulerSettings(**{**base.__dict__, **overrides})


@pytest.fixture()
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    engine = create_engine(
        f"sqlite:///{tmp_path / 'scheduler.db'}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(engine, "connect")
    def _wal(dbapi_connection: Any, _record: Any) -> None:
        # The worker thread and the test share one file: WAL keeps a reader from
        # blocking the heartbeat writer, which rollback-journal mode would do.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    FinanceSchedulerControl.metadata.create_all(
        engine,
        tables=[
            FinanceSchedulerControl.__table__,
            FinanceSchedulerWorker.__table__,
        ],
    )
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    _FakeService.calls = []
    _FakeService.gate = None
    alerts_calls: list[Any] = []
    monkeypatch.setattr(sched, "FinanceService", _FakeService)
    monkeypatch.setattr(sched, "load_settings", lambda: _settings())
    monkeypatch.setattr(
        sched, "evaluate_alerts", lambda session_factory=None: alerts_calls.append(1)
    )
    sched.reset_state()
    sched.stop_worker()
    try:
        yield SimpleNamespace(
            engine=engine,
            factory=factory,
            alerts=alerts_calls,
            set_paused=lambda paused: _set_paused(factory, paused),
            workers=lambda: _workers(factory),
        )
    finally:
        sched.stop_worker()
        sched.reset_state()
        engine.dispose()


def _set_paused(factory: Any, paused: bool) -> Any:
    session = factory()
    try:
        state = (
            sched.pause(session, actor="isolated-test", reason="rehearsal")
            if paused
            else sched.resume(session, actor="isolated-test", reason="rehearsal")
        )
        session.commit()
        return state
    finally:
        session.close()


def _workers(factory: Any) -> list[FinanceSchedulerWorker]:
    session = factory()
    try:
        return list(session.scalars(select(FinanceSchedulerWorker)).all())
    finally:
        session.close()


def _wait_for(predicate: Any, timeout: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_worker_thread_sweeps_pauses_and_resumes(isolated: Any) -> None:
    sched.start_worker(session_factory=isolated.factory)
    assert _wait_for(lambda: len(_FakeService.calls) >= 4), "the thread never swept"

    # A committed pause stops new sweeps; a run already in flight may finish.
    isolated.set_paused(True)
    observed = len(_FakeService.calls)
    time.sleep(0.5)
    settled = len(_FakeService.calls)
    time.sleep(0.5)
    assert len(_FakeService.calls) == settled, "a paused scheduler kept sweeping"
    assert settled - observed <= 2  # at most the tail of one in-flight sweep

    assert _wait_for(lambda: _last_status() == sched.SKIPPED_PAUSED, timeout=3)
    assert sched.diagnostics()["heartbeat_failures"] == 0
    paused_heartbeat = isolated.workers()[0]
    assert paused_heartbeat.state == "paused"
    # A pause must not erase the history of the last completed sweep.
    assert paused_heartbeat.last_run_at is not None
    assert paused_heartbeat.last_run_status == sched.COMPLETED

    isolated.set_paused(False)
    assert _wait_for(lambda: len(_FakeService.calls) > settled + 1)
    assert _wait_for(lambda: _last_status() == sched.COMPLETED, timeout=3)
    # The heartbeat is written after the report, so wait for the row itself.
    # The poll interval is generous: under a loaded suite the report can be
    # observable a moment before the heartbeat commit lands.
    assert _wait_for(lambda: isolated.workers()[0].state == "running", timeout=10)
    assert isolated.alerts, "alerts were never evaluated after a tick"


def test_pause_survives_a_restart(isolated: Any) -> None:
    isolated.set_paused(True)
    sched.stop_worker()
    sched.reset_state()
    _FakeService.calls = []

    sched.start_worker(session_factory=isolated.factory)
    time.sleep(0.6)
    assert _FakeService.calls == [], "a deployment paused before restart swept anyway"
    assert _wait_for(lambda: _last_status() == sched.SKIPPED_PAUSED, timeout=3)

    isolated.set_paused(False)
    assert _wait_for(lambda: len(_FakeService.calls) >= 2)


def test_concurrent_ticks_never_sweep_twice(isolated: Any) -> None:
    gate = threading.Event()
    _FakeService.gate = gate
    results: list[str] = []

    def _run() -> None:
        results.append(sched.tick(session_factory=isolated.factory).status)

    first = threading.Thread(target=_run)
    first.start()
    assert _wait_for(lambda: "payments" in _FakeService.calls, timeout=3)

    second = sched.tick(session_factory=isolated.factory)
    assert second.status == sched.SKIPPED_OVERLAP
    assert _FakeService.calls == ["payments"], "the overlapping tick entered the sweep"

    gate.set()
    first.join(timeout=5)
    assert results == [sched.COMPLETED]


def _last_status() -> str | None:
    report = sched.last_report()
    return report.status if report is not None else None
