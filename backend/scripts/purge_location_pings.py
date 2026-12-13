"""Purge GPS breadcrumbs older than their retention window.

Why this exists
---------------
Every accepted fix is stored forever in ``order_location_pings``: a precise
trace of the courier and, by proximity, of the customer's address. Nothing
reads a ping after the delivery is finished (``GET /orders/{id}/delivery``
returns at most the last 100), so old rows are pure privacy and disk cost.

Policy
------
A ping is kept for ``LOCATION_PING_RETENTION_DAYS`` after the server *received*
it (``received_at``), not after it claims to have been recorded. The window is
a product/privacy decision for the owner: this script only enforces a value it
is given, and it is a dry run unless ``--apply`` is passed.

Safety
------
* Only ``order_location_pings`` is touched. Orders, deliveries, events and the
  cumulative distance stored on the delivery row are untouched, so historical
  delivery figures stay correct after a purge.
* Deletion is batched (``--batch-size``) and ordered oldest-first. Each batch is
  committed on its own, so the CLI never holds one long transaction over a large
  backlog and an interrupted run can simply be repeated.
* ``--apply`` is refused unless ``--confirm-database <name>`` names the database
  actually connected to, so a mistyped command cannot purge a shared or
  production database by accident. Protected databases are always refused.
* A batch that reports ids but deletes zero rows aborts the run instead of
  looping forever.
* Nothing here schedules itself. Wiring it to cron/systemd is an operational
  change and needs the owner's approval.

Examples
    # Report what a 90-day window would delete (no confirmation needed)
    python -m scripts.purge_location_pings --retention-days 90

    # Delete it (test/staging first): name the database explicitly
    python -m scripts.purge_location_pings --retention-days 90 --apply \
        --confirm-database sofra_test
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

if __package__ in {None, ""}:
    # `python scripts/purge_location_pings.py` (the form operators copy) must
    # import the app package the same way `python -m scripts...` does.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.session import create_database_engine  # noqa: E402
from app.models.delivery import OrderLocationPing  # noqa: E402

DEFAULT_RETENTION_DAYS = 90
DEFAULT_BATCH_SIZE = 1_000

# Never purge these, whatever the operator types: server maintenance databases
# and the templates every new cluster is cloned from.
PROTECTED_DATABASES = frozenset({"postgres", "template0", "template1"})


@dataclass(frozen=True)
class PurgePlan:
    retention_days: int
    cutoff: str
    expired_pings: int
    expired_orders: int
    oldest_received_at: str | None
    newest_expired_at: str | None
    batch_size: int
    applied: bool = False
    deleted_pings: int = 0

    def as_dict(self) -> dict:
        return asdict(self)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(timezone.utc).isoformat()


def plan_purge(
    session: Session, *, retention_days: int, batch_size: int = DEFAULT_BATCH_SIZE
) -> PurgePlan:
    """Describe what a purge would remove. Reads only; never deletes."""
    if retention_days < 0:
        raise ValueError("retention_days must not be negative")
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    expired = OrderLocationPing.received_at < cutoff
    total, orders = session.execute(
        select(
            func.count(OrderLocationPing.id),
            func.count(func.distinct(OrderLocationPing.order_id)),
        ).where(expired)
    ).one()
    oldest, newest = session.execute(
        select(
            func.min(OrderLocationPing.received_at),
            func.max(OrderLocationPing.received_at),
        ).where(expired)
    ).one()
    return PurgePlan(
        retention_days=retention_days,
        cutoff=_iso(cutoff) or "",
        expired_pings=int(total or 0),
        expired_orders=int(orders or 0),
        oldest_received_at=_iso(oldest),
        newest_expired_at=_iso(newest),
        batch_size=batch_size,
    )


def check_environment(database_name: str, confirm: str | None) -> None:
    """Refuse to purge unless the operator named the connected database.

    ``confirm`` must equal the database the session is actually connected to,
    so a copy-pasted command cannot delete rows in a different environment.
    Dry runs never need a confirmation.
    """
    if database_name in PROTECTED_DATABASES:
        raise RuntimeError(
            f"Refusing to purge {database_name!r}: protected maintenance database."
        )
    if confirm != database_name:
        raise RuntimeError(
            "Refusing to purge: pass --confirm-database "
            f"{database_name!r} to confirm this is the intended environment."
        )


def connected_database(session: Session) -> str:
    """Name of the database this session is connected to."""
    return str(session.scalar(text("SELECT current_database()")))


def purge_expired(
    session: Session,
    *,
    retention_days: int,
    batch_size: int = DEFAULT_BATCH_SIZE,
    apply: bool = False,
    commit_each_batch: bool = False,
) -> PurgePlan:
    """Plan the purge and, when ``apply`` is true, delete the expired rows.

    By default the caller owns the transaction: this function flushes but never
    commits, so a test can roll back. The CLI passes ``commit_each_batch`` so a
    long purge is resumable instead of one transaction.
    """
    plan = plan_purge(session, retention_days=retention_days, batch_size=batch_size)
    if not apply or plan.expired_pings == 0:
        return plan

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    deleted = 0
    while True:
        ids = session.scalars(
            select(OrderLocationPing.id)
            .where(OrderLocationPing.received_at < cutoff)
            .order_by(OrderLocationPing.received_at)
            .limit(batch_size)
        ).all()
        if not ids:
            break
        result = session.execute(
            delete(OrderLocationPing).where(OrderLocationPing.id.in_(ids))
        )
        removed = int(result.rowcount or 0)
        if removed <= 0:
            # Selected rows but deleted none: something else removed them (or a
            # policy blocked the delete). Stop rather than loop forever.
            raise RuntimeError(
                "Refusing to continue: batch selected "
                f"{len(ids)} ping(s) but deleted none."
            )
        session.flush()
        if commit_each_batch:
            session.commit()
        deleted += removed
    return PurgePlan(**{**plan.as_dict(), "applied": True, "deleted_pings": deleted})


def open_session() -> tuple[object, Session]:
    """Return (engine, session); the engine is kept so the caller can dispose it."""
    engine = create_database_engine()
    return engine, Session(engine)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Purge courier GPS pings past their retention window "
        "(dry run by default)."
    )
    parser.add_argument(
        "--retention-days",
        type=int,
        default=_env_int("LOCATION_PING_RETENTION_DAYS", DEFAULT_RETENTION_DAYS),
        help="Keep pings received within this many days (env "
        "LOCATION_PING_RETENTION_DAYS).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=_env_int("LOCATION_PING_PURGE_BATCH", DEFAULT_BATCH_SIZE),
        help="Rows deleted per statement.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete (default: report only).",
    )
    parser.add_argument("--json", action="store_true", help="Machine-readable output.")
    parser.add_argument(
        "--confirm-database",
        default=None,
        help="Required with --apply: the exact database name to purge.",
    )
    args = parser.parse_args(argv)

    if args.retention_days < 0:
        parser.error("--retention-days must not be negative")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.apply and not args.confirm_database:
        # Checked before connecting, so a bare --apply never reaches a database.
        parser.error("--apply requires --confirm-database <database-name>")

    engine, session = open_session()
    try:
        if args.apply:
            check_environment(connected_database(session), args.confirm_database)
        plan = purge_expired(
            session,
            retention_days=args.retention_days,
            batch_size=args.batch_size,
            apply=args.apply,
            commit_each_batch=True,
        )
        if not plan.applied:
            session.rollback()
    finally:
        session.close()
        engine.dispose()

    if args.json:
        print(json.dumps(plan.as_dict(), ensure_ascii=False, indent=2))
    else:
        verb = "Deleted" if plan.applied else "Would delete"
        print(
            f"{verb} {plan.deleted_pings if plan.applied else plan.expired_pings}"
            f" pings from {plan.expired_orders} deliveries older than"
            f" {plan.retention_days} days (cutoff {plan.cutoff})."
        )
        if plan.oldest_received_at:
            print(f"Oldest expired fix: {plan.oldest_received_at}")
    return 0


if __name__ == "__main__":  # pragma: no cover - thin CLI wrapper
    sys.exit(main())
