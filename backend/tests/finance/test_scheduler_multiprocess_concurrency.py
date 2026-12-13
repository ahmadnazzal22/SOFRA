"""Multi-process proof for the scheduler advisory lock and SKIP LOCKED.

``test_scheduler_postgres_concurrency.py`` proves the behaviour between two
independent *connections* inside one interpreter. The scheduler's claims are
about separate deployment workers, so these tests drive the same code from
separate OS processes: ``scheduler_process_probe.py`` is started with
``sys.executable`` and spoken to over stdin/stdout.

Every process connects to the disposable cluster from
``tests.ephemeral_postgres`` (``sofra_test`` on a random loopback port, removed
when the session ends). No shared or production database is contacted, no
provider is called and no money row is written.

What is proven here, across process boundaries:

* the deployment advisory lock is exclusive between two real worker processes
  and is released explicitly when the holder asks to release it;
* a worker process killed abruptly (``SIGKILL``) releases the lock, so the next
  worker can sweep without waiting for a timeout;
* two worker processes sweeping concurrently never claim the same row, and the
  second does not block on the first;
* a crashed worker process leaves its claimed row uncommitted and available;
* two worker processes running the production ``run_once`` cannot sweep twice:
  the second reports ``skipped_overlap`` while the first holds the lock, and
  ``completed`` once the lock is free.
"""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.services.finance import reconciliation_scheduler as scheduler
from tests.ephemeral_postgres import EphemeralDatabase

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROBE = BACKEND_ROOT / "tests" / "finance" / "scheduler_process_probe.py"
WORK_TABLE = "scheduler_concurrency_probe_work"
PROBE_TIMEOUT = 40.0


