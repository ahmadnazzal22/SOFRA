"""H-11: courier delivery history is courier-scoped and keyset-paginated.

Pure query-construction tests with a recording session double: no database is
used. Runtime authorization against PostgreSQL is covered by the delivery
suite and is NOT claimed here.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import delivery_tracking as dt


class _Result:
    def all(self):
        return []


class _RecordingSession:
    def __init__(self) -> None:
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return _Result()


@pytest.fixture
def courier(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(dt, "_require_tracking_mode", lambda session: None)
    monkeypatch.setattr(dt, "_is_courier", lambda actor: True)
    monkeypatch.setattr(dt, "_tracking_mode", lambda: "test")
    return SimpleNamespace(id=uuid.uuid4())


def test_history_is_scoped_to_the_authenticated_courier(
    courier: SimpleNamespace,
) -> None:
    session = _RecordingSession()
    assert dt.list_courier_delivery_history(session, courier) == []

    statement = session.statements[0]
    where = str(statement.whereclause)
    assert "order_deliveries.courier_id" in where
    assert "order_deliveries.state" in where
    assert "order_deliveries.delivered_at IS NOT NULL" in where
    # Stable total order for keyset pagination.
    compiled = str(statement.compile())
    assert "order_deliveries.delivered_at DESC" in compiled
    assert "order_deliveries.id DESC" in compiled


def test_history_projection_excludes_customer_pii(courier: SimpleNamespace) -> None:
    session = _RecordingSession()
    dt.list_courier_delivery_history(session, courier)
    sql = str(session.statements[0])
    for forbidden in (
        "orders.customer_id",
        "orders.delivery_address",
        "orders.customer_phone",
        "orders.delivery_notes",
    ):
        assert forbidden not in sql, forbidden


def test_history_cursor_requires_both_fields(courier: SimpleNamespace) -> None:
    session = _RecordingSession()
    with pytest.raises(HTTPException) as error:
        dt.list_courier_delivery_history(
            session, courier, before_delivered_at=datetime.now(timezone.utc)
        )
    assert error.value.status_code == 422
    assert session.statements == []


def test_history_cursor_is_applied_as_a_lexicographic_bound(
    courier: SimpleNamespace,
) -> None:
    session = _RecordingSession()
    cursor_time = datetime.now(timezone.utc) - timedelta(hours=1)
    cursor_id = uuid.uuid4()
    dt.list_courier_delivery_history(
        session,
        courier,
        before_delivered_at=cursor_time,
        before_id=cursor_id,
    )
    where = str(session.statements[0].whereclause)
    assert "order_deliveries.delivered_at <" in where
    assert "order_deliveries.delivered_at =" in where
    assert "order_deliveries.id <" in where


def test_history_rejects_a_non_courier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dt, "_require_tracking_mode", lambda session: None)
    monkeypatch.setattr(dt, "_is_courier", lambda actor: False)
    with pytest.raises(HTTPException) as error:
        dt.list_courier_delivery_history(_RecordingSession(), SimpleNamespace(id=uuid.uuid4()))
    assert error.value.status_code == 403
