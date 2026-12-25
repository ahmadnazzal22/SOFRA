"""Real PostgreSQL proof for the scheduler advisory lock and SKIP LOCKED claims.

Every test here runs against the disposable cluster provided by
``tests.ephemeral_postgres`` (an OS temporary directory on a random loopback
port, database ``sofra_test``, removed when the session ends). No shared
``sofra_dev`` / ``sofra_test`` instance and no production database is contacted.

What is proven, with two genuinely independent connections:

* the deployment-wide advisory lock (:data:`ADVISORY_LOCK_KEY`) is exclusive
  between sessions, is released explicitly, survives a commit (session scope),
  and disappears when the owning connection is closed or dropped;
* ``FOR UPDATE ... SKIP LOCKED`` lets a second worker skip a row that another
  worker already holds and claim a different row instead, without waiting;
* an uncommitted claim leaves no lost work: after a rollback or an abrupt
  connection loss the row is still ``pending`` and another worker can claim it;
* the *production* sweep statements (``reconcile_provider_pending_intents``,
  ``reconcile_provider_pending_refunds``, ``expire_stale_payment_intents``)
  really emit ``FOR UPDATE ... SKIP LOCKED`` on PostgreSQL.

The tests never start the scheduler thread, never raise the feature flag, never
contact PayTabs and never touch a money row.
"""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from typing import Any, Generator, Iterator

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from app.services.finance import reconciliation_scheduler as scheduler
from app.services.finance.service import FinanceService

WORK_TABLE = "scheduler_concurrency_probe_work"


def _advisory_lock_count(session: Session, key: int) -> int:
    """Count granted advisory locks for ``key`` in the current database.

    PostgreSQL stores a single ``bigint`` key as ``classid`` (high 32 bits) and
    ``objid`` (low 32 bits), so the key is reconstructed exactly instead of
    counting every advisory lock in the cluster.
    """
    return int(
        session.execute(
            text(
                "SELECT count(*) FROM pg_locks "
                "WHERE locktype = 'advisory' AND granted "
                "AND database = (SELECT oid FROM pg_database "
                "WHERE datname = current_database()) "
                "AND ((classid::bigint << 32) | objid::bigint) = :key"
            ),
            {"key": key},
        ).scalar_one()
    )


@contextmanager
def _worker(engine: Engine) -> Iterator[Session]:
    """An independent session on its own connection, always cleaned up."""
    connection = engine.connect()
    session = Session(bind=connection, expire_on_commit=False)
    try:
        yield session
    finally:
        try:
            session.rollback()
        except Exception:  # pragma: no cover - the connection may be gone
            pass
        try:
            session.close()
        except Exception:  # pragma: no cover - the connection may be gone
            pass
        try:
            connection.close()
        except Exception:  # pragma: no cover - the connection may be gone
            pass


def _terminate(admin_url: str, pid: int) -> bool:
    """Kill one backend from a separate privileged connection."""
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    admin_engine = create_engine(
        admin_url,
        connect_args={"connect_timeout": 5, "options": f"-c search_path={schema},public"},
    )
    try:
        with admin_engine.connect() as admin:
            terminated = admin.execute(
                text("SELECT pg_terminate_backend(:pid)"), {"pid": pid}
            ).scalar_one()
            admin.commit()
        return bool(terminated)
    finally:
        admin_engine.dispose()


def _lock_holders(session: Session, key: int) -> list[int]:
    return [
        int(pid)
        for pid in session.execute(
            text(
                "SELECT pid FROM pg_locks WHERE locktype = 'advisory' AND granted "
                "AND ((classid::bigint << 32) | objid::bigint) = :key"
            ),
            {"key": key},
        ).scalars()
    ]


@pytest.fixture(autouse=True)
# A stray session-level lock would leak into the next test because the pool
# keeps its backend alive. Reset deterministically by terminating holders and
# dropping the pool, so every test starts from a known state.
def _clean_advisory_lock(
    isolated_test_database: Any, test_engine: Engine
) -> Iterator[None]:
    def _reset() -> None:
        with _worker(test_engine) as probe:
            holders = _lock_holders(probe, scheduler.ADVISORY_LOCK_KEY)
        for pid in holders:
            _terminate(isolated_test_database.admin_url, pid)
        test_engine.dispose()

    _reset()
    yield
    _reset()


