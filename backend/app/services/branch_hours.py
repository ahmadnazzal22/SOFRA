"""Branch opening-hours evaluation and orderability.

The weekly ``branch_opening_hours`` schedule, dated
``branch_opening_hour_exceptions`` and the operator's temporary closure are
resolved in the branch's own IANA timezone. ``zoneinfo`` applies the current
DST rules, so a schedule does not drift when the offset changes.

Priority (highest first):

1. an active temporary closure (``temporarily_closed_until`` in the future);
2. a dated exception for the branch's local date (closed, or one replacement
   interval);
3. active, ``confirmed`` weekly intervals; an interval whose ``closes_at`` is not
   after ``opens_at`` crosses midnight and is evaluated on both dates;
4. no confirmed schedule -> closed.

Item availability is intentionally **not** part of this module: a branch being
closed never mutates ``branch_items.is_available``. Orderability is a separate
decision computed by :func:`branch_accepts_orders`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Branch, BranchOpeningHour, BranchOpeningHourException


@dataclass(frozen=True)
class BranchOpenState:
    is_open: bool
    is_temporarily_closed: bool
    source: str
    local_time: datetime
    reason: str | None = None
    temporarily_closed_until: datetime | None = None


def resolve_timezone(timezone_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone_name)
    except (ValueError, ZoneInfoNotFoundError):
        # Schemas validate the name; this only protects legacy rows.
        return ZoneInfo("UTC")


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _covers_same_day(moment: time, opens_at: time, closes_at: time) -> bool:
    if closes_at <= opens_at:
        # Overnight interval: the post-midnight part belongs to the next date.
        return moment >= opens_at
    return opens_at <= moment < closes_at


def _covers_after_midnight(moment: time, opens_at: time, closes_at: time) -> bool:
    if closes_at > opens_at:
        return False
    return moment < closes_at


def _evaluate(
    branch: Branch,
    *,
    at_utc: datetime,
    weekly: list[BranchOpeningHour],
    exception: BranchOpeningHourException | None,
    local_date: date,
) -> BranchOpenState:
    local_time = at_utc.astimezone(resolve_timezone(branch.timezone_name))

    closed_until = branch.temporarily_closed_until
    if closed_until is not None:
        closed_until_utc = _as_utc(closed_until)
        if at_utc < closed_until_utc:
            return BranchOpenState(
                is_open=False,
                is_temporarily_closed=True,
                source="temporary_closure",
                local_time=local_time,
                reason=branch.temporary_closure_reason,
                temporarily_closed_until=closed_until_utc,
            )

    if exception is not None:
        if (
            exception.is_closed
            or exception.opens_at is None
            or exception.closes_at is None
        ):
            return BranchOpenState(
                is_open=False,
                is_temporarily_closed=False,
                source="exception",
                local_time=local_time,
                reason=exception.reason,
            )
        return BranchOpenState(
            is_open=_covers_same_day(
                local_time.time(), exception.opens_at, exception.closes_at
            ),
            is_temporarily_closed=False,
            source="exception",
            local_time=local_time,
            reason=exception.reason,
        )

    if not weekly:
        return BranchOpenState(
            is_open=False,
            is_temporarily_closed=False,
            source="no_schedule",
            local_time=local_time,
        )

    weekday = local_date.weekday()
    previous_weekday = (weekday - 1) % 7
    for interval in weekly:
        if interval.day_of_week == weekday and _covers_same_day(
            local_time.time(), interval.opens_at, interval.closes_at
        ):
            return BranchOpenState(
                is_open=True,
                is_temporarily_closed=False,
                source="weekly",
                local_time=local_time,
            )
        if interval.day_of_week == previous_weekday and _covers_after_midnight(
            local_time.time(), interval.opens_at, interval.closes_at
        ):
            return BranchOpenState(
                is_open=True,
                is_temporarily_closed=False,
                source="weekly",
                local_time=local_time,
            )

    return BranchOpenState(
        is_open=False,
        is_temporarily_closed=False,
        source="weekly",
        local_time=local_time,
    )


def evaluate_branch_open_state(
    session: Session, branch: Branch, *, at: datetime | None = None
) -> BranchOpenState:
    at_utc = _as_utc(at or datetime.now(timezone.utc))
    local_date = at_utc.astimezone(resolve_timezone(branch.timezone_name)).date()
    weekly = list(
        session.scalars(
            select(BranchOpeningHour).where(
                BranchOpeningHour.branch_id == branch.id,
                BranchOpeningHour.is_active.is_(True),
                BranchOpeningHour.verification_status == "confirmed",
            )
        )
    )
    exception = session.scalar(
        select(BranchOpeningHourException).where(
            BranchOpeningHourException.branch_id == branch.id,
            BranchOpeningHourException.exception_date == local_date,
        )
    )
    return _evaluate(
        branch,
        at_utc=at_utc,
        weekly=weekly,
        exception=exception,
        local_date=local_date,
    )


def evaluate_branch_open_states(
    session: Session, branches: list[Branch], *, at: datetime | None = None
) -> dict[uuid.UUID, BranchOpenState]:
    """Evaluate many branches in a fixed number of queries (no N+1)."""
    if not branches:
        return {}
    at_utc = _as_utc(at or datetime.now(timezone.utc))
    branch_ids = [branch.id for branch in branches]

    local_dates = {
        branch.id: at_utc.astimezone(resolve_timezone(branch.timezone_name)).date()
        for branch in branches
    }
    weekly_rows = session.scalars(
        select(BranchOpeningHour).where(
            BranchOpeningHour.branch_id.in_(branch_ids),
            BranchOpeningHour.is_active.is_(True),
            BranchOpeningHour.verification_status == "confirmed",
        )
    ).all()
    weekly: dict[uuid.UUID, list[BranchOpeningHour]] = {}
    for row in weekly_rows:
        weekly.setdefault(row.branch_id, []).append(row)

    exceptions = session.scalars(
        select(BranchOpeningHourException).where(
            BranchOpeningHourException.branch_id.in_(branch_ids),
            BranchOpeningHourException.exception_date.in_(set(local_dates.values())),
        )
    ).all()
    exception_by_key = {(row.branch_id, row.exception_date): row for row in exceptions}

    return {
        branch.id: _evaluate(
            branch,
            at_utc=at_utc,
            weekly=weekly.get(branch.id, []),
            exception=exception_by_key.get((branch.id, local_dates[branch.id])),
            local_date=local_dates[branch.id],
        )
        for branch in branches
    }


def branch_accepts_orders(branch: Branch, state: BranchOpenState) -> bool:
    """Whether the branch can accept an order *now*.

    Item availability is checked separately; this only answers the branch-level
    question. Test-fixture branches use their synthetic ``test_service_status``
    because their generated hours are deliberately unconfirmed proposals, but an
    operator temporary closure still blocks them.
    """
    if state.is_temporarily_closed:
        return False
    if branch.is_test_data:
        return branch.test_service_status == "open"
    return state.is_open
