"""Simulate a courier driving a route against the SOFRA tracking API.

This is the software half of GPS testing: it produces realistic fixes (constant
speed, optional signal-loss windows) and posts them to the real endpoints
``POST /orders/{id}/delivery/pickup`` and ``POST /orders/{id}/delivery/location``.
The server computes segment and cumulative distance, so the harness verifies
the same numbers the customer would see.

It is **not** a GPS accuracy test: it proves the pipeline (payload -> API ->
distance -> tracking read), not the hardware. Real accuracy, permission prompts
and background behaviour still need a device or emulator with a location
provider (see the report for the emulator commands).

Safety: the script refuses to run without ``--confirm-test-environment`` and
only targets a loopback backend by default.

Examples:
    # Preview the route and the expected geometry without any network call
    python scripts/simulate_courier_route.py --dry-run

    # Drive a real test order (test environment only)
    python scripts/simulate_courier_route.py \
        --base-url http://127.0.0.1:8000 \
        --order-id <uuid> --token <courier-access-token> \
        --confirm-test-environment \
        --start 32.0728 36.0880 --end 32.0828 36.0880 --steps 12 \
        --dropout 5:3
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable

EARTH_RADIUS_M = 6_371_008.8


@dataclass(frozen=True)
class Point:
    latitude: float
    longitude: float


@dataclass(frozen=True)
class Ping:
    point: Point
    recorded_at: datetime
    index: int


def haversine_m(a: Point, b: Point) -> float:
    lat1, lon1, lat2, lon2 = map(
        math.radians, (a.latitude, a.longitude, b.latitude, b.longitude)
    )
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def build_route(start: Point, end: Point, steps: int) -> list[Point]:
    if steps < 2:
        raise ValueError("A route needs at least two points.")
    return [
        Point(
            start.latitude + (end.latitude - start.latitude) * i / (steps - 1),
            start.longitude + (end.longitude - start.longitude) * i / (steps - 1),
        )
        for i in range(steps)
    ]


def route_distance_m(points: Iterable[Point]) -> float:
    ordered = list(points)
    return sum(haversine_m(a, b) for a, b in zip(ordered, ordered[1:]))


def schedule(
    points: list[Point],
    *,
    started_at: datetime,
    interval_seconds: float = 15.0,
    dropout: tuple[int, int] | None = None,
) -> list[Ping]:
    """Return the fixes to send, skipping a signal-loss window.

    ``dropout=(start_index, count)`` simulates losing GPS for ``count`` fixes and
    then recovering; the caller must still send increasing timestamps.
    """
    skip: set[int] = set()
    if dropout is not None:
        start, count = dropout
        skip = set(range(start, min(start + count, len(points))))
    return [
        Ping(
            point=point,
            recorded_at=started_at + timedelta(seconds=interval_seconds * index),
            index=index,
        )
        for index, point in enumerate(points)
        if index not in skip
    ]


def to_gpx(points: list[Point], *, name: str = "SOFRA courier route") -> str:
    """GPX 1.1 track, consumable by Android Studio/iOS Simulator location replay."""
    trkpts = "\n".join(
        f'      <trkpt lat="{p.latitude:.7f}" lon="{p.longitude:.7f}"></trkpt>'
        for p in points
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="SOFRA simulator" '
        'xmlns="http://www.topografix.com/GPX/1/1">\n'
        f"  <trk>\n    <name>{name}</name>\n    <trkseg>\n"
        f"{trkpts}\n"
        "    </trkseg>\n  </trk>\n</gpx>\n"
    )


def post_json(
    base_url: str, path: str, token: str, payload: dict, timeout: float = 10.0
) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=data,
        method="POST",
        headers={
            "content-type": "application/json",
            "accept": "application/json",
            "authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"detail": body}
        return error.code, parsed


@dataclass
class PlayResult:
    sent: int
    skipped: int
    server_cumulative_m: int
    expected_geometry_m: float
    last_status: str


def play(
    pings: list[Ping],
    *,
    base_url: str,
    order_id: str,
    token: str,
    poster: Callable[[str, str, str, dict], tuple[int, dict]] = post_json,
    interval_seconds: float = 0.0,
    sleep: Callable[[float], None] = time.sleep,
) -> PlayResult:
    sent = 0
    cumulative = 0
    status = "unknown"
    for ping in pings:
        payload = {
            "latitude": ping.point.latitude,
            "longitude": ping.point.longitude,
            "accuracy_m": 5,
            "recorded_at": ping.recorded_at.isoformat(),
        }
        code, body = poster(
            base_url, f"/orders/{order_id}/delivery/location", token, payload
        )
        if code != 200:
            raise RuntimeError(f"location rejected ({code}): {body}")
        sent += 1
        cumulative = int(body.get("cumulative_distance_m", cumulative))
        status = str(body.get("order_status", status))
        if interval_seconds:
            sleep(interval_seconds)
    expected = route_distance_m(p.point for p in pings)
    return PlayResult(
        sent=sent,
        skipped=0,
        server_cumulative_m=cumulative,
        expected_geometry_m=expected,
        last_status=status,
    )


def _parse_dropout(value: str) -> tuple[int, int]:
    try:
        start, count = value.split(":", 1)
        return int(start), int(count)
    except ValueError as exc:  # pragma: no cover - argparse guard
        raise argparse.ArgumentTypeError("dropout must be '<index>:<count>'") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--order-id")
    parser.add_argument("--token")
    parser.add_argument("--start", nargs=2, type=float, default=[32.0728, 36.0880])
    parser.add_argument("--end", nargs=2, type=float, default=[32.0828, 36.0880])
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--interval-seconds", type=float, default=0.0)
    parser.add_argument("--dropout", type=_parse_dropout, default=None)
    parser.add_argument("--pickup-first", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--gpx-out")
    parser.add_argument(
        "--confirm-test-environment",
        action="store_true",
        help="Required: the target must be the disposable test environment.",
    )
    args = parser.parse_args(argv)

    start = Point(*args.start)
    end = Point(*args.end)
    points = build_route(start, end, args.steps)
    pings = schedule(
        points,
        started_at=datetime.now(timezone.utc),
        interval_seconds=max(args.interval_seconds, 15.0),
        dropout=args.dropout,
    )
    skipped = args.steps - len(pings)

    if args.gpx_out:
        Path(args.gpx_out).write_text(to_gpx(points), encoding="utf-8")
        print(f"GPX written to {args.gpx_out}")

    print(f"route: {args.steps} points, {route_distance_m(points):.1f} m")
    print(f"fixes to send: {len(pings)} (skipped for signal loss: {skipped})")
    if args.dry_run:
        for ping in pings:
            print(
                f"  {ping.index:02d} {ping.point.latitude:.7f},"
                f"{ping.point.longitude:.7f} @ {ping.recorded_at.isoformat()}"
            )
        return 0

    if not args.confirm_test_environment:
        print(
            "Refusing to run: pass --confirm-test-environment. This harness must "
            "only target the disposable test environment.",
            file=sys.stderr,
        )
        return 2
    if not args.order_id or not args.token:
        print("--order-id and --token are required.", file=sys.stderr)
        return 2
    if not (
        args.base_url.startswith("http://127.0.0.1")
        or args.base_url.startswith("http://localhost")
    ):
        print("Refusing a non-loopback base URL.", file=sys.stderr)
        return 2

    if args.pickup_first:
        code, body = post_json(
            args.base_url,
            f"/orders/{args.order_id}/delivery/pickup",
            args.token,
            {},
        )
        if code != 200:
            print(f"pickup failed ({code}): {body}", file=sys.stderr)
            return 1

    result = play(
        pings,
        base_url=args.base_url,
        order_id=args.order_id,
        token=args.token,
        interval_seconds=args.interval_seconds,
    )
    print(
        json.dumps(
            {
                "sent": result.sent,
                "server_cumulative_m": result.server_cumulative_m,
                "expected_geometry_m": round(result.expected_geometry_m, 1),
                "last_status": result.last_status,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