@pytest.fixture()
def work_table(test_engine: Engine) -> Iterator[None]:
    """A dedicated, isolated work table with three pending rows."""
    with test_engine.begin() as connection:
        connection.execute(text(f"DROP TABLE IF EXISTS {WORK_TABLE}"))
        connection.execute(
            text(
                f"CREATE TABLE {WORK_TABLE} ("
                "id integer PRIMARY KEY, "
                "status text NOT NULL DEFAULT 'pending', "
                "claimed_by text)"
            )
        )
        connection.execute(
            text(
                f"INSERT INTO {WORK_TABLE} (id, status, claimed_by) VALUES "
                "(1, 'pending', NULL), (2, 'pending', NULL), (3, 'pending', NULL)"
            )
        )
    try:
        yield
    finally:
        with test_engine.begin() as connection:
            connection.execute(text(f"DROP TABLE IF EXISTS {WORK_TABLE}"))


def _claim(session: Session, *, worker: str, limit: int = 1) -> list[int]:
    """Claim up to ``limit`` unlocked pending rows, exactly as the sweep does."""
    claimed = list(
        session.execute(
            text(
                f"SELECT id FROM {WORK_TABLE} "
                "WHERE status = 'pending' ORDER BY id "
                "LIMIT :limit FOR UPDATE SKIP LOCKED"
            ),
            {"limit": limit},
        ).scalars()
    )
    for row_id in claimed:
        session.execute(
            text(f"UPDATE {WORK_TABLE} SET claimed_by = :worker WHERE id = :id"),
            {"worker": worker, "id": row_id},
        )
    return claimed


def _release(session: Session) -> None:
    session.execute(
        text("SELECT pg_advisory_unlock(:key)"), {"key": scheduler.ADVISORY_LOCK_KEY}
    )
    session.commit()


def _rows(session: Session) -> list[tuple[int, str, str | None]]:
    return [
        (int(row[0]), str(row[1]), row[2])
        for row in session.execute(
            text(f"SELECT id, status, claimed_by FROM {WORK_TABLE} ORDER BY id")
        )
    ]


# --------------------------------------------------------------------- lock


def test_advisory_lock_is_exclusive_between_independent_connections(
    test_engine: Engine,
) -> None:
    """Worker B cannot take the lock while worker A holds it."""
    with _worker(test_engine) as worker_a, _worker(test_engine) as worker_b:
        assert scheduler._supports_advisory_lock(worker_a) is True
        assert scheduler._acquire_advisory_lock(worker_a) is True
        # Session scope: the lock must survive the end of A's transaction.
        worker_a.commit()

        assert _advisory_lock_count(worker_a, scheduler.ADVISORY_LOCK_KEY) == 1
        assert scheduler._acquire_advisory_lock(worker_b) is False
        assert _advisory_lock_count(worker_b, scheduler.ADVISORY_LOCK_KEY) == 1
        # A still owns it after B's failed attempt: B's try-lock did not wait
        # and did not grant.
        assert worker_a.execute(
            text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")
        ).scalar_one() >= 1

        # Production releases in run_once's finally; mirror it here.
        _release(worker_a)
        _release(worker_b)


def test_advisory_lock_becomes_available_after_explicit_release(
    test_engine: Engine,
) -> None:
    """After A releases, B's try-lock succeeds and the lock count stays one."""
    with _worker(test_engine) as worker_a, _worker(test_engine) as worker_b:
        assert scheduler._acquire_advisory_lock(worker_a) is True
        assert scheduler._acquire_advisory_lock(worker_b) is False

        worker_a.commit()
        worker_a.execute(
            text("SELECT pg_advisory_unlock(:key)"),
            {"key": scheduler.ADVISORY_LOCK_KEY},
        )
        worker_a.commit()
        assert _advisory_lock_count(worker_a, scheduler.ADVISORY_LOCK_KEY) == 0

        assert scheduler._acquire_advisory_lock(worker_b) is True
        assert _advisory_lock_count(worker_b, scheduler.ADVISORY_LOCK_KEY) == 1
        _release(worker_b)


@pytest.fixture
def pooled_engine(test_engine: Engine) -> Generator[Engine, None, None]:
    """A genuinely pooled engine: NullPool (the test default) would terminate
    the backend on close() and defeat this test's premise."""
    from sqlalchemy.pool import QueuePool

    engine = create_engine(str(test_engine.url), poolclass=QueuePool)
    try:
        yield engine
    finally:
        engine.dispose()


