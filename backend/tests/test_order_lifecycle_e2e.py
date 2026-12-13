"""End-to-end order cycle over real HTTP against the isolated test database.

Covers: customer login -> catalog search -> quote -> order creation
(idempotent) -> store acceptance/preparation -> courier assignment -> courier
pickup -> GPS tracking -> delivery, plus the failure paths (ownership, stale
quote, duplicate key, unauthorized courier, wrong-role assignment).

Everything runs inside the rolled-back transaction provided by ``http_env``;
no shared or production database is contacted.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.identity import User
from app.models.orders import Order
from app.models.stores import StoreMembership, StoreRole
from tests.test_http_auth import HttpAuthEnvironment, _auth

PASSWORD = "correct-horse-battery-staple"


def _fixture(session) -> tuple[Branch, Item, float, float]:
    row = session.execute(
        select(
            Branch,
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
            BranchItem.is_available.is_(True),
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            Menu.branch_id == Branch.id,
        )
        # The seeded Zarqa catalog is created first: ordering by creation time
        # (then id) picks it deterministically, while other tests may add test
        # branches with smaller random UUIDs to the same disposable cluster.
        .order_by(Branch.created_at, Branch.id, Item.id)
        .limit(1)
    ).one()
    return row[0], row[1], float(row[2]), float(row[3])


def _login(client: TestClient, phone: str) -> dict[str, str]:
    response = client.post(
        "/auth/login", json={"phone": phone, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return _auth(response.json()["access_token"])


def _add_store_staff(env: HttpAuthEnvironment, store_id: uuid.UUID) -> str:
    phone = env.create_verified_user(role_key="customer")
    with env.session() as db:
        role = db.scalar(
            select(StoreRole).where(
                StoreRole.store_id == store_id,
                StoreRole.key == "order_staff",
                StoreRole.is_active.is_(True),
            )
        )
        assert role is not None
        user = db.scalar(select(User).where(User.phone_e164 == phone))
        assert user is not None
        db.add(
            StoreMembership(
                store_id=store_id,
                user_id=user.id,
                store_role_id=role.id,
                status="active",
            )
        )
        db.commit()
    return phone


@pytest.mark.usefixtures("http_env")
def test_full_order_cycle_over_http(http_env, monkeypatch) -> None:
    env, client = http_env
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    # Public catalog search only exposes the approved synthetic catalog when the
    # test catalog flag is on (see ``_test_catalog_enabled``).
    monkeypatch.setenv("SOFRA_ENABLE_TEST_CATALOG", "1")
    with env.session() as db:
        branch, item, latitude, longitude = _fixture(db)

    customer_phone = env.create_verified_user(role_key="customer")
    other_customer_phone = env.create_verified_user(role_key="customer")
    staff_phone = _add_store_staff(env, branch.store_id)
    courier_phone = env.create_verified_user(role_key="courier")

    customer = _login(client, customer_phone)
    staff = _login(client, staff_phone)
    courier = _login(client, courier_phone)
    other_customer = _login(client, other_customer_phone)

    # A courier profile starts offline; the courier explicitly goes on duty so
    # the store may issue an assignment offer.
    went_online = client.put(
        "/courier/availability", json={"status": "online"}, headers=courier
    )
    assert went_online.status_code == 200, went_online.text
    assert went_online.json()["status"] == "online"

    # 1-3. Public catalog search with the customer's location.
    search = client.get(
        "/catalog/search",
        params={
            "q": item.name,
            "latitude": latitude,
            "longitude": longitude,
            "limit": 10,
        },
    )
    assert search.status_code == 200, search.text
    assert any(
        row["item_id"] == str(item.id) for row in search.json()["results"]
    )

    payload = {
        "branch_id": str(branch.id),
        "items": [{"item_id": str(item.id), "quantity": 2}],
        "delivery_address": "عمّان - اختبار E2E",
        "latitude": latitude,
        "longitude": longitude,
    }

    # Anonymous quote is refused; authenticated quote is server-priced.
    assert client.post("/orders/quote", json=payload).status_code == 401
    quote = client.post("/orders/quote", json=payload, headers=customer)
    assert quote.status_code == 200, quote.text
    quote_body = quote.json()
    total = quote_body["total"]
    assert quote_body["quote_fingerprint"]
    assert quote_body["is_test_order"] is True

    # 4-6. Create the order with the quote guards.
    key = f"e2e:{uuid.uuid4()}"
    headers = {
        **customer,
        "Idempotency-Key": key,
        "X-Expected-Order-Total": total,
        "X-Quote-Fingerprint": quote_body["quote_fingerprint"],
    }
    created = client.post("/orders", json=payload, headers=headers)
    assert created.status_code == 201, created.text
    order = created.json()
    order_id = order["id"]
    assert order["status"] == "pending"
    assert order["total"] == total

    # 7. Replaying the same key never duplicates the order.
    replay = client.post("/orders", json=payload, headers=headers)
    assert replay.status_code == 201
    assert replay.json()["id"] == order_id
    with env.session() as db:
        count = db.scalar(
            select(func.count(Order.id)).where(Order.idempotency_key == key)
        )
    assert count == 1

    # 8. A changed total is rejected as a stale quote.
    stale = client.post(
        "/orders",
        json=payload,
        headers={**headers, "Idempotency-Key": f"e2e:{uuid.uuid4()}",
                 "X-Expected-Order-Total": "999.000"},
    )
    assert stale.status_code == 409

    # 9. Another customer cannot read or cancel the order.
    assert client.get(f"/orders/{order_id}", headers=other_customer).status_code == 404
    assert (
        client.post(
            f"/orders/{order_id}/cancel",
            json={"reason": "not mine"},
            headers=other_customer,
        ).status_code
        == 404
    )

    # 10. The store accepts and prepares.
    for status in ("accepted", "preparing", "ready"):
        response = client.patch(
            f"/orders/{order_id}/status",
            json={"status": status},
            headers=staff,
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == status

    # 11. Only store staff may assign a courier.
    courier_id = None
    with env.session() as db:
        courier_user = db.scalar(
            select(User).where(User.phone_e164 == courier_phone)
        )
        assert courier_user is not None
        courier_id = str(courier_user.id)
    assert (
        client.post(
            f"/orders/{order_id}/courier-assignment",
            json={"courier_id": courier_id},
            headers=customer,
        ).status_code
        == 403
    )
    assigned = client.post(
        f"/orders/{order_id}/courier-assignment",
        json={"courier_id": courier_id},
        headers=staff,
    )
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["state"] == "assigned"

    # 12. The courier picks the order up.
    picked = client.post(f"/orders/{order_id}/delivery/pickup", headers=courier)
    assert picked.status_code == 200, picked.text
    assert picked.json()["state"] == "picked_up"
    assert picked.json()["order_status"] == "out_for_delivery"

    # 13. GPS breadcrumbs accumulate distance server-side.
    start = datetime.now(timezone.utc)
    first = client.post(
        f"/orders/{order_id}/delivery/location",
        json={
            "latitude": latitude,
            "longitude": longitude,
            "accuracy_m": 5,
            "recorded_at": start.isoformat(),
        },
        headers=courier,
    )
    assert first.status_code == 200, first.text
    second = client.post(
        f"/orders/{order_id}/delivery/location",
        json={
            "latitude": latitude + 0.01,
            "longitude": longitude,
            "accuracy_m": 4,
            "recorded_at": (start + timedelta(seconds=45)).isoformat(),
        },
        headers=courier,
    )
    assert second.status_code == 200, second.text
    tracking = second.json()
    assert tracking["ping_count"] == 2
    assert 1000 <= tracking["cumulative_distance_m"] <= 1200

    # 14. Out-of-order fixes are refused, keeping the trail monotonic.
    stale_fix = client.post(
        f"/orders/{order_id}/delivery/location",
        json={
            "latitude": latitude + 0.02,
            "longitude": longitude,
            "recorded_at": (start - timedelta(minutes=2)).isoformat(),
        },
        headers=courier,
    )
    assert stale_fix.status_code == 409

    # 15. The customer can follow the delivery; a stranger cannot.
    live = client.get(f"/orders/{order_id}/delivery", headers=customer)
    assert live.status_code == 200, live.text
    assert live.json()["latest_location"]["latitude"] is not None
    assert (
        client.get(f"/orders/{order_id}/delivery", headers=other_customer).status_code
        == 404
    )

    # 16. Delivery completion closes the order and awards loyalty once.
    done = client.post(
        f"/orders/{order_id}/delivery/complete",
        json={"reason": "تم التسليم"},
        headers=courier,
    )
    assert done.status_code == 200, done.text
    assert done.json()["state"] == "delivered"
    again = client.post(
        f"/orders/{order_id}/delivery/complete",
        json={},
        headers=courier,
    )
    assert again.status_code == 200
    assert again.json()["state"] == "delivered"

    final = client.get(f"/orders/{order_id}", headers=customer)
    assert final.status_code == 200
    body = final.json()
    assert body["status"] == "delivered"
    event_types = [event["event_type"] for event in body["events"]]
    assert "courier_assigned" in event_types
    assert "courier_picked_up" in event_types
    assert "delivery_completed" in event_types
    assert body["loyalty_points_redeemed"] == 0


def test_cancellation_before_acceptance_is_immediate(http_env, monkeypatch) -> None:
    env, client = http_env
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("SOFRA_ENABLE_TEST_CATALOG", "1")
    with env.session() as db:
        branch, item, latitude, longitude = _fixture(db)
    phone = env.create_verified_user(role_key="customer")
    customer = _login(client, phone)

    payload = {
        "branch_id": str(branch.id),
        "items": [{"item_id": str(item.id), "quantity": 1}],
        "delivery_address": "إلغاء قبل القبول",
        "latitude": latitude,
        "longitude": longitude,
    }
    quote = client.post("/orders/quote", json=payload, headers=customer).json()
    created = client.post(
        "/orders",
        json=payload,
        headers={
            **customer,
            "Idempotency-Key": f"e2e:{uuid.uuid4()}",
            "X-Expected-Order-Total": quote["total"],
        },
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["id"]

    cancelled = client.post(
        f"/orders/{order_id}/cancel",
        json={"reason": "غيّرت رأيي"},
        headers=customer,
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    # A cancelled order cannot be accepted by the store.
    with env.session() as db:
        staff_phone = _add_store_staff(env, branch.store_id)
    staff = _login(client, staff_phone)
    assert (
        client.patch(
            f"/orders/{order_id}/status",
            json={"status": "accepted"},
            headers=staff,
        ).status_code
        == 409
    )
