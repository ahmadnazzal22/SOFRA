"""Standalone worker process used by the multi-process concurrency tests.

The scheduler's advisory-lock and ``SKIP LOCKED`` claims are deployment-wide
guarantees, so they must be proven across independent OS processes and not only
across connections inside one interpreter. This module is that other process:
pytest starts it with ``sys.executable`` and talks to it over stdin/stdout.

It is deliberately not named ``test_*`` so pytest never collects it. It never
contacts PayTabs, never writes a money row and only touches the disposable
cluster named by ``TEST_DATABASE_URL`` (it refuses any other database name).

Modes (first argument):

* ``lock-hold`` — take the scheduler advisory lock, print ``LOCKED``, then wait
  on stdin: ``release`` unlocks and prints ``RELEASED``; end of input leaves the
  lock to die with the process.
* ``lock-try`` — try the advisory lock once; print ``LOCKED`` (exit 0) or
  ``REFUSED`` (exit 2).
* ``claim-hold`` — claim one pending row with ``FOR UPDATE SKIP LOCKED``, print
  ``CLAIMED <id>``, then wait on stdin: ``commit`` commits and prints
  ``COMMITTED``; ``rollback`` rolls back and prints ``ROLLED_BACK``.
* ``claim-commit`` — claim one row, commit it, print ``CLAIMED <id>``, exit 0.
* ``run-once`` — call the production ``run_once`` with an explicit enabled
  settings object; print ``STATUS <status>`` and exit 0.

Exit codes: ``0`` the mode's happy path, ``2`` refused (lock held / not the
disposable database), ``1`` an unexpected error.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

if __package__ in (None, ""):  # run as a script, not as a module
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.services.finance import reconciliation_scheduler as scheduler  # noqa: E402

WORK_TABLE = "scheduler_concurrency_probe_work"
EXPECTED_DATABASE = "sofra_test"
CLAIMANT = "process-worker"


def _engine():
    url = (os.getenv("TEST_DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("TEST_DATABASE_URL is not set")
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    engine = create_engine(
        url,
        connect_args={"connect_timeout": 5, "options": f"-c search_path={schema},public"},
    )
    with engine.connect() as connection:
        name = connection.scalar(text("SELECT current_database()"))
    if name != EXPECTED_DATABASE:
        engine.dispose()
        raise SystemExit(f"refusing to run against database {name!r}")
    return engine


def _say(line: str) -> None:
    print(line, flush=True)


def _wait_for_stdin() -> str:
    for raw in sys.stdin:
        command = raw.strip().lower()
        if command:
            return command
    return ""


def _lock_hold(engine) -> int:
    with Session(engine, expire_on_commit=False) as session:
        if not scheduler._acquire_advisory_lock(session):
            _say("REFUSED")
            return 2
        _say("LOCKED")
        command = _wait_for_stdin()
        if command == "release":
            session.scalar(
                text("SELECT pg_advisory_unlock(:key)"),
                {"key": scheduler.ADVISORY_LOCK_KEY},
            )
            session.commit()
            _say("RELEASED")
            return 0
        # No explicit release: the process ends and PostgreSQL drops the lock.
        _say("ABANDONED")
        return 0


def _lock_try(engine) -> int:
    with Session(engine, expire_on_commit=False) as session:
        if scheduler._acquire_advisory_lock(session):
            _say("LOCKED")
            session.scalar(
                text("SELECT pg_advisory_unlock(:key)"),
                {"key": scheduler.ADVISORY_LOCK_KEY},
            )
            session.commit()
            return 0
        _say("REFUSED")
        return 2


def _claim(session: Session) -> int | None:
    claimed = session.execute(
        text(
            f"SELECT id FROM {WORK_TABLE} "
            "WHERE claimed_by IS NULL "
            "ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1"
        )
    ).scalar()
    if claimed is None:
        return None
    session.execute(
        text(f"UPDATE {WORK_TABLE} SET claimed_by = :who WHERE id = :id"),
        {"who": CLAIMANT, "id": int(claimed)},
    )
    return int(claimed)


def _claim_hold(engine) -> int:
    with Session(engine, expire_on_commit=False) as session:
        claimed = _claim(session)
        if claimed is None:
            _say("EMPTY")
            return 1
        _say(f"CLAIMED {claimed}")
        command = _wait_for_stdin()
        if command == "commit":
            session.commit()
            _say("COMMITTED")
            return 0
        if command == "rollback":
            session.rollback()
            _say("ROLLED_BACK")
            return 0
        _say("ABANDONED")
        return 0


def _claim_commit(engine) -> int:
    with Session(engine, expire_on_commit=False) as session:
        claimed = _claim(session)
        if claimed is None:
            _say("EMPTY")
            return 1
        session.commit()
        _say(f"CLAIMED {claimed}")
        return 0


def _run_once(engine) -> int:
    settings = scheduler.SchedulerSettings(
        enabled=True,
        interval_seconds=30.0,
        batch_limit=5,
        max_rows_per_run=10,
        max_runtime_seconds=10.0,
        backoff_base_seconds=1.0,
        backoff_cap_seconds=2.0,
    )
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    report = scheduler.run_once(settings=settings, session_factory=factory)
    _say(f"STATUS {report.status}")
    return 0


MODES = {
    "lock-hold": _lock_hold,
    "lock-try": _lock_try,
    "claim-hold": _claim_hold,
    "claim-commit": _claim_commit,
    "run-once": _run_once,
}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in MODES:
        print(f"usage: {argv[0]} {{{'|'.join(MODES)}}}", file=sys.stderr)
        return 2
    engine = _engine()
    try:
        return MODES[argv[1]](engine)
    except Exception as exc:  # class name only; no connection string in output
        print(f"ERROR {type(exc).__name__}", file=sys.stderr, flush=True)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
