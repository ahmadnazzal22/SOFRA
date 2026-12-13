"""The live checklist must name every blocker without touching any state."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_delivery_live_readiness as readiness  # noqa: E402


def _facts(**overrides):
    base = readiness.ReadinessFacts(
        gate_mode="live",
        database_name="sofra_prod",
        database_revision="h20261125int",
        script_head="h20261125int",
        test_only_constraint=False,
        missing_tables=(),
        test_orders=0,
        expired_pings=0,
        address_tolerance_m=150,
        gps_authorities=1,
    )
    return replace(base, **overrides)


def _blockers(checks):
    return [check for check in checks if check.status == readiness.BLOCKER]


def test_a_fully_prepared_environment_has_no_blockers() -> None:
    checks = readiness.evaluate(_facts())

    assert _blockers(checks) == []
    assert readiness.exit_code(checks) == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"gate_mode": "test"},
        {"gate_mode": "disabled"},
        {"database_revision": "g20261124scope"},
        {"database_revision": None},
        {"test_only_constraint": True},
        {"missing_tables": ("order_location_pings",)},
        {"test_orders": 3},
        {"address_tolerance_m": None},
        {"address_tolerance_m": 0},
        {"gps_authorities": 0},
    ],
)
def test_each_unmet_precondition_blocks_the_launch(overrides) -> None:
    checks = readiness.evaluate(_facts(**overrides))

    blockers = _blockers(checks)
    assert len(blockers) == 1, blockers
    assert readiness.exit_code(checks) == 1


def test_the_retention_backlog_is_reported_but_never_a_blocker() -> None:
    checks = readiness.evaluate(_facts(expired_pings=500))

    assert _blockers(checks) == []
    retention = [check for check in checks if check.name == "retention"]
    assert retention and retention[0].status == readiness.INFO
    assert "500" in retention[0].detail


def test_the_retention_window_follows_the_cleanup_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCATION_PING_RETENTION_DAYS", "30")
    assert readiness.retention_days() == 30

    monkeypatch.setenv("LOCATION_PING_RETENTION_DAYS", "not-a-number")
    assert readiness.retention_days() == 90

    monkeypatch.delenv("LOCATION_PING_RETENTION_DAYS")
    assert readiness.retention_days() == 90


def test_the_checklist_covers_every_precondition_it_claims() -> None:
    names = {check.name for check in readiness.evaluate(_facts())}

    assert names == {
        "gate",
        "schema",
        "test_only_orders",
        "tables",
        "address_tolerance",
        "gps_authority",
        "test_data",
        "retention",
    }
