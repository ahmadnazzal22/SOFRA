"""Scheduler control: cross-session pause, CAS, heartbeats and fail-closed.

The fast tests use a temporary *file* SQLite database with independent
connections (never an in-memory shared connection), so a pause committed by one
session is genuinely a different transaction from the read in another. One
PostgreSQL test repeats the essential property on the disposable cluster the
finance suite already uses.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from test_rbac_idor_postgres import (  # noqa: E402,F401
    ephemeral_pg as postgres_cluster,  # re-exported so pytest sees the fixture
)

from app.db.base import Base
from app.models.finance import FinanceSchedulerControl, FinanceSchedulerWorker
from app.services.finance import reconciliation_scheduler as scheduler
from app.services.finance import scheduler_control
from app.services.finance.scheduler_control import (
    ControlState,
    ControlUnavailable,
    ControlVersionConflict,
)

TABLES = [FinanceSchedulerControl.__table__, FinanceSchedulerWorker.__table__]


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


@pytest.fixture()
def db(tmp_path):
    """Temporary file database with two independent session factories."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'control.db'}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _wal(dbapi_connection, _record) -> None:
        # WAL lets the operator's pause commit while the sweep connection still
        # holds its read snapshot, exactly like two PostgreSQL sessions would.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=10000")
        cursor.close()

    Base.metadata.create_all(engine, tables=TABLES)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    engine.dispose()


def _install_service(
    monkeypatch: pytest.MonkeyPatch,
    *,
    calls: list[str],
    gate: threading.Event | None = None,
    entered: threading.Event | None = None,
):
    """Replace the sweep with a double that records each batch."""

    class _Result:
        def __init__(self, rows: int) -> None:
            self.attempted = tuple(f"row-{index}" for index in range(rows))
            self.changed = ()
            self.skipped = ()
            self.failed = ()

    class _Service:
        def __init__(self, session: Any, actor: str | None = None) -> None:
            self.session = session
            self.actor = actor

        def _run(self, kind: str) -> _Result:
            calls.append(kind)
            if entered is not None and len(calls) == 1:
                entered.set()
            if gate is not None and len(calls) == 1:
                assert gate.wait(10), "test gate was never released"
            return _Result(1)

        def reconcile_provider_pending_intents(self, *, limit: int) -> _Result:
            return self._run("intents")

        def reconcile_provider_pending_refunds(self, *, limit: int) -> _Result:
            return self._run("refunds")

    monkeypatch.setattr(scheduler, "FinanceService", _Service)


# ----------------------------------------------------------- central pause
def test_pause_in_one_session_is_visible_to_another(db) -> None:
    worker_a, worker_b = db(), db()
    try:
        assert scheduler_control.get_control(worker_a).paused is False
        state = scheduler.pause(worker_a, actor="admin-a", reason="provider outage")
        worker_a.commit()
        assert state.paused is True
        assert state.version == 2

        seen = scheduler_control.get_control(worker_b)
        assert seen.paused is True
        assert seen.version == 2
        assert seen.reason == "provider outage"
        assert seen.updated_by == "admin-a"
    finally:
        worker_a.close()
        worker_b.close()


