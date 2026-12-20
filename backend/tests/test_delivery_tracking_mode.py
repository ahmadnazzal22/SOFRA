"""The delivery tracking operating mode: ``test`` / ``live`` / ``disabled``.

The gate is deliberately explicit. ``disabled`` is the default everywhere the
project does not declare a test environment, so no deployment exposes courier
tracking by accident. ``live`` exists so the live rules can be implemented and
tested now, without enabling them: it refuses the test orders this project
produces today, and enabling it in production still needs an owner decision.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import require_delivery_tracking, require_test_environment
from app.core.config import get_delivery_tracking_mode
from app.models.identity import User
from app.scripts.seed_global_roles import seed_global_roles
from app.services import delivery_tracking as tracking
from tests.test_delivery_tracking import (
    _fixture,
    _order,
    _ready_order,
    _role,
    _store_member,
    _user,
)


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"
        seed_global_roles(session)
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def auto_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOFRA_DELIVERY_TRACKING", raising=False)


def _courier(session: Session) -> User:
    return _user(session, _role(session, "courier"))


def test_auto_resolves_to_test_inside_the_test_environment(
    auto_mode: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    assert get_delivery_tracking_mode() == "test"
    require_delivery_tracking()  # must not raise


def test_auto_is_disabled_outside_the_test_environment(
    auto_mode: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SOFRA_ENVIRONMENT", raising=False)
    monkeypatch.delenv("SOFRA_TESTING", raising=False)
    assert get_delivery_tracking_mode() == "disabled"
    with pytest.raises(HTTPException) as refused:
        require_delivery_tracking()
    assert refused.value.status_code == 503


@pytest.mark.parametrize(
    ("raw", "mode"),
    [
        ("test", "test"),
        ("live", "live"),
        ("disabled", "disabled"),
        ("LIVE", "live"),
        (" enabled ", "disabled"),
        ("   ", "disabled"),
    ],
)
def test_explicit_values_are_read_and_unknown_values_fail_closed(
    raw: str, mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_TRACKING", raw)
    assert get_delivery_tracking_mode() == mode


def test_an_empty_value_behaves_like_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_TRACKING", "")
    monkeypatch.delenv("SOFRA_ENVIRONMENT", raising=False)
    monkeypatch.delenv("SOFRA_TESTING", raising=False)
    assert get_delivery_tracking_mode() == "disabled"
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    assert get_delivery_tracking_mode() == "test"


def test_the_tracking_router_uses_the_mode_gate_not_the_test_gate() -> None:
    from app.api.routes import delivery_tracking as route

    dependencies = [dependency.dependency for dependency in route.router.dependencies]
    assert require_delivery_tracking in dependencies
    assert require_test_environment not in dependencies


def test_live_mode_refuses_test_orders_before_touching_them(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_TRACKING", "live")
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session)
    order = _order(
        db_session,
        customer,
        branch.id,
        item.id,
        float(latitude),
        float(longitude),
    )
    assert order.is_test_order is True
    _ready_order(db_session, order, staff)

    with pytest.raises(HTTPException) as refused:
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert refused.value.status_code == 409
    assert "test orders" in str(refused.value.detail)

    # The tracking read hides the order exactly like a foreign customer's order.
    with pytest.raises(HTTPException) as hidden:
        tracking.get_delivery(db_session, customer, order.id)
    assert hidden.value.status_code == 404


def test_live_mode_never_lists_test_deliveries_for_a_courier(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_TRACKING", "test")
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session)
    order = _order(
        db_session,
        customer,
        branch.id,
        item.id,
        float(latitude),
        float(longitude),
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert len(tracking.list_courier_deliveries(db_session, courier)) == 1

    monkeypatch.setenv("SOFRA_DELIVERY_TRACKING", "live")
    assert tracking.list_courier_deliveries(db_session, courier) == []
    with pytest.raises(HTTPException) as hidden:
        tracking.get_delivery(db_session, courier, order.id)
    assert hidden.value.status_code == 404


def test_test_mode_still_requires_the_disposable_database(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``test`` deployment must never write pings to a production database."""

    monkeypatch.setenv("SOFRA_DELIVERY_TRACKING", "test")
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session)
    order = _order(
        db_session,
        customer,
        branch.id,
        item.id,
        float(latitude),
        float(longitude),
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    monkeypatch.setattr(tracking, "_require_test_database", _refuse_non_test_database)
    with pytest.raises(HTTPException) as refused:
        tracking.accept_delivery(db_session, courier, order.id)
    assert refused.value.status_code == 503


def _refuse_non_test_database(session: Session) -> None:
    raise HTTPException(
        status_code=503,
        detail="Delivery tracking in test mode requires the disposable database.",
    )


def test_a_replayed_fix_from_another_order_is_not_accepted(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The courier id alone must never authorise a different order's fix."""

    monkeypatch.setenv("SOFRA_DELIVERY_TRACKING", "test")
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session)
    mine = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    theirs = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    for order in (mine, theirs):
        _ready_order(db_session, order, staff)
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.accept_delivery(db_session, courier, mine.id)

    from app.schemas.delivery_tracking import CourierLocationRequest

    other = _courier(db_session)
    tracking.assign_courier(db_session, staff, theirs.id, other.id)
    with pytest.raises(HTTPException) as refused:
        tracking.record_location(
            db_session,
            courier,
            theirs.id,
            CourierLocationRequest(
                latitude=float(latitude), longitude=float(longitude)
            ),
        )
    assert refused.value.status_code == 403
    assert uuid.UUID(str(theirs.id)) == theirs.id
