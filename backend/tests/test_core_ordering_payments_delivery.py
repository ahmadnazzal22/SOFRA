from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.main import app
from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.identity import Permission, Role, User
from app.models.ordering import Courier, Delivery, DeliveryEvent, OrderPayment
from app.models.orders import Order, OrderEvent
from app.models.stores import StoreRole, StoreRolePermission
from app.schemas.ordering import (
    CourierCreateRequest,
    CourierLocationRequest,
    DeliveryAssignRequest,
    DeliveryProofRequest,
    DeliveryStatusUpdateRequest,
)
from app.schemas.orders import OrderCreateRequest, OrderItemCreateRequest
from app.services import order_payments
from app.services.deliveries import (
    accept_offer,
    assign_courier,
    decline_offer,
    delivery_proof,
    list_courier_deliveries,
    list_courier_offers,
    list_store_couriers,
    record_location,
    record_proof,
    register_courier,
    request_courier,
    tracking,
    update_delivery_status,
)
from app.services.order_payments import (
    create_attempt,
    reconcile_attempt,
    refresh_latest,
)
from app.services.orders import (
    create_order,
    get_customer_order,
    update_order_status,
)
from app.services.payments import PaymentIntent, PaymentIntentRequest


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        # The guard stays exact; the name is configurable so a run can use an
        # isolated disposable database (``sofra_test*``) instead of the shared
        # ``sofra_test``. It still refuses anything that is not the configured
        # test database.
        expected = os.getenv("SOFRA_TEST_DATABASE_NAME", "sofra_test")
        assert session.scalar(text("SELECT current_database()")) == expected
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _user(session: Session, role_key: str) -> User:
    role = session.scalar(select(Role).where(Role.key == role_key))
    assert role is not None
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="integration-test-only",
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    user.global_role = role
    return user


def _seed_catalog(session: Session) -> None:
    """Create the minimal test catalog these delivery tests need.

    The shared ``sofra_test`` database ships with an imported Zarqa catalogue,
    but an isolated test database starts empty and the importer is hard-locked
    to the literal ``sofra_test`` name. Synthesizing the fixture here keeps the
    module runnable on any correctly migrated test database.

    Two branches are created **in two different stores**: the isolation tests
    need a second, unrelated store whose courier must never reach the first
    store's orders.
    """
    for index in (1, 2):
        _seed_branch(session, index)


def _seed_branch(session: Session, index: int) -> None:
    from geoalchemy2.elements import WKTElement

    from app.models.catalog import Brand
    from app.models.stores import Store
    from app.services.store_provisioning import provision_store_roles

    key = f"driver-test:{index}:{uuid.uuid4().hex[:8]}"
    # `orders._validate_branch` requires a fixture branch's brand to be marked
    # as test data too, otherwise it treats the branch as production.
    brand = Brand(name=f"Driver Test Brand {key}", is_test_data=True)
    session.add(brand)
    session.flush()
    store = Store(name=f"Driver Test Store {key}", is_active=True)
    session.add(store)
    session.flush()
    provision_store_roles(session, store.id)
    branch = Branch(
        brand_id=brand.id,
        store_id=store.id,
        name=f"Driver Test Branch {index}",
        timezone_name="Asia/Amman",
        city="Zarqa",
        district="Test",
        location=WKTElement("POINT(36.0876 32.0728)", srid=4326),
        # `orders._validate_branch` accepts only this synthetic source for a
        # fixture branch, so the seeded catalogue must declare it.
        location_source="synthetic_zarqa_grid_v1",
        is_test_data=True,
        test_data_retired=False,
        test_data_key=f"{key}:branch",
        data_verification_status="test_fixture",
        test_service_status="open",
        delivery_radius_m=15000,
        delivery_fee=Decimal("1.500"),
        delivery_policy_source="test_fixture",
        review_status="approved",
    )
    session.add(branch)
    session.flush()
    menu = Menu(branch_id=branch.id, name="Test Menu", is_active=True)
    session.add(menu)
    session.flush()
    category = Category(menu_id=menu.id, name="Test Category", is_active=True)
    session.add(category)
    session.flush()
    item = Item(category_id=category.id, name="Test Dish", is_active=True)
    session.add(item)
    session.flush()
    session.add(
        BranchItem(
            branch_id=branch.id,
            item_id=item.id,
            price=Decimal("3.500"),
            currency="JOD",
            is_available=True,
        )
    )
    session.flush()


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
    if row is None:
        _seed_catalog(session)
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
    assert row is not None
    return row