def test_paused_control_blocks_a_scheduled_sweep(
    db, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    _install_service(monkeypatch, calls=calls)
    with db() as admin:
        scheduler.pause(admin, actor="admin-a")
        admin.commit()

    report = scheduler.tick(settings=_settings(), session_factory=db)
    assert report.status == scheduler.SKIPPED_PAUSED
    assert calls == []

    with db() as check:
        worker = scheduler_control.worker_report(check)
        assert worker["control"]["paused"] is True
        assert worker["workers"], "the paused worker must still heartbeat"
        assert worker["workers"][0]["state"] == scheduler_control.PAUSED
        assert worker["compliance"]["ok"] == 1


def test_resume_allows_the_next_scheduled_sweep(
    db, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    _install_service(monkeypatch, calls=calls)
    with db() as admin:
        scheduler.pause(admin, actor="admin-a")
        admin.commit()
    assert scheduler.tick(settings=_settings(), session_factory=db).status == (
        scheduler.SKIPPED_PAUSED
    )

    with db() as admin:
        scheduler.resume(admin, actor="admin-b")
        admin.commit()

    report = scheduler.tick(
        settings=_settings(batch_limit=5, max_rows_per_run=10), session_factory=db
    )
    assert report.status == scheduler.COMPLETED
    assert calls  # the sweep ran again


def test_restart_does_not_resume_a_paused_deployment(
    db, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    _install_service(monkeypatch, calls=calls)
    with db() as admin:
        scheduler.pause(admin, actor="admin-a")
        admin.commit()

    # A new process: all in-process state is gone, the database state is not.
    scheduler.reset_state()
    report = scheduler.tick(settings=_settings(), session_factory=db)
    assert report.status == scheduler.SKIPPED_PAUSED
    assert calls == []


def test_concurrent_resume_with_a_stale_version_is_refused(db) -> None:
    with db() as admin:
        paused = scheduler.pause(admin, actor="admin-a")
        admin.commit()
    assert paused.version == 2

    with db() as other:
        with pytest.raises(ControlVersionConflict) as conflict:
            scheduler.resume(other, actor="admin-b", expected_version=1)
        other.rollback()
        assert conflict.value.current == 2
        # Nothing changed: the deployment is still paused.
        assert scheduler_control.get_control(other).paused is True


def test_expected_version_serialises_two_operators(db) -> None:
    with db() as first:
        state = scheduler.pause(first, actor="admin-a", expected_version=1)
        first.commit()
    assert state.version == 2

    with db() as second:
        # A deliberate second change against the version it just read is fine.
        resumed = scheduler.resume(second, actor="admin-b", expected_version=2)
        second.commit()
        assert resumed.version == 3
        assert resumed.paused is False


def test_pause_requires_an_operator_identity(db) -> None:
    with db() as admin:
        with pytest.raises(ValueError):
            scheduler.pause(admin, actor="   ")
        admin.rollback()


def test_long_reason_is_truncated_not_persisted_raw(db) -> None:
    with db() as admin:
        state = scheduler.pause(admin, actor="admin-a", reason="x" * 900)
        admin.commit()
        assert state.reason is not None
        assert len(state.reason) == scheduler_control.MAX_REASON_LENGTH


# ---------------------------------------------------------------- heartbeat
def test_worker_report_flags_a_worker_that_has_not_converged(db) -> None:
    now = datetime.now(timezone.utc)
    with db() as admin:
        scheduler.pause(admin, actor="admin-a")
        admin.commit()
        state = scheduler_control.get_control(admin)
        assert state.version == 2
        # Worker A observed the pause; worker B is still on the older version.
        scheduler_control.record_heartbeat(
            admin,
            worker_id="worker-a",
            state=scheduler_control.PAUSED,
            observed_version=state.version,
            started_at=now,
            now=now,
        )
        scheduler_control.record_heartbeat(
            admin,
            worker_id="worker-b",
            state=scheduler_control.RUNNING,
            observed_version=state.version - 1,
            started_at=now,
            now=now,
        )
        admin.commit()
        report = scheduler_control.worker_report(admin, control=state, now=now)

    status = {row["worker_id"]: row["status"] for row in report["workers"]}
    assert status == {"worker-a": "ok", "worker-b": "not_converged"}
    assert report["compliance"]["not_converged"] == 1
    assert report["all_compliant"] is False


def test_stale_heartbeat_is_never_reported_compliant(db) -> None:
    now = datetime.now(timezone.utc)
    with db() as admin:
        state = scheduler_control.get_control(admin)
        scheduler_control.record_heartbeat(
            admin,
            worker_id="worker-crashed",
            state=scheduler_control.RUNNING,
            observed_version=state.version,
            started_at=now - timedelta(hours=1),
            now=now - timedelta(hours=1),
        )
        admin.commit()
        report = scheduler_control.worker_report(admin, control=state, now=now)

    assert report["workers"][0]["status"] == "stale"
    assert report["workers"][0]["heartbeat_age_seconds"] >= 3600
    assert report["all_compliant"] is False


# ------------------------------------------------------------- fail closed
def test_unreadable_control_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _install_service(monkeypatch, calls=calls)

    class _BrokenSession:
        bind = None

        def get(self, *_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("connection reset by peer: sk_live_secret")

        def rollback(self) -> None: ...

        def close(self) -> None: ...

    report = scheduler.run_once(
        settings=_settings(), session_factory=_BrokenSession, trigger="schedule"
    )
    assert report.status == scheduler.SKIPPED_CONTROL_UNAVAILABLE
    assert calls == []
    assert scheduler.diagnostics()["sweeps_skipped_control"] == 1


def test_pause_arriving_mid_sweep_stops_the_next_batch(
    db, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A committed batch finishes; no new batch starts after the pause."""
    calls: list[str] = []
    gate = threading.Event()
    entered = threading.Event()
    _install_service(monkeypatch, calls=calls, gate=gate, entered=entered)
    outcome: dict[str, Any] = {}

    def _run() -> None:
        outcome["report"] = scheduler.run_once(
            settings=_settings(batch_limit=5, max_rows_per_run=100),
            session_factory=db,
            trigger="schedule",
            honor_pause=True,
        )

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    assert entered.wait(10), "the first batch never started"

    with db() as admin:
        scheduler.pause(admin, actor="admin-a", reason="mid-run pause")
        admin.commit()

    gate.set()
    thread.join(timeout=15)
    report = outcome["report"]
    assert report.status == scheduler.COMPLETED
    assert report.paused_mid_run is True
    assert report.batches == 1
    # first batch = intents + refunds, second batch = refunds only (recorded
    # before the pause check), so the sweep stopped instead of looping.
    assert len(calls) == 2

    # A later tick refuses to start at all.
    before = len(calls)
    assert scheduler.tick(settings=_settings(), session_factory=db).status == (
        scheduler.SKIPPED_PAUSED
    )
    assert len(calls) == before


def test_status_reports_control_and_worker_compliance(db) -> None:
    with db() as admin:
        scheduler.pause(admin, actor="admin-a")
        admin.commit()
        state = scheduler_control.get_control(admin)
        scheduler_control.record_heartbeat(
            admin,
            worker_id="worker-a",
            state=scheduler_control.PAUSED,
            observed_version=state.version,
            started_at=datetime.now(timezone.utc),
        )
        admin.commit()
        payload = scheduler.status(session=admin)

    assert payload["control_available"] is True
    assert payload["paused"] is True
    assert payload["control"]["version"] == state.version
    assert payload["compliance"]["ok"] == 1
    assert payload["workers"][0]["worker_id"] == "worker-a"


def test_status_without_a_session_does_not_guess_the_control_state() -> None:
    payload = scheduler.status()
    assert payload["control_available"] is False
    assert payload["paused"] is None
    assert payload["control"] == {"available": False}


# ------------------------------------------------- real PostgreSQL cluster
def test_postgres_pause_is_deployment_wide(postgres_cluster) -> None:  # noqa: F811
    """Two independent connections: a pause committed by one blocks the other."""
    _engine, factory = postgres_cluster
    with factory() as admin:
        scheduler.pause(admin, actor="admin-a", reason="pg cross-connection")
        admin.commit()

    with factory() as other:
        assert scheduler_control.get_control(other).paused is True
        with pytest.raises(ControlVersionConflict):
            scheduler.resume(other, actor="admin-b", expected_version=1)
        other.rollback()

    report = scheduler.run_once(
        settings=_settings(),
        session_factory=factory,
        trigger="schedule",
        honor_pause=True,
    )
    assert report.status == scheduler.SKIPPED_PAUSED

    with factory() as admin:
        scheduler.resume(admin, actor="admin-a", expected_version=2)
        admin.commit()

    resumed = scheduler.run_once(
        settings=_settings(),
        session_factory=factory,
        trigger="schedule",
        honor_pause=True,
    )
    # Nothing is pending in this cluster, so the sweep completes with no rows.
    assert resumed.status == scheduler.COMPLETED
    assert resumed.attempted_total == 0


def test_control_state_is_not_shared_between_databases(db, tmp_path) -> None:
    """A pause must not leak through a module-level global."""
    with db() as admin:
        scheduler.pause(admin, actor="admin-a")
        admin.commit()

    other_engine = create_engine(
        f"sqlite:///{tmp_path / 'other.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(other_engine, tables=TABLES)
    other_factory = sessionmaker(bind=other_engine, expire_on_commit=False)
    try:
        with other_factory() as other:
            assert scheduler_control.get_control(other) == ControlState(
                paused=False, version=0
            )
    finally:
        other_engine.dispose()


def test_control_unavailable_is_a_runtime_error() -> None:
    assert issubclass(ControlUnavailable, RuntimeError)


# ----------------------------------------------------------------- RBAC
def test_reconciliation_control_endpoints_reject_anonymous_callers() -> None:
    """Every control endpoint sits behind the admin dependency.

    The database dependency is stubbed so the assertion is purely about
    authentication: no token must fail before any session is opened.
    """
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from app.api.deps import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: SimpleNamespace()
    try:
        client = TestClient(app)
        for method, path in (
            ("get", "/finance/provider/reconciliation/scheduler"),
            ("post", "/finance/provider/reconciliation/scheduler/pause"),
            ("post", "/finance/provider/reconciliation/scheduler/resume"),
            ("get", "/finance/provider/reconciliation/health"),
        ):
            response = client.request(method.upper(), path)
            assert response.status_code in {401, 503}, (path, response.status_code)
            assert response.status_code != 200
    finally:
        app.dependency_overrides.pop(get_db, None)
