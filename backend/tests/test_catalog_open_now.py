from __future__ import annotations

from datetime import datetime, time, timezone
from types import SimpleNamespace

from app.api.routes.catalog import _branch_is_open_now, _within_interval
from app.services import assistant_tools


def _test_branch(status: str) -> SimpleNamespace:
    return SimpleNamespace(is_test_data=True, test_service_status=status)


def _hour(
    day: int,
    opens: str,
    closes: str,
    *,
    active: bool = True,
    confirmed: bool = True,
) -> SimpleNamespace:
    return SimpleNamespace(
        day_of_week=day,
        opens_at=time.fromisoformat(opens),
        closes_at=time.fromisoformat(closes),
        is_active=active,
        verification_status="confirmed" if confirmed else "proposed",
    )


def _real_branch(
    hours: list[SimpleNamespace], timezone_name: str = "Asia/Amman"
) -> SimpleNamespace:
    return SimpleNamespace(
        is_test_data=False,
        timezone_name=timezone_name,
        opening_hours=list(hours),
    )


# 2026-01-05 is a Monday; Asia/Amman is UTC+3.
_MONDAY_NOON_UTC = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
_MONDAY_20H_UTC = datetime(2026, 1, 5, 17, 0, tzinfo=timezone.utc)
_MONDAY_2300_UTC = datetime(2026, 1, 5, 20, 0, tzinfo=timezone.utc)


def test_test_fixture_branches_use_service_status() -> None:
    assert _branch_is_open_now(_test_branch("open")) is True
    assert _branch_is_open_now(_test_branch("closed")) is False
    assert _branch_is_open_now(_test_branch("unavailable")) is False
    assert _branch_is_open_now(_test_branch("unknown")) is False


def test_real_branch_open_within_confirmed_hours() -> None:
    branch = _real_branch([_hour(0, "10:00", "22:00")])
    assert _branch_is_open_now(branch, now=_MONDAY_NOON_UTC) is True


def test_real_branch_closed_outside_hours() -> None:
    branch = _real_branch([_hour(0, "10:00", "22:00")])
    assert _branch_is_open_now(branch, now=_MONDAY_2300_UTC) is False


def test_real_branch_hours_on_another_day_do_not_match() -> None:
    branch = _real_branch([_hour(2, "10:00", "22:00")])
    assert _branch_is_open_now(branch, now=_MONDAY_NOON_UTC) is False


def test_real_branch_overnight_interval_wraps_midnight() -> None:
    branch = _real_branch([_hour(0, "18:00", "02:00")])
    assert _branch_is_open_now(branch, now=_MONDAY_20H_UTC) is True
    # 03:00 Amman on the following day is outside the wrapped interval.
    assert _branch_is_open_now(
        branch, now=datetime(2026, 1, 6, 0, 0, tzinfo=timezone.utc)
    ) is False


def test_real_branch_requires_confirmed_active_hours() -> None:
    assert _branch_is_open_now(
        _real_branch([_hour(0, "10:00", "22:00", confirmed=False)]),
        now=_MONDAY_NOON_UTC,
    ) is False
    assert _branch_is_open_now(
        _real_branch([_hour(0, "10:00", "22:00", active=False)]),
        now=_MONDAY_NOON_UTC,
    ) is False


def test_real_branch_without_usable_hours_is_never_open() -> None:
    assert _branch_is_open_now(_real_branch([]), now=_MONDAY_NOON_UTC) is False


def test_invalid_timezone_is_never_open() -> None:
    branch = _real_branch([_hour(0, "10:00", "22:00")], timezone_name="Not/AZone")
    assert _branch_is_open_now(branch, now=_MONDAY_NOON_UTC) is False


def test_within_interval_handles_same_day_and_overnight() -> None:
    assert _within_interval(time(12, 0), time(10, 0), time(22, 0)) is True
    assert _within_interval(time(23, 0), time(10, 0), time(22, 0)) is False
    assert _within_interval(time(23, 0), time(18, 0), time(2, 0)) is True
    assert _within_interval(time(1, 0), time(18, 0), time(2, 0)) is True
    assert _within_interval(time(3, 0), time(18, 0), time(2, 0)) is False


def test_search_restaurants_forwards_open_now(monkeypatch) -> None:
    captured: dict = {}

    def fake_list_public_branches(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(
        assistant_tools, "list_public_branches", fake_list_public_branches
    )

    result = assistant_tools.execute_tool(
        object(), "search_restaurants", {"open_now": True}, None
    )

    assert captured["open_now"] is True
    assert result.results == []


def test_search_restaurants_defaults_to_all_branches(monkeypatch) -> None:
    captured: dict = {}

    def fake_list_public_branches(**kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(
        assistant_tools, "list_public_branches", fake_list_public_branches
    )

    assistant_tools.execute_tool(object(), "search_restaurants", {}, None)

    assert captured["open_now"] is False
