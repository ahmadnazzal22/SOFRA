"""Contract tests for the API shapes consumed by Flutter and the Admin console.

The clients live outside this repository's test runner, so each test pins the
exact keys their parsers read. A renamed or dropped field fails here rather than
at runtime in the app. Keys were taken from:

* ``mobile/lib/features/checkout/models/order_record.dart`` (required fields),
* ``mobile/lib/features/checkout/models/order_quote.dart``,
* ``mobile/lib/features/chat/models/catalog_search_result.dart``,
* ``app/lib/types.ts`` (``SearchResult``, ``Branch``, ``CustomerOrder``),
* ``mobile/lib/features/checkout/data/orders_repository.dart`` (paths/headers).
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.delivery import OrderDelivery
from app.models.identity import User
from app.schemas.catalog import BranchResponse, CatalogSearchResult
from app.schemas.delivery_tracking import CourierLocationRequest
from app.schemas.orders import OrderCreateRequest, OrderItemCreateRequest
from app.scripts.seed_global_roles import seed_global_roles
from app.services import delivery_tracking as tracking
from app.services.orders import create_order, order_response, quote_order
from tests.test_delivery_tracking import (
    _fixture,
    _order,
    _ready_order,
    _role,
    _store_member,
    _user,
)

FLUTTER_ORDER_REQUIRED = {
    "id",
    "branch_id",
    "status",
    "payment_status",
    "currency",
    "subtotal",
    "delivery_fee",
    "total",
    "delivery_address",
    "created_at",
}
FLUTTER_ORDER_LINE_REQUIRED = {
    "item_id",
    "item_name",
    "quantity",
    "unit_price",
    "line_total",
    "currency",
}
FLUTTER_ORDER_EVENT_REQUIRED = {"event_type", "new_status", "created_at"}
FLUTTER_QUOTE_REQUIRED = {
    "branch_id",
    "currency",
    "subtotal",
    "delivery_fee",
    "total",
    "delivery_fee_source",
    "is_test_order",
    "items",
    "discount_total",
    "quote_fingerprint",
    "expires_at",
}
FLUTTER_DELIVERY_REQUIRED = {
    "order_id",
    "order_status",
    "state",
    "courier",
    "assigned_at",
    "accepted_at",
    "picked_up_at",
    "delivered_at",
}
# Fields the live tracking map reads (mobile/lib/features/checkout/models/
# order_record.dart -> DeliveryTracking, and the courier screen). Present, not
# necessarily non-null: an absent key makes the map silently drop the trip.
FLUTTER_TRACKING_MAP_FIELDS = {
    "latest_location",
    "pings",
    "ping_count",
    "cumulative_distance_m",
    "delivery_address",
    "delivery_latitude",
    "delivery_longitude",
    "remaining_distance_m",
    "estimated_minutes_remaining",
    "eta_basis",
}
FLUTTER_PING_REQUIRED = {
    "latitude",
    "longitude",
    "recorded_at",
    "segment_distance_m",
    "cumulative_distance_m",
}
FLUTTER_SEARCH_REQUIRED = {
    "brand_id",
    "brand_name",
    "branch_id",
    "branch_name",
    "address",
    "timezone_name",
    "menu_name",
    "category_name",
    "item_id",
    "item_name",
    "description",
    "image_url",
    "price",
    "currency",
    "is_available",
    "distance_m",
}
ADMIN_SEARCH_REQUIRED = FLUTTER_SEARCH_REQUIRED | {
    "branch_city",
    "branch_district",
    "is_test_data",
    "branch_service_status",
    "delivery_radius_m",
    "delivery_fee",
    "delivery_fee_currency",
    "delivery_available",
    "menu_id",
    "category_id",
}
ADMIN_BRANCH_REQUIRED = {
    "id",
    "store_id",
    "brand_id",
    "name",
    "address",
    "timezone_name",
    "latitude",
    "longitude",
    "review_status",
    "is_active",
    "city",
    "district",
    "contact_label",
    "is_test_data",
    "test_data_retired",
    "data_verification_status",
    "location_source",
    "test_service_status",
    "delivery_radius_m",
    "delivery_fee",
    "delivery_policy_source",
}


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


def _customer(session: Session) -> User:
    return _user(session, _role(session, "customer"))


def _request(branch, item, latitude, longitude) -> OrderCreateRequest:
    return OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=2)],
        delivery_address="عمّان – شارع المدينة",
        latitude=latitude,
        longitude=longitude,
    )


def test_order_response_satisfies_the_flutter_record_contract(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _customer(db_session)
    payload = _request(branch, item, float(latitude), float(longitude))
    created = create_order(db_session, customer, payload, f"contract:{uuid.uuid4()}")

    body = order_response(created).model_dump(mode="json")

    assert FLUTTER_ORDER_REQUIRED <= body.keys()
    assert body["items"], "an order line is required"
    assert FLUTTER_ORDER_LINE_REQUIRED <= body["items"][0].keys()
    assert body["events"], "creation writes an audit event"
    assert FLUTTER_ORDER_EVENT_REQUIRED <= body["events"][0].keys()
    # Flutter parses decimals from str|num and never recomputes them.
    for key in ("subtotal", "delivery_fee", "total", "discount_total"):
        assert isinstance(body[key], str), key
    # Admin's CustomerOrder type reads these too.
    assert {
        "cancel_request_status",
        "is_test_order",
        "delivery_fee_source",
    } <= body.keys()


def test_quote_response_satisfies_both_quote_models(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _customer(db_session)
    payload = _request(branch, item, float(latitude), float(longitude))

    quote = quote_order(db_session, customer, payload)
    body = quote.model_dump(mode="json")

    assert FLUTTER_QUOTE_REQUIRED <= body.keys()
    assert body["quote_fingerprint"], "the quote must be confirmable"
    assert body["expires_at"], "the quote must expire"
    assert body["items"][0]["discount_amount"] is not None
    assert {
        "distance_km",
        "base_fee",
        "distance_charge",
        "fuel_adjustment",
        "zone_adjustment",
        "total_fee",
    } <= body["delivery_breakdown"].keys()


def test_delivery_tracking_satisfies_the_flutter_tracking_model(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    lat, lon = float(latitude), float(longitude)
    customer = _customer(db_session)
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(db_session, customer, branch.id, item.id, lat, lon)
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.accept_delivery(db_session, courier, order.id)
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(latitude=lat, longitude=lon, accuracy_m=8),
    )
    tracking.pickup_order(db_session, courier, order.id)

    body = tracking.get_delivery(db_session, customer, order.id).model_dump(mode="json")

    assert FLUTTER_DELIVERY_REQUIRED <= body.keys()
    assert FLUTTER_TRACKING_MAP_FIELDS <= body.keys()
    assert {"id", "phone_e164"} <= body["courier"].keys()
    assert body["pings"], "the map draws the trail from the pings list"
    assert FLUTTER_PING_REQUIRED <= body["pings"][0].keys()
    assert body["accepted_at"] is not None
    assert body["picked_up_at"] is not None
    assert body["latest_location"] is not None
    # Coordinates are exact decimals (serialized as strings); the client parses
    # them with `double.parse(_text(...))`.
    assert float(body["latest_location"]["latitude"]) == pytest.approx(lat)


def test_a_courier_trip_reaches_the_customer_map_as_parseable_json(
    db_session: Session,
) -> None:
    """The full path a fix takes: courier POST -> customer GET -> Flutter map.

    This asserts the *serialized* JSON, because that is what
    ``DeliveryTracking.fromJson`` reads. A field that exists on the Pydantic
    model but serializes as something the client cannot parse fails here.
    """
    branch, item, latitude, longitude = _fixture(db_session)
    lat, lon = float(latitude), float(longitude)
    customer = _customer(db_session)
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(db_session, customer, branch.id, item.id, lat, lon)
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.accept_delivery(db_session, courier, order.id)
    tracking.pickup_order(db_session, courier, order.id)

    # The trip started two minutes ago, so the observed speed has a real sample
    # window instead of depending on wall-clock time inside the test.
    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None
    now = datetime.now(timezone.utc)
    delivery.picked_up_at = now - timedelta(minutes=2)
    db_session.flush()
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=lat,
            longitude=lon,
            accuracy_m=12.5,
            recorded_at=now - timedelta(seconds=30),
        ),
    )
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=lat + 0.01,
            longitude=lon,
            accuracy_m=9.0,
            recorded_at=now,
        ),
    )

    body = tracking.get_delivery(db_session, customer, order.id).model_dump(mode="json")

    assert FLUTTER_TRACKING_MAP_FIELDS <= body.keys()
    # The map needs both ends of the trip, as parseable strings.
    assert body["delivery_address"], "the customer's address must be returned"
    assert float(body["delivery_latitude"]) == pytest.approx(lat)
    assert float(body["delivery_longitude"]) == pytest.approx(lon)
    assert body["latest_location"] is not None
    assert float(body["latest_location"]["latitude"]) == pytest.approx(lat + 0.01)
    assert float(body["latest_location"]["accuracy_m"]) == pytest.approx(9.0)
    # Two fixes, oldest first: the trail is drawn in order.
    assert body["ping_count"] == 2
    assert [float(ping["latitude"]) for ping in body["pings"]] == [
        pytest.approx(lat),
        pytest.approx(lat + 0.01),
    ]
    assert body["remaining_distance_m"] is not None
    assert body["estimated_minutes_remaining"] is not None
    assert body["eta_basis"] == tracking.ETA_BASIS_OBSERVED_SPEED

    # The courier listing returns the same shape, so the courier screen parses
    # exactly what the customer map parses.
    listed = tracking.list_courier_deliveries(db_session, courier)
    assert len(listed) == 1
    courier_body = listed[0].model_dump(mode="json")
    assert FLUTTER_DELIVERY_REQUIRED <= courier_body.keys()
    assert FLUTTER_TRACKING_MAP_FIELDS <= courier_body.keys()
    assert courier_body["remaining_distance_m"] is not None

    # After delivery the map must stop claiming a live ETA.
    tracking.complete_delivery(db_session, courier, order.id, None)
    done = tracking.get_delivery(db_session, customer, order.id).model_dump(mode="json")
    assert done["state"] == "delivered"
    assert done["estimated_minutes_remaining"] is None
    assert done["eta_basis"] == tracking.ETA_BASIS_TRIP_FINISHED
    assert done["delivered_at"] is not None


def test_catalog_search_row_satisfies_flutter_and_admin(db_session: Session) -> None:
    row = CatalogSearchResult(
        brand_id=uuid.uuid4(),
        brand_name="مطعم الاختبار",
        branch_id=uuid.uuid4(),
        branch_name="فرع الزرقاء",
        address="الزرقاء",
        branch_city="الزرقاء",
        branch_district="الجديدة",
        timezone_name="Asia/Amman",
        is_test_data=True,
        branch_service_status="open",
        delivery_radius_m=5000,
        delivery_fee=Decimal("2.500"),
        delivery_fee_currency="JOD",
        delivery_available=True,
        menu_id=uuid.uuid4(),
        menu_name="القائمة",
        category_id=uuid.uuid4(),
        category_name="الأطباق الرئيسية",
        item_id=uuid.uuid4(),
        item_name="منسف",
        description="منسف بلدي",
        image_url="https://example.invalid/mansaf.jpg",
        price=Decimal("7.500"),
        currency="JOD",
        is_available=True,
        is_orderable=True,
        distance_m=1234.5,
    )

    body = row.model_dump(mode="json")

    assert ADMIN_SEARCH_REQUIRED <= body.keys()
    assert isinstance(body["price"], str)
    assert isinstance(body["distance_m"], float)
    assert isinstance(body["is_available"], bool)
    assert isinstance(body["is_test_data"], bool)


def test_branch_payload_satisfies_the_admin_branch_type(db_session: Session) -> None:
    """``/api/catalog/branches`` returns ``BranchResponse``; pin its fields."""
    field_names = set(BranchResponse.model_fields)
    assert ADMIN_BRANCH_REQUIRED <= field_names


def test_catalog_routes_paths_used_by_the_clients_exist() -> None:
    """The Flutter/Admin clients call these paths; keep them registered."""

    from app.main import app

    # ``app.routes`` keeps included routers as wrappers, so read the generated
    # OpenAPI document: it lists every mounted path exactly once.
    paths = set(app.openapi()["paths"])
    # The Next handlers under ``/api/catalog`` proxy these backend paths. There
    # is deliberately no public ``/branches/{id}``: the Next detail route
    # resolves the branch from the listing (see its route.ts docstring).
    for path in (
        "/branches",
        "/branches/{branch_id}/menu",
        "/branches/{branch_id}/opening-hours",
        "/catalog/search",
        "/orders",
        "/orders/{order_id}",
        "/orders/{order_id}/courier-assignment",
        "/orders/{order_id}/delivery",
        "/orders/{order_id}/delivery/accept",
        "/orders/{order_id}/delivery/pickup",
        "/orders/{order_id}/delivery/location",
        "/orders/{order_id}/delivery/complete",
        "/courier/deliveries",
        "/orders/quote",
    ):
        assert path in paths, path


def test_next_catalog_proxy_routes_exist() -> None:
    """The Next app exposes ``/api/catalog/*`` handlers in front of ``/`` routes."""

    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for relative in (
        "app/api/catalog/branches/route.ts",
        "app/api/catalog/branches/[branchId]/route.ts",
        "app/api/catalog/branches/[branchId]/menu/route.ts",
        "app/api/catalog/branches/[branchId]/hours/route.ts",
        "app/api/catalog/search/route.ts",
    ):
        assert (root / relative).is_file(), relative


def test_orders_repository_headers_are_accepted_by_the_backend() -> None:
    """Flutter sends the quote confirmation headers; the route must read them."""

    import inspect

    from app.api.routes import orders as orders_route

    source = inspect.getsource(orders_route)
    for header in (
        "idempotency-key",
        "x-expected-order-total",
        "x-quote-fingerprint",
        "x-quote-expires-at",
    ):
        assert header in source.lower(), header


def test_delivery_tracking_timestamps_are_timezone_aware(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    lat, lon = float(latitude), float(longitude)
    customer = _customer(db_session)
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(db_session, customer, branch.id, item.id, lat, lon)
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    response = tracking.get_delivery(db_session, customer, order.id)
    assert response.assigned_at.tzinfo is not None
    assert response.assigned_at <= datetime.now(timezone.utc)