def _store_member(session: Session, store_id: uuid.UUID) -> User:
    role = session.scalar(
        select(StoreRole).where(
            StoreRole.store_id == store_id,
            StoreRole.key == "order_staff",
            StoreRole.is_active.is_(True),
        )
    )
    assert role is not None
    assert (
        session.scalar(
            select(Permission.id)
            .join(
                StoreRolePermission,
                StoreRolePermission.permission_id == Permission.id,
            )
            .where(
                StoreRolePermission.store_role_id == role.id,
                Permission.key == "orders.manage",
                Permission.is_active.is_(True),
            )
        )
        is not None
    )
    staff = _user(session, "customer")
    from app.models.stores import StoreMembership

    session.add(
        StoreMembership(
            store_id=store_id,
            user_id=staff.id,
            store_role_id=role.id,
            status="active",
        )
    )
    session.flush()
    return staff


def _created_order(
    session: Session,
    customer: User,
    branch: Branch,
    item: Item,
    lat: float,
    lon: float,
    *,
    payment_method: str = "cash_on_delivery",
) -> Order:
    response = create_order(
        session,
        customer,
        OrderCreateRequest(
            branch_id=branch.id,
            items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
            delivery_address="Integration test address",
            latitude=lat,
            longitude=lon,
            payment_method=payment_method,
        ),
        f"test:{uuid.uuid4()}",
    )
    return session.get(Order, response.id)


def _courier(session: Session, store_id: uuid.UUID, name="Courier One") -> Courier:
    user = _user(session, "courier")
    courier = Courier(
        store_id=store_id,
        user_id=user.id,
        display_name=name,
        phone_e164=user.phone_e164,
        is_active=True,
    )
    session.add(courier)
    session.flush()
    return courier


class FakePayTabs:
    name = "paytabs"
    server_key = "fake-server-key-not-a-secret"

    def __init__(self) -> None:
        self.intents: dict[str, dict[str, object]] = {}

    def create_intent(self, request: PaymentIntentRequest) -> PaymentIntent:
        ref = f"TST{uuid.uuid4().int % 10**12:013d}"
        self.intents[ref] = {
            "status": "pending",
            "amount": request.amount,
            "currency": request.currency,
            "cart_reference": str(request.order_id),
        }
        return PaymentIntent(
            provider_reference=ref,
            status="pending",
            checkout_url=f"https://sandbox.paytabs.example/{ref}",
        )

    def get_intent(self, provider_reference: str) -> PaymentIntent:
        data = self.intents[provider_reference]
        return PaymentIntent(
            provider_reference=provider_reference,
            status=str(data["status"]),
            amount=data["amount"],
            currency=str(data["currency"]),
            cart_reference=str(data["cart_reference"]),
        )

    def callback_signature(self, raw_body: bytes) -> str:
        return hmac.new(
            self.server_key.encode(), raw_body, hashlib.sha256
        ).hexdigest()

    def verify_callback_signature(self, raw_body: bytes, signature: str) -> bool:
        return hmac.compare_digest(self.callback_signature(raw_body), signature)


@pytest.fixture
def fake_provider(monkeypatch) -> FakePayTabs:
    provider = FakePayTabs()
    monkeypatch.setattr(
        order_payments, "get_payment_provider", lambda: provider
    )
    return provider


def _card_order(db_session, fake_provider):
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    order = _created_order(
        db_session,
        customer,
        branch,
        item,
        lat,
        lon,
        payment_method="card",
    )
    return branch, customer, order