class _Probe:
    """One real worker process, with bounded line reads and a hard stop."""

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.proc = subprocess.Popen(
            [sys.executable, str(PROBE), mode],
            cwd=str(BACKEND_ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._lines: queue.Queue[str] = queue.Queue()
        self._stderr: list[str] = []
        self._seen: list[str] = []
        threading.Thread(target=self._pump_stdout, daemon=True).start()
        threading.Thread(target=self._pump_stderr, daemon=True).start()

    def _pump_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self._lines.put(line.strip())

    def _pump_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr.append(line.strip())

    def expect(self, prefix: str, timeout: float = PROBE_TIMEOUT) -> str:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(
                    f"probe {self.mode} never printed {prefix!r}; "
                    f"stdout={self._seen} stderr={self._stderr}"
                )
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                continue
            self._seen.append(line)
            if line.startswith(prefix):
                return line

    def send(self, command: str) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()

    def wait(self, timeout: float = PROBE_TIMEOUT) -> int:
        return self.proc.wait(timeout=timeout)

    def kill(self) -> None:
        """Kill the process abruptly, as a crashed worker would be."""
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=PROBE_TIMEOUT)

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(timeout=PROBE_TIMEOUT)
            except subprocess.TimeoutExpired:  # pragma: no cover - defensive
                pass


@contextmanager
def _probe(mode: str) -> Iterator[_Probe]:
    probe = _Probe(mode)
    try:
        yield probe
    finally:
        probe.stop()


def _advisory_lock_count(engine: Engine, key: int) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(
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


def _wait_until_free(engine: Engine, key: int, timeout: float = 10.0) -> None:
    """PostgreSQL releases a dead backend's lock asynchronously; allow a moment."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _advisory_lock_count(engine, key) == 0:
            return
        time.sleep(0.05)
    raise AssertionError("the advisory lock was still held after the worker died")


def _lock_holders(engine: Engine, key: int) -> list[int]:
    with engine.connect() as connection:
        return [
            int(pid)
            for pid in connection.execute(
                text(
                    "SELECT pid FROM pg_locks WHERE locktype = 'advisory' "
                    "AND granted "
                    "AND ((classid::bigint << 32) | objid::bigint) = :key"
                ),
                {"key": key},
            ).scalars()
        ]


@pytest.fixture(autouse=True)
def _no_stray_locks(
    isolated_test_database: EphemeralDatabase, test_engine: Engine
) -> Iterator[None]:
    """A crashed probe must not leak its lock into the next test."""
    key = scheduler.ADVISORY_LOCK_KEY

    def _reset() -> None:
        for pid in _lock_holders(test_engine, key):
            admin = create_engine(
                isolated_test_database.admin_url, connect_args={"connect_timeout": 5}
            )
            try:
                with admin.connect() as connection:
                    connection.execute(
                        text("SELECT pg_terminate_backend(:pid)"), {"pid": pid}
                    )
                    connection.commit()
            finally:
                admin.dispose()
        test_engine.dispose()

    _reset()
    yield
    _reset()


@pytest.fixture()
def work_table(test_engine: Engine) -> Iterator[None]:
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
                f"INSERT INTO {WORK_TABLE} (id, status, claimed_by) "
                "VALUES (1, 'pending', NULL), (2, 'pending', NULL), "
                "(3, 'pending', NULL)"
            )
        )
    try:
        yield
    finally:
        with test_engine.begin() as connection:
            connection.execute(text(f"DROP TABLE IF EXISTS {WORK_TABLE}"))


def _rows(engine: Engine) -> list[tuple[int, str, str | None]]:
    with engine.connect() as connection:
        return [
            (int(row_id), str(status), claimed_by)
            for row_id, status, claimed_by in connection.execute(
                text(
                    f"SELECT id, status, claimed_by FROM {WORK_TABLE} ORDER BY id"
                )
            )
        ]


# ------------------------------------------------------------------- lock


def test_advisory_lock_is_exclusive_between_two_worker_processes(
    test_engine: Engine,
) -> None:
    key = scheduler.ADVISORY_LOCK_KEY
    with _probe("lock-hold") as holder:
        assert holder.expect("LOCKED") == "LOCKED"
        with _probe("lock-try") as contender:
            assert contender.expect("REFUSED") == "REFUSED"
            assert contender.wait() == 2

        holder.send("release")
        assert holder.expect("RELEASED") == "RELEASED"
        assert holder.wait() == 0

    with _probe("lock-try") as successor:
        assert successor.expect("LOCKED") == "LOCKED"
        assert successor.wait() == 0
    _wait_until_free(test_engine, key)


def test_killed_worker_process_releases_the_advisory_lock(
    test_engine: Engine,
) -> None:
    key = scheduler.ADVISORY_LOCK_KEY
    with _probe("lock-hold") as holder:
        assert holder.expect("LOCKED") == "LOCKED"
        holder.kill()

    _wait_until_free(test_engine, key)
    with _probe("lock-try") as successor:
        assert successor.expect("LOCKED") == "LOCKED"
        assert successor.wait() == 0


# ------------------------------------------------------------- skip locked


def test_two_worker_processes_never_claim_the_same_row(
    test_engine: Engine, work_table: None
) -> None:
    with _probe("claim-hold") as first:
        assert first.expect("CLAIMED") == "CLAIMED 1"
        started = time.monotonic()
        with _probe("claim-commit") as second:
            line = second.expect("CLAIMED")
            assert line == "CLAIMED 2", (
                f"second got {line!r}; first stdout={first._seen} "
                f"first stderr={first._stderr} first exit={first.proc.poll()}"
            )
            assert time.monotonic() - started < 10.0, "the second worker blocked"
            assert second.wait() == 0

        first.send("commit")
        assert first.expect("COMMITTED") == "COMMITTED"
        assert first.wait() == 0

    assert _rows(test_engine) == [
        (1, "pending", "process-worker"),
        (2, "pending", "process-worker"),
        (3, "pending", None),
    ]


def test_crashed_worker_process_leaves_its_row_claimable(
    test_engine: Engine, work_table: None
) -> None:
    with _probe("claim-hold") as crashed:
        assert crashed.expect("CLAIMED") == "CLAIMED 1"
        crashed.kill()

    with _probe("claim-commit") as successor:
        assert successor.expect("CLAIMED") == "CLAIMED 1"
        assert successor.wait() == 0

    assert _rows(test_engine)[0] == (1, "pending", "process-worker")


# --------------------------------------------------- duplicate run prevention


def test_duplicate_run_prevention_across_worker_processes(
    test_engine: Engine,
) -> None:
    """Two real worker processes cannot sweep the same deployment at once."""
    key = scheduler.ADVISORY_LOCK_KEY
    connection = test_engine.connect()
    session = Session(bind=connection, expire_on_commit=False)
    try:
        assert scheduler._acquire_advisory_lock(session) is True
        session.commit()
        with _probe("run-once") as blocked:
            assert blocked.expect("STATUS") == "STATUS skipped_overlap"
            assert blocked.wait() == 0
        # A pooled connection keeps its session lock, so unlock explicitly
        # before returning it to the pool (the documented behaviour that makes
        # run_once's ``finally`` release mandatory).
        session.scalar(
            text("SELECT pg_advisory_unlock(:key)"), {"key": key}
        )
        session.commit()
    finally:
        try:
            session.rollback()
        except Exception:  # pragma: no cover - defensive
            pass
        session.close()
        connection.close()

    _wait_until_free(test_engine, key)
    with _probe("run-once") as sweep:
        assert sweep.expect("STATUS") == "STATUS completed"
        assert sweep.wait() == 0
    _wait_until_free(test_engine, key)
