from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "simulate_courier_route.py"
_spec = importlib.util.spec_from_file_location("courier_sim", SCRIPT)
sim = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
# dataclasses resolves string annotations through sys.modules; register first.
sys.modules[_spec.name] = sim
_spec.loader.exec_module(sim)


def test_route_geometry_matches_known_distance() -> None:
    start = sim.Point(32.0728, 36.0880)
    end = sim.Point(32.0828, 36.0880)  # ~1.112 km north
    points = sim.build_route(start, end, 11)
    assert points[0] == start
    assert points[-1] == end
    assert len(points) == 11
    distance = sim.route_distance_m(points)
    assert 1000 <= distance <= 1200


def test_schedule_simulates_gps_loss_and_recovery() -> None:
    points = sim.build_route(
        sim.Point(32.0728, 36.0880), sim.Point(32.0828, 36.0880), 10
    )
    started = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
    pings = sim.schedule(points, started_at=started, dropout=(4, 3))
    indexes = [ping.index for ping in pings]
    assert indexes == [0, 1, 2, 3, 7, 8, 9]
    # Timestamps stay monotonic across the outage, so recovery is accepted.
    assert [ping.recorded_at for ping in pings] == sorted(
        ping.recorded_at for ping in pings
    )
    assert pings[0].recorded_at == started


def test_gpx_is_well_formed() -> None:
    points = sim.build_route(
        sim.Point(32.0728, 36.0880), sim.Point(32.0758, 36.0890), 3
    )
    gpx = sim.to_gpx(points)
    assert gpx.startswith('<?xml version="1.0"')
    assert gpx.count("<trkpt") == 3
    assert 'lat="32.0728000"' in gpx
    assert gpx.rstrip().endswith("</gpx>")


def test_player_posts_monotonic_fixes_and_reads_server_distance() -> None:
    points = sim.build_route(
        sim.Point(32.0728, 36.0880), sim.Point(32.0778, 36.0880), 6
    )
    started = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
    pings = sim.schedule(points, started_at=started, interval_seconds=30)
    sent: list[dict] = []
    cumulative = 0

    def fake_poster(base_url, path, token, payload):
        nonlocal cumulative
        assert path.endswith("/delivery/location")
        assert token == "courier-token"
        sent.append(payload)
        cumulative += 111
        return 200, {
            "order_status": "out_for_delivery",
            "cumulative_distance_m": cumulative,
        }

    result = sim.play(
        pings,
        base_url="http://127.0.0.1:8000",
        order_id="order-1",
        token="courier-token",
        poster=fake_poster,
    )
    assert result.sent == 6
    assert result.server_cumulative_m == 666
    timestamps = [payload["recorded_at"] for payload in sent]
    assert timestamps == sorted(timestamps)
    assert all("accuracy_m" in payload for payload in sent)


def test_player_fails_loudly_when_the_server_rejects_a_fix() -> None:
    points = sim.build_route(
        sim.Point(32.0728, 36.0880), sim.Point(32.0738, 36.0880), 2
    )
    pings = sim.schedule(points, started_at=datetime.now(timezone.utc))

    def rejecting_poster(base_url, path, token, payload):
        return 409, {"detail": "This location is older than the last recorded fix."}

    with pytest.raises(RuntimeError, match="409"):
        sim.play(
            pings,
            base_url="http://127.0.0.1:8000",
            order_id="order-1",
            token="t",
            poster=rejecting_poster,
        )


def test_cli_refuses_to_run_without_test_confirmation() -> None:
    assert sim.main(["--order-id", "o", "--token", "t"]) == 2


def test_cli_dry_run_prints_the_route(capsys) -> None:
    assert sim.main(["--dry-run", "--steps", "4"]) == 0
    out = capsys.readouterr().out
    assert "fixes to send: 4" in out
