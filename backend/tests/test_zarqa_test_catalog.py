from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.zarqa_test_catalog import (
    _coordinates,
    _hours_for,
    _key,
    import_zarqa_test_catalog,
)


def test_fixture_keys_and_coordinates_are_stable_and_distributed() -> None:
    restaurant_key = _key("restaurant", "normalized-name", "0")
    assert restaurant_key == _key("restaurant", "normalized-name", "0")
    assert restaurant_key != _key("restaurant", "different-name", "0")

    coordinates = {
        _coordinates(f"restaurant-{index}") for index in range(22)
    }
    assert len(coordinates) >= 20
    assert all(32.045 <= latitude <= 32.095 for latitude, _ in coordinates)
    assert all(36.045 <= longitude <= 36.117 for _, longitude in coordinates)


def test_hours_preserve_overnight_source_proposals_and_mark_defaults() -> None:
    proposal = [
        {
            "day_of_week": 0,
            "opens_at": "10:00",
            "closes_at": "02:00",
            "overnight": True,
            "confirmed": False,
        }
    ]
    intervals, basis = _hours_for(
        SimpleNamespace(hours_proposal=proposal)
    )
    assert intervals == proposal
    assert basis == "source_heuristic"

    intervals, basis = _hours_for(SimpleNamespace(hours_proposal=None))
    assert len(intervals) == 7
    assert all(interval["confirmed"] is False for interval in intervals)
    assert basis == "generic_test_default"


def test_import_refuses_non_test_database_before_staging_or_writes() -> None:
    class DatabaseSession:
        def scalar(self, statement):
            return "sofra_dev"

    with pytest.raises(RuntimeError, match="restricted to sofra_test"):
        import_zarqa_test_catalog(DatabaseSession(), None)  # type: ignore[arg-type]