def test_quote_and_order_snapshot_include_payment_method_and_contact(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    order = _created_order(db_session, customer, branch, item, lat, lon)
    assert order.payment_method == "cash_on_delivery"
    assert order.customer_phone_e164 == customer.phone_e164
    assert order.is_test_order is True
    assert order.delivery_fee_source == "test_fixture"
    response = get_customer_order(db_session, customer, order.id)
    assert response.payment_method == "cash_on_delivery"
    assert response.customer_phone_e164 == customer.phone_e164


def test_card_payment_attempt_is_order_linked_and_idempotent(
    db_session: Session, fake_provider: FakePayTabs
) -> None:
    _branch, customer, order = _card_order(db_session, fake_provider)
    first = create_attempt(db_session, customer, order.id, "pay:1")
    assert first.status == "pending"
    assert first.amount == order.total
    assert first.currency == "JOD"
    assert first.provider_reference
    assert first.checkout_url

    duplicate = create_attempt(db_session, customer, order.id, "pay:2")
    assert duplicate.id == first.id
    assert (
        db_session.scalar(
            select(func.count(OrderPayment.id)).where(
                OrderPayment.order_id == order.id
            )
        )
        == 1
    )
    same_key = create_attempt(db_session, customer, order.id, "pay:1")
    assert same_key.id == first.id
    assert order.payment_status == "pending"


def test_cash_order_cannot_start_card_payment(
    db_session: Session, fake_provider: FakePayTabs
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    order = _created_order(db_session, customer, branch, item, lat, lon)
    with pytest.raises(HTTPException) as error:
        create_attempt(db_session, customer, order.id, "pay:cash")
    assert error.value.status_code == 409


def test_card_order_cannot_be_accepted_before_payment(
    db_session: Session, fake_provider: FakePayTabs
) -> None:
    branch, customer, order = _card_order(db_session, fake_provider)
    staff = _store_member(db_session, branch.store_id)
    with pytest.raises(HTTPException) as error:
        update_order_status(db_session, staff, order.id, "accepted", None)
    assert error.value.status_code == 409

    attempt = create_attempt(db_session, customer, order.id, "pay:accept")
    fake_provider.intents[attempt.provider_reference]["status"] = "authorised"
    payment = reconcile_attempt(
        db_session, db_session.get(OrderPayment, attempt.id)
    )
    assert payment.status == "paid"
    accepted = update_order_status(
        db_session, staff, order.id, "accepted", "paid"
    )
    assert accepted.status == "accepted"
    assert accepted.payment_status == "paid"


def test_payment_reconciliation_rejects_amount_and_order_mismatch(
    db_session: Session, fake_provider: FakePayTabs
) -> None:
    _branch, customer, order = _card_order(db_session, fake_provider)
    attempt = create_attempt(db_session, customer, order.id, "pay:mismatch")
    payment = db_session.get(OrderPayment, attempt.id)
    fake_provider.intents[attempt.provider_reference]["status"] = "authorised"
    fake_provider.intents[attempt.provider_reference]["amount"] = (
        order.total + Decimal("10.000")
    )
    with pytest.raises(HTTPException) as error:
        reconcile_attempt(db_session, payment)
    assert error.value.status_code == 502
    assert order.payment_status == "pending"

    fake_provider.intents[attempt.provider_reference]["amount"] = order.total
    fake_provider.intents[attempt.provider_reference]["cart_reference"] = str(
        uuid.uuid4()
    )
    with pytest.raises(HTTPException) as error:
        reconcile_attempt(db_session, payment)
    assert error.value.status_code == 502
    assert order.payment_status == "pending"


def test_paid_payment_is_final_and_duplicate_reconciliation_is_idempotent(
    db_session: Session, fake_provider: FakePayTabs
) -> None:
    _branch, customer, order = _card_order(db_session, fake_provider)
    attempt = create_attempt(db_session, customer, order.id, "pay:final")
    payment = db_session.get(OrderPayment, attempt.id)
    fake_provider.intents[attempt.provider_reference]["status"] = "authorised"
    reconcile_attempt(db_session, payment)
    paid_events = db_session.scalar(
        select(func.count(OrderEvent.id)).where(
            OrderEvent.order_id == order.id,
            OrderEvent.event_type == "payment_status_transition",
        )
    )
    reconcile_attempt(db_session, payment)
    assert (
        db_session.scalar(
            select(func.count(OrderEvent.id)).where(
                OrderEvent.order_id == order.id,
                OrderEvent.event_type == "payment_status_transition",
            )
        )
        == paid_events
    )
    fake_provider.intents[attempt.provider_reference]["status"] = "failed"
    reconcile_attempt(db_session, payment)
    assert payment.status == "paid"
    assert order.payment_status == "paid"


def test_customer_payment_polling_is_owner_scoped(
    db_session: Session, fake_provider: FakePayTabs
) -> None:
    _branch, customer, order = _card_order(db_session, fake_provider)
    other = _user(db_session, "customer")
    create_attempt(db_session, customer, order.id, "pay:poll")
    assert refresh_latest(db_session, customer, order.id) is not None
    with pytest.raises(HTTPException) as error:
        refresh_latest(db_session, other, order.id)
    assert error.value.status_code == 404


def test_signed_callback_reconciles_and_unsigned_is_rejected(
    db_session: Session, fake_provider: FakePayTabs, monkeypatch
) -> None:
    _branch, customer, order = _card_order(db_session, fake_provider)
    attempt = create_attempt(db_session, customer, order.id, "pay:cb")
    fake_provider.intents[attempt.provider_reference]["status"] = "authorised"
    payload = json.dumps(
        {
            "tran_ref": attempt.provider_reference,
            "cart_id": str(order.id),
            "cart_amount": str(order.total),
            "cart_currency": "JOD",
        }
    ).encode()
    signature = fake_provider.callback_signature(payload)

    app.dependency_overrides[get_db] = lambda: db_session
    try:
        client = TestClient(app)
        bad = client.post(
            "/payments/paytabs/callback",
            content=payload,
            headers={"Signature": "0" * 64},
        )
        assert bad.status_code == 401

        good = client.post(
            "/payments/paytabs/callback",
            content=payload,
            headers={"Signature": signature},
        )
        assert good.status_code == 200
        assert good.json()["status"] == "ok"
        assert db_session.get(Order, order.id).payment_status == "paid"

        # Duplicate callbacks are acknowledged without a second transition.
        again = client.post(
            "/payments/paytabs/callback",
            content=payload,
            headers={"Signature": signature},
        )
        assert again.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_assign_courier_and_duplicate_assignment_is_idempotent(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    courier = _courier(db_session, branch.store_id)

    first = assign_courier(
        db_session,
        staff,
        order.id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    assert first.status == "assigned"
    assert first.courier is not None
    again = assign_courier(
        db_session,
        staff,
        order.id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    assert again.id == first.id
    assert (
        db_session.scalar(
            select(func.count(OrderEvent.id)).where(
                OrderEvent.order_id == order.id,
                OrderEvent.event_type == "courier_assigned",
            )
        )
        == 1
    )


def test_courier_with_active_delivery_cannot_take_a_second_order(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    orders = []
    for _ in range(2):
        order = _created_order(db_session, customer, branch, item, lat, lon)
        update_order_status(db_session, staff, order.id, "accepted", None)
        orders.append(order)
    assign_courier(
        db_session,
        staff,
        orders[0].id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    with pytest.raises(HTTPException) as error:
        assign_courier(
            db_session,
            staff,
            orders[1].id,
            DeliveryAssignRequest(courier_id=courier.id),
        )
    assert error.value.status_code == 409


def test_store_cannot_use_another_stores_courier(db_session: Session) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    other_branch = db_session.scalar(
        select(Branch).where(
            Branch.id != branch.id,
            Branch.is_test_data.is_(True),
            Branch.test_service_status == "open",
        )
    )
    assert other_branch is not None
    foreign_courier = _courier(db_session, other_branch.store_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    with pytest.raises(HTTPException) as error:
        assign_courier(
            db_session,
            staff,
            order.id,
            DeliveryAssignRequest(courier_id=foreign_courier.id),
        )
    assert error.value.status_code == 404


def test_courier_delivery_lifecycle_updates_order_and_audit(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    for state in ("accepted", "preparing", "ready"):
        update_order_status(db_session, staff, order.id, state, None)
    delivery = assign_courier(
        db_session,
        staff,
        order.id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    courier_user = db_session.get(User, courier.user_id)

    with pytest.raises(HTTPException) as error:
        update_delivery_status(
            db_session,
            courier_user,
            delivery.id,
            DeliveryStatusUpdateRequest(status="picked_up"),
        )
    assert error.value.status_code == 409

    heading = update_delivery_status(
        db_session,
        courier_user,
        delivery.id,
        DeliveryStatusUpdateRequest(
            status="heading_to_restaurant", version=delivery.version
        ),
    )
    picked = update_delivery_status(
        db_session,
        courier_user,
        delivery.id,
        DeliveryStatusUpdateRequest(
            status="picked_up", version=heading.version
        ),
    )
    assert picked.status == "picked_up"
    assert db_session.get(Order, order.id).status == "out_for_delivery"

    to_customer = update_delivery_status(
        db_session,
        courier_user,
        delivery.id,
        DeliveryStatusUpdateRequest(
            status="heading_to_customer", version=picked.version
        ),
    )
    done = update_delivery_status(
        db_session,
        courier_user,
        delivery.id,
        DeliveryStatusUpdateRequest(
            status="delivered", version=to_customer.version
        ),
    )
    assert done.status == "delivered"
    final_order = db_session.get(Order, order.id)
    assert final_order.status == "delivered"
    assert final_order.payment_status == "paid"


def test_delivery_version_conflict_is_rejected(db_session: Session) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    delivery = assign_courier(
        db_session,
        staff,
        order.id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    with pytest.raises(HTTPException) as error:
        update_delivery_status(
            db_session,
            db_session.get(User, courier.user_id),
            delivery.id,
            DeliveryStatusUpdateRequest(
                status="heading_to_restaurant",
                version=delivery.version + 10,
            ),
        )
    assert error.value.status_code == 409


def test_courier_only_sees_own_deliveries(db_session: Session) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    other_courier = _courier(db_session, branch.store_id, "Other Courier")
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    assign_courier(
        db_session,
        staff,
        order.id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    own = list_courier_deliveries(db_session, db_session.get(User, courier.user_id))
    assert len(own) == 1
    assert own[0].order_id == order.id
    foreign = list_courier_deliveries(
        db_session, db_session.get(User, other_courier.user_id)
    )
    assert foreign == []


def test_location_updates_are_authenticated_throttled_and_monotonic(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    other_courier = _courier(db_session, branch.store_id, "Other")
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    delivery = assign_courier(
        db_session,
        staff,
        order.id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    courier_user = db_session.get(User, courier.user_id)
    now = datetime.now(timezone.utc)
    first = record_location(
        db_session,
        courier_user,
        CourierLocationRequest(
            delivery_id=delivery.id,
            latitude=32.07,
            longitude=36.09,
            accuracy_m=8.5,
            recorded_at=now,
        ),
    )
    assert first.location is not None
    assert first.location.accuracy_m == Decimal("8.50")

    with pytest.raises(HTTPException) as error:
        record_location(
            db_session,
            courier_user,
            CourierLocationRequest(
                delivery_id=delivery.id,
                latitude=32.08,
                longitude=36.10,
                recorded_at=now + timedelta(seconds=1),
            ),
        )
    assert error.value.status_code == 429

    with pytest.raises(HTTPException) as error:
        record_location(
            db_session,
            db_session.get(User, other_courier.user_id),
            CourierLocationRequest(
                delivery_id=delivery.id,
                latitude=32.08,
                longitude=36.10,
                recorded_at=now + timedelta(seconds=30),
            ),
        )
    assert error.value.status_code == 404

    with pytest.raises(HTTPException) as error:
        record_location(
            db_session,
            courier_user,
            CourierLocationRequest(
                delivery_id=delivery.id,
                latitude=32.08,
                longitude=36.10,
                recorded_at=now - timedelta(minutes=30),
            ),
        )
    assert error.value.status_code == 422


def test_tracking_is_scoped_to_customer_store_and_assigned_courier(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    other_customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    assign_courier(
        db_session,
        staff,
        order.id,
        DeliveryAssignRequest(courier_id=courier.id),
    )
    customer_view = tracking(db_session, customer, order.id)
    assert customer_view.delivery_status == "assigned"
    assert customer_view.courier is not None
    assert customer_view.location is None
    assert tracking(db_session, staff, order.id).order_id == order.id
    courier_view = tracking(
        db_session, db_session.get(User, courier.user_id), order.id
    )
    assert courier_view.delivery_status == "assigned"
    with pytest.raises(HTTPException) as error:
        tracking(db_session, other_customer, order.id)
    assert error.value.status_code == 404


def test_courier_registration_requires_store_manage_permission(
    db_session: Session,
) -> None:
    branch, _branch_item, _item, _lat, _lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    courier_user = _user(db_session, "courier")
    with pytest.raises(HTTPException) as error:
        register_courier(
            db_session,
            customer,
            branch.store_id,
            CourierCreateRequest(
                phone_e164=courier_user.phone_e164,
                display_name="New Courier",
            ),
        )
    assert error.value.status_code == 403
    staff = _store_member(db_session, branch.store_id)
    created = register_courier(
        db_session,
        staff,
        branch.store_id,
        CourierCreateRequest(
            phone_e164=courier_user.phone_e164,
            display_name="New Courier",
        ),
    )
    assert created.display_name == "New Courier"
    assert len(list_store_couriers(db_session, staff, branch.store_id)) == 1


def _awaiting_offer(
    session: Session, branch, item, lat, lon, customer: User, staff: User
) -> Delivery:
    """An accepted order parked in `awaiting_courier`, with no courier.

    This is the state the restaurant leaves an order in when it wants a courier
    to claim the job, which is what `/courier/offers` serves.
    """
    order = _created_order(session, customer, branch, item, lat, lon)
    update_order_status(session, staff, order.id, "accepted", None)
    delivery = Delivery(order_id=order.id, status="awaiting_courier")
    session.add(delivery)
    session.flush()
    return delivery


def test_courier_offers_list_unassigned_work_for_their_store(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    offer = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)

    offers = list_courier_offers(db_session, courier_user)

    assert [entry.id for entry in offers] == [offer.id]
    assert offers[0].status == "awaiting_courier"
    assert offers[0].delivery_address


def test_accepting_an_offer_self_assigns_and_audits(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    offer = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)
    before = offer.version

    accepted = accept_offer(db_session, courier_user, offer.id)

    assert accepted.status == "assigned"
    assert accepted.version == before + 1
    assert accepted.courier is not None
    assert accepted.courier.id == courier.id
    assert accepted.assigned_at is not None
    assert list_courier_offers(db_session, courier_user) == []
    assert (
        db_session.scalar(
            select(func.count(DeliveryEvent.id)).where(
                DeliveryEvent.delivery_id == offer.id,
                DeliveryEvent.new_status == "assigned",
                DeliveryEvent.actor_type == "courier",
            )
        )
        == 1
    )


def test_an_offer_cannot_be_accepted_twice(db_session: Session) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    first = _courier(db_session, branch.store_id, name="First")
    second = _courier(db_session, branch.store_id, name="Second")
    offer = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)

    accept_offer(db_session, db_session.get(User, first.user_id), offer.id)

    with pytest.raises(HTTPException) as error:
        accept_offer(db_session, db_session.get(User, second.user_id), offer.id)
    assert error.value.status_code == 409


def test_a_courier_with_an_active_delivery_cannot_accept_another(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    first = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)
    second = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)

    accept_offer(db_session, courier_user, first.id)

    with pytest.raises(HTTPException) as error:
        accept_offer(db_session, courier_user, second.id)
    assert error.value.status_code == 409


def test_declining_hides_the_offer_only_from_that_courier(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    decliner = _courier(db_session, branch.store_id, name="Decliner")
    other = _courier(db_session, branch.store_id, name="Other")
    decliner_user = db_session.get(User, decliner.user_id)
    other_user = db_session.get(User, other.user_id)
    offer = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)

    decline_offer(db_session, decliner_user, offer.id, reason="Too far")

    assert list_courier_offers(db_session, decliner_user) == []
    assert [entry.id for entry in list_courier_offers(db_session, other_user)] == [
        offer.id
    ]
    # The delivery is untouched: the store can still offer it to anyone else.
    db_session.refresh(offer)
    assert offer.status == "awaiting_courier"
    assert offer.courier_id is None


def test_offers_are_invisible_to_another_stores_courier(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    offer = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)
    # A courier of a *different* store must not see or accept this offer.
    foreign_branch = db_session.scalar(
        select(Branch).where(
            Branch.store_id != branch.store_id,
            Branch.is_test_data.is_(True),
        )
    )
    assert foreign_branch is not None
    outsider = _courier(db_session, foreign_branch.store_id, name="Outsider")
    outsider_user = db_session.get(User, outsider.user_id)

    assert list_courier_offers(db_session, outsider_user) == []
    with pytest.raises(HTTPException) as error:
        accept_offer(db_session, outsider_user, offer.id)
    assert error.value.status_code == 404


def test_store_can_request_a_courier_and_the_offer_appears(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)

    dispatched = request_courier(db_session, staff, order.id, reason="Busy night")

    assert dispatched.status == "awaiting_courier"
    assert dispatched.courier is None
    offers = list_courier_offers(db_session, courier_user)
    assert [offer.id for offer in offers] == [dispatched.id]
    # Requesting twice is idempotent, not a version bump.
    again = request_courier(db_session, staff, order.id)
    assert again.id == dispatched.id
    assert again.version == dispatched.version


def test_a_dispatched_order_cannot_be_dispatched_again_after_assignment(
    db_session: Session,
) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    dispatched = request_courier(db_session, staff, order.id)
    accept_offer(db_session, courier_user, dispatched.id)

    with pytest.raises(HTTPException) as error:
        request_courier(db_session, staff, order.id)
    assert error.value.status_code == 409


def test_full_delivery_cycle_from_order_to_cash_collection(
    db_session: Session,
) -> None:
    """The whole delivery journey, end to end, on real database rows.

    Customer order -> restaurant accepts -> preparing -> ready -> dispatch to the
    courier pool -> the offer is visible to the courier -> courier accepts ->
    heading to restaurant -> picks up (order becomes out_for_delivery) -> heading
    to customer -> delivered with proof text -> cash is marked collected.
    """
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id, name="Cycle Courier")
    courier_user = db_session.get(User, courier.user_id)

    order = _created_order(db_session, customer, branch, item, lat, lon)
    assert order.payment_method == "cash_on_delivery"
    assert order.payment_status == "unpaid"

    update_order_status(db_session, staff, order.id, "accepted", None)
    update_order_status(db_session, staff, order.id, "preparing", None)

    dispatched = request_courier(db_session, staff, order.id, reason="Order ready soon")
    assert dispatched.status == "awaiting_courier"

    offers = list_courier_offers(db_session, courier_user)
    assert [offer.id for offer in offers] == [dispatched.id]

    accepted = accept_offer(db_session, courier_user, dispatched.id)
    assert accepted.status == "assigned"
    version = accepted.version

    moving = update_delivery_status(
        db_session,
        courier_user,
        accepted.id,
        DeliveryStatusUpdateRequest(status="heading_to_restaurant", version=version),
    )
    assert moving.status == "heading_to_restaurant"
    version = moving.version

    # The kitchen marks the food ready before the courier can pick it up.
    update_order_status(db_session, staff, order.id, "ready", None)

    picked_up = update_delivery_status(
        db_session,
        courier_user,
        accepted.id,
        DeliveryStatusUpdateRequest(status="picked_up", version=version),
    )
    assert picked_up.status == "picked_up"
    assert picked_up.picked_up_at is not None
    version = picked_up.version

    paid = db_session.get(Order, order.id)
    db_session.refresh(paid)
    assert paid.status == "out_for_delivery"

    to_customer = update_delivery_status(
        db_session,
        courier_user,
        accepted.id,
        DeliveryStatusUpdateRequest(status="heading_to_customer", version=version),
    )
    version = to_customer.version

    delivered = update_delivery_status(
        db_session,
        courier_user,
        accepted.id,
        DeliveryStatusUpdateRequest(
            status="delivered",
            version=version,
            reason="Received by Layla; COD collected.",
        ),
    )
    assert delivered.status == "delivered"
    assert delivered.delivered_at is not None

    final_order = db_session.get(Order, order.id)
    db_session.refresh(final_order)
    assert final_order.status == "delivered"
    # Cash on delivery is recorded through the existing payment_status field;
    # there is no separate ledger in the delivery layer.
    assert final_order.payment_status == "paid"

    event_rows = db_session.scalars(
        select(DeliveryEvent)
        .where(DeliveryEvent.delivery_id == accepted.id)
        .order_by(DeliveryEvent.created_at)
    ).all()
    assert [row.new_status for row in event_rows] == [
        "awaiting_courier",
        "assigned",
        "heading_to_restaurant",
        "picked_up",
        "heading_to_customer",
        "delivered",
    ]


def test_offline_retry_is_idempotent_and_never_duplicates_a_transition(
    db_session: Session,
) -> None:
    """A retried request (flaky network) must not double-apply a transition."""
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    offer = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)
    accepted = accept_offer(db_session, courier_user, offer.id)

    first = update_delivery_status(
        db_session,
        courier_user,
        accepted.id,
        DeliveryStatusUpdateRequest(
            status="heading_to_restaurant", version=accepted.version
        ),
    )
    # The client never saw the response and retries the same call.
    again = update_delivery_status(
        db_session,
        courier_user,
        accepted.id,
        DeliveryStatusUpdateRequest(
            status="heading_to_restaurant", version=accepted.version
        ),
    )
    assert again.status == first.status
    assert again.version == first.version
    assert (
        db_session.scalar(
            select(func.count(DeliveryEvent.id)).where(
                DeliveryEvent.delivery_id == accepted.id,
                DeliveryEvent.new_status == "heading_to_restaurant",
            )
        )
        == 1
    )


def _delivery_heading_to_customer(db_session: Session):
    """A courier-owned delivery that has been picked up."""
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    order = _created_order(db_session, customer, branch, item, lat, lon)
    update_order_status(db_session, staff, order.id, "accepted", None)
    update_order_status(db_session, staff, order.id, "preparing", None)
    update_order_status(db_session, staff, order.id, "ready", None)
    # The offer must belong to *this* order, which is already `ready`.
    offer = Delivery(order_id=order.id, status="awaiting_courier")
    db_session.add(offer)
    db_session.flush()
    accepted = accept_offer(db_session, courier_user, offer.id)
    version = accepted.version
    for status in ("heading_to_restaurant", "picked_up", "heading_to_customer"):
        updated = update_delivery_status(
            db_session,
            courier_user,
            accepted.id,
            DeliveryStatusUpdateRequest(status=status, version=version),
        )
        version = updated.version
    return updated, courier_user, staff, customer


def test_proof_of_delivery_stores_a_private_file_and_metadata(
    db_session: Session, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_PROOF_DIR", str(tmp_path))
    delivery, courier_user, _staff, _customer = _delivery_heading_to_customer(
        db_session
    )
    photo = base64.b64encode(b"\xff\xd8\xff\xe0not-a-real-jpeg").decode()

    proof = record_proof(
        db_session,
        courier_user,
        delivery.id,
        DeliveryProofRequest(
            recipient_name="Layla",
            note="Handed over at the door",
            latitude=32.0728,
            longitude=36.0876,
            photo_base64=photo,
            photo_media_type="image/jpeg",
        ),
    )

    assert proof.has_photo is True
    assert proof.recipient_name == "Layla"
    assert proof.courier_id is not None
    assert proof.photo_sha256 is not None
    stored = tmp_path / str(delivery.id)
    files = list(stored.glob("*.jpg"))
    assert len(files) == 1
    assert files[0].name.startswith(proof.photo_sha256)

    # The metadata is readable back through the same contract.
    again = delivery_proof(db_session, courier_user, delivery.id)
    assert again.photo_sha256 == proof.photo_sha256
    assert again.signature_sha256 is None


def test_proof_requires_pickup(db_session: Session) -> None:
    branch, _branch_item, item, lat, lon = _available_fixture(db_session)
    customer = _user(db_session, "customer")
    staff = _store_member(db_session, branch.store_id)
    courier = _courier(db_session, branch.store_id)
    courier_user = db_session.get(User, courier.user_id)
    offer = _awaiting_offer(db_session, branch, item, lat, lon, customer, staff)
    accepted = accept_offer(db_session, courier_user, offer.id)

    with pytest.raises(HTTPException) as error:
        record_proof(
            db_session,
            courier_user,
            accepted.id,
            DeliveryProofRequest(recipient_name="Layla"),
        )
    assert error.value.status_code == 409


def test_proof_is_private_to_the_courier_and_the_store(
    db_session: Session, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_PROOF_DIR", str(tmp_path))
    delivery, courier_user, staff, customer = _delivery_heading_to_customer(
        db_session
    )
    record_proof(
        db_session,
        courier_user,
        delivery.id,
        DeliveryProofRequest(recipient_name="Layla"),
    )

    # The store can read it, another courier cannot.
    assert delivery_proof(db_session, staff, delivery.id).recipient_name == "Layla"
    order = db_session.get(Order, delivery.order_id)
    assert order is not None
    foreign_branch = db_session.scalar(
        select(Branch).where(
            Branch.is_test_data.is_(True),
            Branch.store_id != order.store_id,
        )
    )
    assert foreign_branch is not None
    outsider = _courier(db_session, foreign_branch.store_id, name="Outsider")
    with pytest.raises(HTTPException) as error:
        delivery_proof(
            db_session, db_session.get(User, outsider.user_id), delivery.id
        )
    assert error.value.status_code == 404
    assert delivery_proof(db_session, customer, delivery.id) is not None


def test_proof_rejects_invalid_and_oversized_images(
    db_session: Session, tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_PROOF_DIR", str(tmp_path))
    delivery, courier_user, _staff, _customer = _delivery_heading_to_customer(
        db_session
    )

    with pytest.raises(HTTPException) as invalid:
        record_proof(
            db_session,
            courier_user,
            delivery.id,
            DeliveryProofRequest(
                photo_base64="***not base64***",
                photo_media_type="image/jpeg",
            ),
        )
    assert invalid.value.status_code == 422

    oversized = base64.b64encode(b"x" * (5 * 1024 * 1024 + 10)).decode()
    with pytest.raises(HTTPException) as too_big:
        record_proof(
            db_session,
            courier_user,
            delivery.id,
            DeliveryProofRequest(
                photo_base64=oversized, photo_media_type="image/jpeg"
            ),
        )
    assert too_big.value.status_code == 413