def test_pooled_connection_close_keeps_the_lock_until_explicit_unlock(
    pooled_engine: Engine,
) -> None:
    """Returning a connection to the pool does NOT release a session lock.

    This is why ``run_once`` unlocks explicitly in its ``finally``: a pooled
    ``Session.close()`` only returns the backend to the pool, and the backend
    keeps the session-scoped advisory lock. The lock is released by the explicit
    ``pg_advisory_unlock`` or by the backend actually terminating.
    """
    connection = pooled_engine.connect()
    worker_a = Session(bind=connection, expire_on_commit=False)
    assert scheduler._acquire_advisory_lock(worker_a) is True
    worker_a.commit()
    worker_a.close()
    connection.close()

    # A second worker must be a different backend. Reusing the pooled connection
    # would be the same PostgreSQL session, which can re-acquire its own
    # session-level lock; a separate pool guarantees a distinct backend.
    separate_pool = create_engine(str(pooled_engine.url), poolclass=QueuePool)
    try:
        connection_b = separate_pool.connect()
        worker_b = Session(bind=connection_b, expire_on_commit=False)
        try:
            # Still held by the pooled backend: no sweep could start.
            assert _advisory_lock_count(worker_b, scheduler.ADVISORY_LOCK_KEY) == 1
            assert scheduler._acquire_advisory_lock(worker_b) is False
        finally:
            worker_b.close()
            connection_b.close()
    finally:
        separate_pool.dispose()

    # The explicit release frees it, exactly as ``run_once`` does. It must run on
    # the backend that owns the lock, i.e. the pooled connection.
    with _worker(pooled_engine) as releaser:
        assert _advisory_lock_count(releaser, scheduler.ADVISORY_LOCK_KEY) == 1
        _release(releaser)
        assert _advisory_lock_count(releaser, scheduler.ADVISORY_LOCK_KEY) == 0
        assert scheduler._acquire_advisory_lock(releaser) is True
        _release(releaser)


def test_advisory_lock_is_released_when_the_connection_is_dropped(
    isolated_test_database: Any, test_engine: Engine
) -> None:
    """An abruptly terminated backend releases the lock; B then acquires it."""
    connection_a = test_engine.connect()
    worker_a = Session(bind=connection_a, expire_on_commit=False)
    worker_b: Session | None = None
    try:
        assert scheduler._acquire_advisory_lock(worker_a) is True
        worker_a.commit()
        pid = int(worker_a.execute(text("SELECT pg_backend_pid()")).scalar_one())

        worker_b = Session(bind=test_engine.connect(), expire_on_commit=False)
        assert scheduler._acquire_advisory_lock(worker_b) is False
        assert _advisory_lock_count(worker_b, scheduler.ADVISORY_LOCK_KEY) == 1

        # Abrupt connection loss, not a graceful close.
        assert _terminate(isolated_test_database.admin_url, pid) is True

        # The lock row is gone and B can take the lock. Backend termination
        # cleanup is asynchronous, so poll briefly instead of asserting at once.
        deadline = time.monotonic() + 10
        while (
            _advisory_lock_count(worker_b, scheduler.ADVISORY_LOCK_KEY) != 0
            and time.monotonic() < deadline
        ):
            time.sleep(0.1)
        assert _advisory_lock_count(worker_b, scheduler.ADVISORY_LOCK_KEY) == 0
        assert scheduler._acquire_advisory_lock(worker_b) is True
        assert _advisory_lock_count(worker_b, scheduler.ADVISORY_LOCK_KEY) == 1
    finally:
        for session in (worker_a, worker_b):
            if session is None:
                continue
            try:
                session.close()
            except Exception:  # pragma: no cover - A's backend is gone
                pass
        try:
            connection_a.close()
        except Exception:  # pragma: no cover - A's backend is gone
            pass


# --------------------------------------------------------------- skip locked


def test_two_workers_never_claim_the_same_row(
    test_engine: Engine, work_table: None
) -> None:
    """Overlapping claims are disjoint: A takes row 1, B takes row 2."""
    with _worker(test_engine) as worker_a, _worker(test_engine) as worker_b:
        first = _claim(worker_a, worker="worker-a")
        second = _claim(worker_b, worker="worker-b")

        assert first == [1]
        assert second == [2]
        assert set(first).isdisjoint(second)

        worker_a.commit()
        worker_b.commit()

    with _worker(test_engine) as check:
        rows = _rows(check)
    assert rows == [
        (1, "pending", "worker-a"),
        (2, "pending", "worker-b"),
        (3, "pending", None),
    ]


