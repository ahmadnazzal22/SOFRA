from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.main import app
from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.identity import Permission, Role, User
from app.models.orders import Order, OrderEvent, OrderItem
from app.models.stores import StoreMembership, StoreRole, StoreRolePermission
from app.schemas.orders import (
    OrderCreateRequest,
    OrderItemCreateRequest,
)
from app.scripts.seed_global_roles import seed_global_roles
from app.services.orders import (
    cancel_or_request_cancellation,
    create_order,
    decide_cancellation_request,
    get_customer_order,
    get_store_order,
    request_store_cancellation,
    update_order_status,
)


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"
        # Global roles are intentionally not seeded by migrations. Seed them in
        # this rolled-back transaction so each test is self-contained.
        seed_global_roles(session)
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _available_fixture(session: Session):
    row = session.execute(
        select(
            Branch,
            BranchItem,
            Item,
            func.ST_Y(Branch.location),
            func.ST_X(Branch.location),
        )
        .join(BranchItem, BranchItem.branch_id == Branch.id)
        .join(Item, Item.id == BranchItem.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(
            Branch.is_test_data.is_(True),
            Branch.test_data_retired.is_(False),
            Branch.test_service_status == "open",
            Branch.delivery_policy_source == "test_fixture",
            BranchItem.is_available.is_(True),
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            Menu.branch_id == Branch.id,
        )
        .order_by(Branch.id, Item.id)
        .limit(1)
    ).one_or_none()
    assert row is not None, (
        "sofra_test must contain an open branch with an available item"
    )
    return row


def _user(session: Session, role: Role | None) -> User:
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="integration-test-only",
        role_id=role.id if role else None,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    if role is not None:
        user.global_role = role
    return user


def _create_order(
    session: Session,
    customer: User,
    branch: Branch,
    item: Item,
    latitude: float,
    longitude: float,
    key: str | None = None,
):
    return create_order(
        session,
        customer,
        OrderCreateRequest(
            branch_id=branch.id,
            items=[OrderItemCreateRequest(item_id=item.id, quantity=2)],
            delivery_address="Integration test address",
            latitude=latitude,
            longitude=longitude,
        ),
        key or f"test:{uuid.uuid4()}",
    )


def _store_member(session: Session, store_id: uuid.UUID) -> User:
    store_role = session.scalar(
        select(StoreRole).where(
            StoreRole.store_id == store_id,
            StoreRole.key == "order_staff",
            StoreRole.is_active.is_(True),
        )
    )
    assert store_role is not None, (
        "fixture store must have its approved order_staff role"
    )
    permission_exists = session.scalar(
        select(Permission.id)
        .join(StoreRolePermission, StoreRolePermission.permission_id == Permission.id)
        .where(
            StoreRolePermission.store_role_id == store_role.id,
            Permission.key == "orders.manage",
            Permission.is_active.is_(True),
        )
    )
    assert permission_exists is not None, "order_staff must retain orders.manage"
    user = _user(session, role=None)
    session.add(
        StoreMembership(
            store_id=store_id,
            user_id=user.id,
            store_role_id=store_role.id,
            status="active",
        )
    )
    session.flush()
    return user


def test_order_pricing_snapshots_idempotency_and_store_scope(
    db_session: Session,
) -> None:
    branch, branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer_role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer_role is not None
    customer = _user(db_session, customer_role)
    idempotency_key = f"snapshot:{uuid.uuid4()}"

    order = _create_order(
        db_session,
        customer,
        branch,
        item,
        latitude,
        longitude,
        idempotency_key,
    )

    expected_unit_price = branch_item.price
    expected_subtotal = expected_unit_price * 2
    assert order.status == "pending"
    assert order.payment_status == "unpaid"
    assert order.is_test_order is True
    assert order.delivery_fee_source == "test_fixture"
    assert order.subtotal == expected_subtotal
    assert order.total == expected_subtotal + branch.delivery_fee
    assert len(order.items) == 1
    assert order.items[0].unit_price == expected_unit_price
    assert order.items[0].item_name == item.name

    duplicate = _create_order(
        db_session,
        customer,
        branch,
        item,
        latitude,
        longitude,
        idempotency_key,
    )
    assert duplicate.id == order.id
    assert db_session.scalar(
        select(func.count()).select_from(Order).where(Order.id == order.id)
    ) == 1

    item.name = "Changed catalog name after order"
    branch_item.price = expected_unit_price + Decimal("1.000")
    db_session.flush()
    historical = get_customer_order(db_session, customer, order.id)
    assert historical.items[0].item_name != item.name
    assert historical.items[0].unit_price == expected_unit_price
    assert historical.items[0].line_total == expected_subtotal

    with pytest.raises(HTTPException) as changed_request:
        create_order(
            db_session,
            customer,
            OrderCreateRequest(
                branch_id=branch.id,
                items=[OrderItemCreateRequest(item_id=item.id, quantity=3)],
                delivery_address="Integration test address",
                latitude=latitude,
                longitude=longitude,
            ),
            idempotency_key,
        )
    assert changed_request.value.status_code == 409

    staff = _store_member(db_session, branch.store_id)
    assert get_store_order(db_session, staff, order.id).id == order.id
    membership = db_session.scalar(
        select(StoreMembership)
        .join(StoreRole, StoreRole.id == StoreMembership.store_role_id)
        .where(
            StoreMembership.user_id == staff.id,
            StoreMembership.store_id == branch.store_id,
            StoreRole.key == "order_staff",
        )
    )
    assert membership is not None
    manage_permission = db_session.scalar(
        select(StoreRolePermission)
        .join(Permission, Permission.id == StoreRolePermission.permission_id)
        .where(
            StoreRolePermission.store_role_id == membership.store_role_id,
            Permission.key == "orders.manage",
        )
    )
    assert manage_permission is not None
    db_session.delete(manage_permission)
    db_session.flush()
    assert get_store_order(db_session, staff, order.id).id == order.id
    with pytest.raises(HTTPException) as read_only_cannot_update:
        update_order_status(db_session, staff, order.id, "accepted", None)
    assert read_only_cannot_update.value.status_code == 403

    outsider = _user(db_session, customer_role)
    with pytest.raises(HTTPException) as denied:
        get_store_order(db_session, outsider, order.id)
    assert denied.value.status_code == 403


def test_order_status_history_and_customer_cancellation_decision(
    db_session: Session,
) -> None:
    branch, _branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer_role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer_role is not None
    customer = _user(db_session, customer_role)
    staff = _store_member(db_session, branch.store_id)
    order = _create_order(
        db_session, customer, branch, item, latitude, longitude
    )

    with pytest.raises(HTTPException) as invalid_transition:
        update_order_status(db_session, staff, order.id, "preparing", None)
    assert invalid_transition.value.status_code == 409

    accepted = update_order_status(db_session, staff, order.id, "accepted", None)
    assert accepted.status == "accepted"
    cancellation_pending = cancel_or_request_cancellation(
        db_session, customer, order.id, "Customer requested cancellation"
    )
    assert cancellation_pending.cancel_request_status == "pending"
    assert cancellation_pending.status == "accepted"

    with pytest.raises(HTTPException) as blocked_transition:
        update_order_status(db_session, staff, order.id, "preparing", None)
    assert blocked_transition.value.status_code == 409

    cancelled = decide_cancellation_request(
        db_session, staff, order.id, "approved", "Approved for test"
    )
    assert cancelled.status == "cancelled"
    assert cancelled.cancel_request_status == "approved"
    events = db_session.scalars(
        select(OrderEvent)
        .where(OrderEvent.order_id == order.id)
        .order_by(OrderEvent.created_at)
    ).all()
    assert [event.event_type for event in events] == [
        "status_transition",
        "status_transition",
        "cancellation_requested",
        "cancellation_decision",
        "status_transition",
    ]
    assert [(event.previous_status, event.new_status) for event in events] == [
        (None, "pending"),
        ("pending", "accepted"),
        ("accepted", "accepted"),
        ("accepted", "cancelled"),
        ("accepted", "cancelled"),
    ]


def test_pending_customer_cancellation_is_immediate_and_logged(
    db_session: Session,
) -> None:
    branch, _branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer_role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer_role is not None
    customer = _user(db_session, customer_role)
    order = _create_order(
        db_session, customer, branch, item, latitude, longitude
    )

    cancelled = cancel_or_request_cancellation(
        db_session, customer, order.id, "Cancel before acceptance"
    )

    assert cancelled.status == "cancelled"
    assert cancelled.events[-1].previous_status == "pending"
    assert cancelled.events[-1].new_status == "cancelled"
    assert cancelled.events[-1].actor_type == "customer"


def test_store_cancellation_request_can_be_decided_by_its_customer(
    db_session: Session,
) -> None:
    branch, _branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer_role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer_role is not None
    customer = _user(db_session, customer_role)
    staff = _store_member(db_session, branch.store_id)
    order = _create_order(
        db_session, customer, branch, item, latitude, longitude
    )
    update_order_status(db_session, staff, order.id, "accepted", None)

    requested = request_store_cancellation(
        db_session, staff, order.id, "Store cannot fulfill test order"
    )
    assert requested.cancel_request_by == "store"
    assert requested.cancel_request_status == "pending"
    rejected = decide_cancellation_request(
        db_session, customer, order.id, "rejected", "Please continue"
    )
    assert rejected.status == "accepted"
    assert rejected.cancel_request_status == "rejected"


def test_unavailable_item_is_rejected_without_creating_an_order(
    db_session: Session,
) -> None:
    branch, branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer_role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer_role is not None
    customer = _user(db_session, customer_role)
    branch_item.is_available = False
    db_session.flush()

    with pytest.raises(HTTPException) as unavailable:
        _create_order(db_session, customer, branch, item, latitude, longitude)

    assert unavailable.value.status_code == 409
    assert db_session.scalar(select(func.count()).select_from(Order)) == 0
    assert db_session.scalar(select(func.count()).select_from(OrderItem)) == 0


def test_complete_store_order_status_lifecycle_is_logged(db_session: Session) -> None:
    branch, _branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer_role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer_role is not None
    customer = _user(db_session, customer_role)
    staff = _store_member(db_session, branch.store_id)
    order = _create_order(
        db_session, customer, branch, item, latitude, longitude
    )

    for next_status in (
        "accepted",
        "preparing",
        "ready",
        "out_for_delivery",
        "delivered",
    ):
        response = update_order_status(
            db_session, staff, order.id, next_status, None
        )
        assert response.status == next_status

    events = db_session.scalars(
        select(OrderEvent)
        .where(OrderEvent.order_id == order.id)
        .order_by(OrderEvent.created_at)
    ).all()
    assert [event.new_status for event in events] == [
        "pending",
        "accepted",
        "preparing",
        "ready",
        "out_for_delivery",
        "delivered",
    ]


def test_create_order_http_endpoint_uses_real_test_database_transaction(
    db_session: Session, monkeypatch
) -> None:
    branch, _branch_item, item, latitude, longitude = _available_fixture(db_session)
    customer_role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer_role is not None
    customer = _user(db_session, customer_role)
    original_overrides = app.dependency_overrides.copy()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: customer
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    try:
        response = TestClient(app).post(
            "/orders",
            headers={"Idempotency-Key": f"http:{uuid.uuid4()}"},
            json={
                "branch_id": str(branch.id),
                "items": [{"item_id": str(item.id), "quantity": 1}],
                "delivery_address": "API integration test",
                "latitude": latitude,
                "longitude": longitude,
            },
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["payment_status"] == "unpaid"
    assert body["is_test_order"] is True
    assert body["items"][0]["item_id"] == str(item.id)


def test_customer_orders_endpoint_is_customer_only_for_every_role(
    db_session: Session, monkeypatch
) -> None:
    # SOFRA-016: a courier (or any non-customer) opening the customer orders
    # list must be rejected before any order data is touched, and the
    # rejection must carry the machine-readable reason clients localize
    # from instead of rendering the English detail verbatim.
    branch, _branch_item, item, latitude, longitude = _available_fixture(db_session)
    roles = {
        key: db_session.scalar(select(Role).where(Role.key == key))
        for key in ("customer", "courier", "admin")
    }
    assert all(roles.values()), "seed_global_roles must provide all roles"
    customer = _user(db_session, roles["customer"])
    other_customer = _user(db_session, roles["customer"])
    order = _create_order(db_session, customer, branch, item, latitude, longitude)
    courier = _user(db_session, roles["courier"])
    admin = _user(db_session, roles["admin"])
    store_member = _store_member(db_session, branch.store_id)
    # TestClient serves requests on a portal thread; a lazy relationship
    # load there fails on this thread-bound session. Preload global_role
    # into each instance dict, then expunge so attribute access in the
    # worker thread never needs the session.
    for actor in (customer, other_customer, courier, admin, store_member):
        _ = actor.global_role.key if actor.global_role is not None else None
        db_session.expunge(actor)
    original_overrides = app.dependency_overrides.copy()

    def override_db():
        yield db_session

    app.dependency_overrides[get_db] = override_db
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    try:
        client = TestClient(app)

        app.dependency_overrides[get_current_user] = lambda: customer
        response = client.get("/orders")
        assert response.status_code == 200, response.text
        assert str(order.id) in {row["id"] for row in response.json()}

        app.dependency_overrides[get_current_user] = lambda: other_customer
        response = client.get("/orders")
        assert response.status_code == 200, response.text
        assert str(order.id) not in {row["id"] for row in response.json()}

        for actor in (courier, admin, store_member):
            app.dependency_overrides[get_current_user] = (
                lambda actor=actor: actor
            )
            response = client.get("/orders")
            assert response.status_code == 403, response.text
            assert (
                response.headers.get("x-sofra-reason")
                == "customer_account_required"
            )
            assert set(response.json()) == {"detail"}
            assert str(order.id) not in response.text
            assert str(customer.id) not in response.text
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)