def test_second_worker_skips_the_locked_row_without_waiting(
    test_engine: Engine, work_table: None
) -> None:
    """B does not block on A's row: it skips it and claims the next one."""
    with _worker(test_engine) as worker_a, _worker(test_engine) as worker_b:
        assert _claim(worker_a, worker="worker-a") == [1]

        started = time.perf_counter()
        claimed = _claim(worker_b, worker="worker-b")
        elapsed = time.perf_counter() - started

        assert claimed == [2]
        # A blocking FOR UPDATE would have waited for A's transaction; SKIP
        # LOCKED returns immediately.
        assert elapsed < 2.0, f"second claim blocked for {elapsed:.2f}s"
        worker_a.commit()
        worker_b.commit()


def test_work_is_not_lost_after_a_worker_rollback(
    test_engine: Engine, work_table: None
) -> None:
    """A rolled-back claim leaves the row pending and claimable by another worker."""
    with _worker(test_engine) as worker_a:
        assert _claim(worker_a, worker="worker-a") == [1]
        # _worker rolls back on exit.
    with _worker(test_engine) as worker_b:
        assert _claim(worker_b, worker="worker-b") == [1]
        worker_b.commit()

    with _worker(test_engine) as check:
        rows = _rows(check)
    assert len(rows) == 3
    assert rows[0] == (1, "pending", "worker-b")
    assert [row[2] for row in rows] == ["worker-b", None, None]


def test_work_is_not_lost_after_a_worker_connection_is_dropped(
    isolated_test_database: Any, test_engine: Engine, work_table: None
) -> None:
    """An abrupt worker loss leaves the row intact and available."""
    connection_a = test_engine.connect()
    worker_a = Session(bind=connection_a, expire_on_commit=False)
    try:
        assert _claim(worker_a, worker="worker-a") == [1]
        pid = int(worker_a.execute(text("SELECT pg_backend_pid()")).scalar_one())

        assert _terminate(isolated_test_database.admin_url, pid) is True
        try:
            worker_a.rollback()
        except Exception:  # pragma: no cover - the backend is gone
            pass

        with _worker(test_engine) as worker_b:
            assert _claim(worker_b, worker="worker-b") == [1]
            worker_b.commit()

        with _worker(test_engine) as check:
            rows = _rows(check)
        assert len(rows) == 3
        assert rows[0] == (1, "pending", "worker-b")
        assert [row[2] for row in rows] == ["worker-b", None, None]
    finally:
        try:
            worker_a.close()
        except Exception:  # pragma: no cover - the backend is gone
            pass
        try:
            connection_a.close()
        except Exception:  # pragma: no cover - the backend is gone
            pass


# ------------------------------------------------- production sweep statements


def test_production_sweeps_emit_skip_locked_on_postgresql(test_engine: Engine) -> None:
    """The real service statements carry FOR UPDATE ... SKIP LOCKED on PostgreSQL.

    The tables are empty in the disposable cluster, so no provider call and no
    money write happens; the test only inspects the SQL the service emitted.
    """
    captured: list[str] = []

    def _capture(
        conn: Any,
        cursor: Any,
        statement: str,
        parameters: Any,
        context: Any,
        executemany: bool,
    ) -> None:
        if "finance_payment_intents" in statement or "finance_refunds" in statement:
            captured.append(statement)

    event.listen(test_engine, "before_cursor_execute", _capture)
    try:
        with Session(test_engine) as session:
            service = FinanceService(session, actor="concurrency.proof")
            payments = service.reconcile_provider_pending_intents(limit=5)
            refunds = service.reconcile_provider_pending_refunds(limit=5)
            expired = service.expire_stale_payment_intents(limit=5)
            session.rollback()
    finally:
        event.remove(test_engine, "before_cursor_execute", _capture)

    assert payments.attempted == ()
    assert refunds.attempted == ()
    assert expired.attempted == ()
    assert len(captured) == 3, f"expected three sweep queries, got {len(captured)}"
    for statement in captured:
        assert "FOR UPDATE" in statement.upper()
        assert "SKIP LOCKED" in statement.upper()
