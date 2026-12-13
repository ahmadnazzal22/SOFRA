"""Admin dashboard read/status endpoints over HTTP on the ephemeral cluster.

Every request uses the rolled-back ``http_env`` transaction against the
disposable ``sofra_test`` cluster; no shared database is contacted.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

pytest.importorskip("httpx", reason="ASGI tests need httpx.")

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from geoalchemy2.elements import WKTElement  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.dialects.postgresql import insert  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models.authentication import (  # noqa: E402
    AdminMfaCredential,
    AuthAuditLog,
    RefreshSession,
)
from app.models.catalog import (  # noqa: E402
    Branch,
    BranchItem,
    Brand,
    BrandMembership,
    Category,
    Item,
    Menu,
)
from app.models.identity import Role, User  # noqa: E402
from app.models.notifications import NotificationOutbox  # noqa: E402
from app.models.orders import Order, OrderEvent  # noqa: E402
from app.models.stores import Store, StoreMembership, StoreRole  # noqa: E402
from app.schemas.orders import OrderResponse  # noqa: E402
from app.services import orders as orders_service  # noqa: E402
from app.services.audit import record_event  # noqa: E402
from app.services.mfa import totp_code  # noqa: E402
from app.services.tokens import create_access_token  # noqa: E402
from tests.test_http_auth import HttpAuthEnvironment, _auth  # noqa: E402
from tests.test_order_lifecycle_e2e import PASSWORD, _fixture  # noqa: E402

USER_ITEM_FIELDS = {
    "id",
    "phone_e164",
    "status",
    "global_role",
    "phone_verified_at",
    "created_at",
    "username",
    "full_name",
    "email",
}
ORDER_ITEM_FIELDS = {
    "id",
    "store_id",
    "branch_id",
    "customer_id",
    "status",
    "total",
    "currency",
    "created_at",
    "customer_phone",
    "branch_name",
    "store_name",
}


@pytest.fixture
def env_client(
    http_env: tuple[HttpAuthEnvironment, TestClient], monkeypatch: pytest.MonkeyPatch
) -> tuple[HttpAuthEnvironment, TestClient]:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    return http_env


def _user_id(env: HttpAuthEnvironment, phone: str) -> uuid.UUID:
    with env.session() as db:
        user_id = db.scalar(select(User.id).where(User.phone_e164 == phone))
    assert user_id is not None
    return user_id


def _login_headers(client: TestClient, phone: str) -> dict[str, str]:
    response = client.post(
        "/auth/login", json={"phone": phone, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return _auth(response.json()["access_token"])


def _admin_headers(
    env: HttpAuthEnvironment, client: TestClient
) -> tuple[dict[str, str], str]:
    phone = env.create_verified_user(role_key="admin")
    secret = env.enroll_admin_mfa(phone)
    challenge = client.post(
        "/auth/login", json={"phone": phone, "password": PASSWORD}
    )
    assert challenge.status_code == 200, challenge.text
    verified = client.post(
        "/auth/mfa/verify",
        json={
            "challenge_token": challenge.json()["challenge_token"],
            "code": totp_code(secret),
        },
    )
    assert verified.status_code == 200, verified.text
    return _auth(verified.json()["access_token"]), phone


def _manual_admin_headers(
    env: HttpAuthEnvironment,
    *,
    role_key: str = "admin",
    mfa_verified: bool = True,
    with_credential: bool = True,
    revoked: bool = False,
) -> tuple[dict[str, str], str, uuid.UUID]:
    """Issue a real token for a deliberately altered admin session."""
    phone = env.create_verified_user(role_key=role_key)
    with env.session() as db:
        user = db.scalar(select(User).where(User.phone_e164 == phone))
        assert user is not None
        row = RefreshSession(
            user_id=user.id,
            mfa_verified=mfa_verified,
            revoked_at=datetime.now(timezone.utc) if revoked else None,
        )
        db.add(row)
        db.flush()
        if with_credential:
            db.add(
                AdminMfaCredential(
                    user_id=user.id, encrypted_secret=b"fixture-ciphertext" * 3
                )
            )
        db.commit()
        user_id, session_id = user.id, row.id
    token, _ = create_access_token(user_id, session_id, env.settings)
    return _auth(token), phone, user_id


def _create_order(
    env: HttpAuthEnvironment, client: TestClient, headers: dict[str, str]
) -> tuple[dict, str, str, str]:
    with env.session() as db:
        branch, item, latitude, longitude = _fixture(db)
        branch_id = str(branch.id)
        store_id = str(branch.store_id)
        store_name = branch.store.name
    payload = {
        "branch_id": branch_id,
        "items": [{"item_id": str(item.id), "quantity": 1}],
        "delivery_address": "عمّان - لوحة administración",
        "latitude": latitude,
        "longitude": longitude,
    }
    quote = client.post("/orders/quote", json=payload, headers=headers)
    assert quote.status_code == 200, quote.text
    quote_body = quote.json()
    created = client.post(
        "/orders",
        json=payload,
        headers={
            **headers,
            "Idempotency-Key": f"admin-mgmt:{uuid.uuid4()}",
            "X-Expected-Order-Total": quote_body["total"],
            "X-Quote-Fingerprint": quote_body["quote_fingerprint"],
        },
    )
    assert created.status_code == 201, created.text
    return created.json(), store_id, branch_id, store_name


def test_admin_users_list_search_pagination_and_shape(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    phones = [env.create_verified_user(role_key="customer") for _ in range(3)]
    target = phones[1]

    response = client.get(
        "/admin/users",
        params={"search": target[5:], "offset": 0, "limit": 2},
        headers=admin,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"items", "total", "offset", "limit"}
    assert (body["total"], body["offset"], body["limit"]) == (1, 0, 2)
    item = body["items"][0]
    assert set(item) == USER_ITEM_FIELDS
    assert item["phone_e164"] == target
    assert item["global_role"] == "customer"
    assert isinstance(item["id"], str)
    assert datetime.fromisoformat(item["created_at"])
    assert datetime.fromisoformat(item["phone_verified_at"])

    by_id = client.get(
        "/admin/users", params={"search": _user_id(env, target)}, headers=admin
    )
    assert by_id.status_code == 200
    assert [row["phone_e164"] for row in by_id.json()["items"]] == [target]

    page = client.get("/admin/users", params={"limit": 2}, headers=admin)
    assert page.json()["total"] >= 3
    assert len(page.json()["items"]) == 2

    for params in ({"offset": -1}, {"limit": 0}, {"limit": 101}):
        assert (
            client.get("/admin/users", params=params, headers=admin).status_code == 422
        )


def test_admin_user_detail_combines_store_and_brand_memberships(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    phone = env.create_verified_user(role_key="customer")
    with env.session() as db:
        user = db.scalar(select(User).where(User.phone_e164 == phone))
        assert user is not None
        store = Store(name="Admin detail store", test_data_key=f"detail-{uuid.uuid4()}")
        db.add(store)
        db.flush()
        role = StoreRole(store_id=store.id, key="owner", name="Owner")
        db.add(role)
        db.flush()
        db.add(
            StoreMembership(
                store_id=store.id, user_id=user.id, store_role_id=role.id
            )
        )
        brand = Brand(
            name="Admin detail brand", review_status="approved", is_active=True
        )
        db.add(brand)
        db.flush()
        db.add(
            BrandMembership(
                brand_id=brand.id,
                user_id=user.id,
                role_key="manager",
                status="active",
            )
        )
        db.commit()
        user_id = str(user.id)

    response = client.get(f"/admin/users/{user_id}", headers=admin)
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == USER_ITEM_FIELDS | {"memberships"}
    assert body["phone_e164"] == phone
    store_rows = [row for row in body["memberships"] if row["kind"] == "store"]
    brand_rows = [row for row in body["memberships"] if row["kind"] == "brand"]
    assert len(store_rows) == 1
    assert len(brand_rows) == 1
    assert store_rows[0]["store_role_key"] == "owner"
    assert store_rows[0]["store_role_name"] == "Owner"
    assert store_rows[0]["store_name"] == "Admin detail store"
    assert store_rows[0]["phone_e164"] == phone
    assert brand_rows[0]["brand_name"] == "Admin detail brand"
    assert brand_rows[0]["role_key"] == "manager"
    assert brand_rows[0]["branch_ids"] == []

    missing = client.get(f"/admin/users/{uuid.uuid4()}", headers=admin)
    assert missing.status_code == 404


def test_non_admin_staff_and_anonymous_cannot_use_admin_management(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    customer = env.create_verified_user(role_key="customer")
    order, _store_id, _branch_id, _store_name = _create_order(
        env, client, _login_headers(client, customer)
    )
    staff_phone = env.create_verified_user(role_key="customer")
    with env.session() as db:
        branch, item, _latitude, _longitude = _fixture(db)
        del item
        role = db.scalar(
            select(StoreRole).where(
                StoreRole.store_id == branch.store_id,
                StoreRole.key == "order_staff",
                StoreRole.is_active.is_(True),
            )
        )
        staff = db.scalar(select(User).where(User.phone_e164 == staff_phone))
        assert role is not None and staff is not None
        db.add(
            StoreMembership(
                store_id=branch.store_id,
                user_id=staff.id,
                store_role_id=role.id,
                status="active",
            )
        )
        db.commit()
    staff_headers = _login_headers(client, staff_phone)
    user_id = _user_id(env, staff_phone)

    requests = [
        ("GET", "/admin/users", None),
        ("GET", f"/admin/users/{user_id}", None),
        ("GET", "/admin/orders", None),
        ("GET", f"/admin/orders/{order['id']}", None),
        ("PATCH", f"/admin/orders/{order['id']}/status", {"status": "accepted"}),
    ]
    for method, path, payload in requests:
        denied = client.request(method, path, json=payload, headers=staff_headers)
        assert denied.status_code == 403, (path, denied.text)
        anonymous = client.request(method, path, json=payload)
        assert anonymous.status_code == 401, (path, anonymous.text)


def test_admin_orders_list_filters_pagination_and_detail(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    customer = env.create_verified_user(role_key="customer")
    phone = customer
    customer_headers = _login_headers(client, customer)
    order, store_id, branch_id, store_name = _create_order(
        env, client, customer_headers
    )

    page = client.get("/admin/orders", headers=admin)
    assert page.status_code == 200, page.text
    body = page.json()
    assert set(body) == {"items", "total", "offset", "limit"}
    assert body["total"] >= 1
    item = next(row for row in body["items"] if row["id"] == order["id"])
    assert set(item) == ORDER_ITEM_FIELDS
    assert item["customer_phone"] == phone
    assert item["branch_id"] == branch_id
    assert item["store_id"] == store_id
    assert item["branch_name"]
    assert item["store_name"] == store_name
    assert datetime.fromisoformat(item["created_at"])

    by_phone = client.get("/admin/orders", params={"search": phone}, headers=admin)
    assert by_phone.json()["total"] == 1
    assert by_phone.json()["items"][0]["id"] == order["id"]
    by_order_id = client.get(
        "/admin/orders", params={"search": order["id"]}, headers=admin
    )
    assert by_order_id.json()["total"] == 1
    by_store = client.get(
        "/admin/orders", params={"store_id": store_id}, headers=admin
    )
    assert by_store.json()["total"] >= 1
    assert all(row["store_id"] == store_id for row in by_store.json()["items"])
    pending = client.get("/admin/orders", params={"status": "pending"}, headers=admin)
    assert all(row["status"] == "pending" for row in pending.json()["items"])
    assert (
        client.get("/admin/orders", params={"status": "delivered"}, headers=admin)
        .json()["total"]
        == 0
    )

    bad_status = client.get(
        "/admin/orders", params={"status": "bogus"}, headers=admin
    )
    assert bad_status.status_code == 422
    for params in ({"offset": -1}, {"limit": 0}, {"limit": 101}):
        assert (
            client.get("/admin/orders", params=params, headers=admin).status_code == 422
        )
    assert (
        client.get(
            "/admin/orders", params={"store_id": "nope"}, headers=admin
        ).status_code
        == 422
    )

    detail = client.get(f"/admin/orders/{order['id']}", headers=admin)
    assert detail.status_code == 200, detail.text
    assert set(detail.json()) == set(OrderResponse.model_fields)
    assert detail.json()["id"] == order["id"]
    assert detail.json()["items"] and detail.json()["events"]
    assert all(
        event["actor_user_id"] and event["actor_type"]
        for event in detail.json()["events"]
    )
    # Quote fingerprints live on the quote only; never invent one for an order.
    assert "quote_fingerprint" not in detail.json()
    assert client.get(f"/admin/orders/{uuid.uuid4()}", headers=admin).status_code == 404


def test_admin_status_transition_uses_existing_policy_and_emits_audit(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    admin, admin_phone = _admin_headers(env, client)
    customer = env.create_verified_user(role_key="customer")
    order, _store_id, _branch_id, _store_name = _create_order(
        env, client, _login_headers(client, customer)
    )
    order_id = order["id"]
    admin_id = _user_id(env, admin_phone)

    illegal = client.patch(
        f"/admin/orders/{order_id}/status",
        json={"status": "delivered"},
        headers=admin,
    )
    assert illegal.status_code == 409, illegal.text
    assert (
        client.get(f"/admin/orders/{order_id}", headers=admin).json()["status"]
        == "pending"
    )
    with env.session() as db:
        assert (
            db.scalar(
                select(func.count(AuthAuditLog.id)).where(
                    AuthAuditLog.event_type == "admin.order.status_changed",
                    AuthAuditLog.details.op("->>")("order_id") == order_id,
                )
            )
            == 0
        )

    legal = client.patch(
        f"/admin/orders/{order_id}/status",
        json={"status": "accepted"},
        headers=admin,
    )
    assert legal.status_code == 200, legal.text
    assert legal.json()["status"] == "accepted"
    assert any(
        event["actor_type"] == "admin"
        and event["actor_user_id"] == str(admin_id)
        and event["event_type"] == "status_transition"
        and event["new_status"] == "accepted"
        for event in legal.json()["events"]
    )
    with env.session() as db:
        assert (
            db.scalar(select(Order.status).where(Order.id == uuid.UUID(order_id)))
            == "accepted"
        )
        assert (
            db.scalar(
                select(func.count(OrderEvent.id)).where(
                    OrderEvent.order_id == uuid.UUID(order_id),
                    OrderEvent.actor_type == "admin",
                    OrderEvent.new_status == "accepted",
                )
            )
            == 1
        )
        audit = db.scalar(
            select(AuthAuditLog).where(
                AuthAuditLog.event_type == "admin.order.status_changed",
                AuthAuditLog.details.op("->>")("order_id") == order_id,
            )
        )
        assert audit is not None
        assert audit.actor_user_id == admin_id
        assert audit.details["actor_type"] == "admin"
        assert audit.details["status"] == "accepted"


def test_admin_order_routes_work_in_non_test_environment_with_mfa_admin(
    env_client: tuple[HttpAuthEnvironment, TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env, client = env_client
    admin, admin_phone = _admin_headers(env, client)
    customer = env.create_verified_user(role_key="customer")
    order, store_id, _branch_id, _store_name = _create_order(
        env, client, _login_headers(client, customer)
    )
    order_id = order["id"]
    admin_id = _user_id(env, admin_phone)

    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    page = client.get(
        "/admin/orders",
        params={"search": customer, "status": "pending", "limit": 5, "offset": 0},
        headers=admin,
    )
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 1
    assert page.json()["items"][0]["store_id"] == store_id

    detail = client.get(f"/admin/orders/{order_id}", headers=admin)
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "pending"
    assert detail.json()["items"] and detail.json()["events"]

    patched = client.patch(
        f"/admin/orders/{order_id}/status",
        json={"status": "accepted", "reason": "Production-path proof"},
        headers=admin,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "accepted"
    assert any(
        event["actor_type"] == "admin"
        and event["actor_user_id"] == str(admin_id)
        and event["event_type"] == "status_transition"
        for event in patched.json()["events"]
    )
    with env.session() as db:
        assert (
            db.scalar(
                select(func.count(AuthAuditLog.id)).where(
                    AuthAuditLog.event_type == "admin.order.status_changed",
                    AuthAuditLog.details.op("->>")("order_id") == order_id,
                    AuthAuditLog.actor_user_id == admin_id,
                )
            )
            == 1
        )


def test_admin_order_routes_deny_unauthorized_callers_in_non_test_environment(
    env_client: tuple[HttpAuthEnvironment, TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env, client = env_client
    customer_phone = env.create_verified_user(role_key="customer")
    customer_headers = _login_headers(client, customer_phone)
    order, _store_id, _branch_id, _store_name = _create_order(
        env, client, customer_headers
    )
    staff_phone = env.create_verified_user(role_key="customer")
    with env.session() as db:
        branch, _item, _latitude, _longitude = _fixture(db)
        staff = db.scalar(select(User).where(User.phone_e164 == staff_phone))
        role = db.scalar(
            select(StoreRole).where(
                StoreRole.store_id == branch.store_id,
                StoreRole.key == "order_staff",
                StoreRole.is_active.is_(True),
            )
        )
        assert staff is not None and role is not None
        db.add(
            StoreMembership(
                store_id=branch.store_id,
                user_id=staff.id,
                store_role_id=role.id,
                status="active",
            )
        )
        db.commit()
    staff_headers = _login_headers(client, staff_phone)

    no_mfa, _, _ = _manual_admin_headers(
        env, mfa_verified=False, with_credential=False
    )
    no_credential, _, _ = _manual_admin_headers(
        env, mfa_verified=True, with_credential=False
    )
    revoked, _, _ = _manual_admin_headers(env, revoked=True)
    downgraded, _, downgraded_id = _manual_admin_headers(env)
    with env.session() as db:
        other_role = db.scalar(select(Role).where(Role.key == "customer"))
        target = db.get(User, downgraded_id)
        assert other_role is not None and target is not None
        target.role_id = other_role.id
        db.commit()

    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")
    order_id = order["id"]
    requests = [
        ("GET", "/admin/orders", None),
        ("GET", f"/admin/orders/{order_id}", None),
        ("PATCH", f"/admin/orders/{order_id}/status", {"status": "accepted"}),
    ]
    actors = [
        ("anonymous", None, 401),
        ("customer", customer_headers, 403),
        ("store staff", staff_headers, 403),
        ("password-only admin", no_mfa, 401),
        ("admin without MFA credential", no_credential, 401),
        ("revoked admin session", revoked, 401),
        ("downgraded admin", downgraded, 403),
    ]
    for method, path, payload in requests:
        for label, headers, expected in actors:
            response = client.request(method, path, json=payload, headers=headers)
            assert response.status_code == expected, (label, path, response.text)


def test_admin_status_invalid_transition_in_non_test_environment_has_no_audit(
    env_client: tuple[HttpAuthEnvironment, TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    customer = env.create_verified_user(role_key="customer")
    order, _store_id, _branch_id, _store_name = _create_order(
        env, client, _login_headers(client, customer)
    )
    order_id = order["id"]
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")

    illegal = client.patch(
        f"/admin/orders/{order_id}/status",
        json={"status": "delivered"},
        headers=admin,
    )
    assert illegal.status_code == 409, illegal.text
    assert (
        client.get(f"/admin/orders/{order_id}", headers=admin).json()["status"]
        == "pending"
    )
    with env.session() as db:
        assert (
            db.scalar(
                select(func.count(AuthAuditLog.id)).where(
                    AuthAuditLog.event_type == "admin.order.status_changed",
                    AuthAuditLog.details.op("->>")("order_id") == order_id,
                )
            )
            == 0
        )


def test_admin_status_conflicts_with_pending_cancellation_in_production(
    env_client: tuple[HttpAuthEnvironment, TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    customer = env.create_verified_user(role_key="customer")
    order, _store_id, _branch_id, _store_name = _create_order(
        env, client, _login_headers(client, customer)
    )
    order_id = order["id"]
    with env.session() as db:
        row = db.get(Order, uuid.UUID(order_id))
        assert row is not None
        row.cancel_request_status = "pending"
        db.commit()
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")

    conflict = client.patch(
        f"/admin/orders/{order_id}/status",
        json={"status": "accepted"},
        headers=admin,
    )
    assert conflict.status_code == 409, conflict.text
    with env.session() as db:
        assert (
            db.scalar(select(Order.status).where(Order.id == uuid.UUID(order_id)))
            == "pending"
        )


def test_admin_order_error_handling_in_non_test_environment(
    env_client: tuple[HttpAuthEnvironment, TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")

    invalid_store = client.get(
        "/admin/orders", params={"store_id": "nope"}, headers=admin
    )
    assert invalid_store.status_code == 422
    for params in ({"offset": -1}, {"limit": 0}, {"limit": 101}):
        assert (
            client.get("/admin/orders", params=params, headers=admin).status_code == 422
        )
    assert client.get("/admin/orders/not-a-uuid", headers=admin).status_code == 422
    assert client.get(f"/admin/orders/{uuid.uuid4()}", headers=admin).status_code == 404

    url = f"/admin/orders/{uuid.uuid4()}/status"
    for payload in (
        {"status": "bogus"},
        {"status": "accepted", "unexpected": True},
        {"status": "accepted", "reason": "x" * 501},
    ):
        response = client.patch(url, json=payload, headers=admin)
        assert response.status_code == 422, response.text


def test_admin_order_database_bypass_is_explicit_and_admin_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(scalar=lambda _statement: "sofra_prod")
    admin = SimpleNamespace(global_role=SimpleNamespace(key="admin"))
    customer = SimpleNamespace(global_role=SimpleNamespace(key="customer"))
    order_id = uuid.uuid4()
    monkeypatch.setattr(
        orders_service,
        "_store_order",
        lambda _session, target_id, _actor, _permission="orders.read": SimpleNamespace(
            id=target_id
        ),
    )
    monkeypatch.setattr(
        orders_service,
        "_load_order",
        lambda _session, target_id: SimpleNamespace(id=target_id),
    )
    monkeypatch.setattr(
        orders_service, "order_response", lambda loaded: loaded
    )

    allowed = orders_service.get_store_order(
        session, admin, order_id, enforce_test_database=False
    )
    assert allowed.id == order_id

    with pytest.raises(HTTPException) as denied:
        orders_service.get_store_order(
            session, customer, order_id, enforce_test_database=False
        )
    assert denied.value.status_code == 403

    with pytest.raises(HTTPException) as gated:
        orders_service.get_store_order(session, admin, order_id)
    assert gated.value.status_code == 503


def test_concurrent_admin_status_updates_have_exactly_one_winner(
    test_engine,
) -> None:
    role_ids: dict[str, uuid.UUID] = {}
    with test_engine.begin() as connection:
        db = Session(bind=connection, join_transaction_mode="create_savepoint")
        for key in ("admin", "customer"):
            db.execute(
                insert(Role)
                .values(key=key, name=key.title())
                .on_conflict_do_nothing(index_elements=["key"])
            )
            role_id = db.scalar(select(Role.id).where(Role.key == key))
            assert role_id is not None
            role_ids[key] = role_id

        catalog = (
            db.execute(
                select(
                    Branch.id,
                    Branch.store_id,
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
                .order_by(Branch.created_at, Branch.id, Item.id)
                .limit(1)
            )
        ).one()
        branch_id, store_id, latitude, longitude = catalog
        customer = User(
            phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
            password_hash="fixture-not-a-login-test",
            role_id=role_ids["customer"],
            status="active",
            phone_verified_at=datetime.now(timezone.utc),
        )
        admin = User(
            phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
            password_hash="fixture-not-a-login-test",
            role_id=role_ids["admin"],
            status="active",
            phone_verified_at=datetime.now(timezone.utc),
        )
        db.add_all([customer, admin])
        db.flush()
        key = f"admin-race:{uuid.uuid4()}"
        order = Order(
            customer_id=customer.id,
            branch_id=branch_id,
            store_id=store_id,
            status="pending",
            payment_status="unpaid",
            currency="JOD",
            subtotal=Decimal("2.500"),
            delivery_fee=Decimal("0.250"),
            total=Decimal("2.750"),
            delivery_address="عمّان - اختبار التزامن",
            latitude=Decimal(str(latitude)),
            longitude=Decimal(str(longitude)),
            delivery_location=WKTElement(
                f"POINT({longitude} {latitude})", srid=4326
            ),
            delivery_fee_source="fixture",
            is_test_order=True,
            idempotency_key=key,
            request_hash=hashlib.sha256(key.encode()).hexdigest(),
        )
        db.add(order)
        db.flush()
        order_id, customer_id, admin_id = order.id, customer.id, admin.id
        db.commit()
        db.close()

    barrier = threading.Barrier(2)
    outcomes: list[str] = []
    outcomes_lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        outcome = "unexpected"
        try:
            with Session(test_engine) as db:
                actor = db.get(User, admin_id)
                assert actor is not None
                try:
                    orders_service.update_order_status(
                        db,
                        actor,
                        order_id,
                        "accepted",
                        None,
                        enforce_test_database=False,
                    )
                    db.commit()
                    outcome = "success"
                except HTTPException as exc:
                    db.rollback()
                    outcome = f"http-{exc.status_code}"
        except Exception as exc:  # pragma: no cover - surfaced by assertions
            outcome = f"error-{type(exc).__name__}"
        with outcomes_lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "a status-update thread hung"
    assert sorted(outcomes) == ["http-409", "success"], outcomes

    with test_engine.begin() as db:
        final_status = db.scalar(select(Order.status).where(Order.id == order_id))
        assert final_status == "accepted"
        event_count = db.scalar(
            select(func.count(OrderEvent.id)).where(
                OrderEvent.order_id == order_id,
                OrderEvent.event_type == "status_transition",
                OrderEvent.actor_type == "admin",
                OrderEvent.actor_user_id == admin_id,
                OrderEvent.new_status == "accepted",
            )
        )
        assert event_count == 1
        db.execute(
            NotificationOutbox.__table__.delete().where(
                NotificationOutbox.order_id == order_id
            )
        )
        db.execute(
            OrderEvent.__table__.delete().where(OrderEvent.order_id == order_id)
        )
        db.execute(Order.__table__.delete().where(Order.id == order_id))
        db.execute(User.__table__.delete().where(User.id.in_([customer_id, admin_id])))


def test_admin_audit_log_reader_is_paginated_and_allowlisted(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    actor_phone = env.create_verified_user(role_key="customer")
    actor_id = _user_id(env, actor_phone)
    store_id = uuid.uuid4()
    with env.session() as db:
        for index in range(3):
            record_event(
                db,
                "test.audit.reader",
                actor_user_id=actor_id,
                details={
                    "store_id": str(store_id),
                    "sequence": index,
                    "client_ip": "203.0.113.9",
                },
            )
        db.commit()

    response = client.get(
        "/admin/audit-log",
        params={
            "event_type": "test.audit.reader",
            "actor_user_id": str(actor_id),
            "limit": 2,
            "offset": 0,
        },
        headers=admin,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"items", "total", "offset", "limit"}
    assert (body["total"], body["offset"], body["limit"]) == (3, 0, 2)
    assert len(body["items"]) == 2
    item = body["items"][0]
    assert set(item) == {
        "id",
        "event_type",
        "actor_user_id",
        "subject_user_id",
        "created_at",
        "details",
    }
    assert item["event_type"] == "test.audit.reader"
    assert item["actor_user_id"] == str(actor_id)
    assert item["details"]["store_id"] == str(store_id)
    assert "client_ip" not in item["details"]
    assert "sequence" not in item["details"]
    assert datetime.fromisoformat(item["created_at"])

    second_page = client.get(
        "/admin/audit-log",
        params={"event_type": "test.audit.reader", "limit": 2, "offset": 2},
        headers=admin,
    )
    assert second_page.status_code == 200, second_page.text
    assert len(second_page.json()["items"]) == 1


def test_admin_audit_log_reader_denies_non_admins(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    phone = env.create_verified_user(role_key="customer")
    headers = _login_headers(client, phone)
    response = client.get("/admin/audit-log", headers=headers)
    assert response.status_code == 403, response.text


def test_admin_audit_log_reader_rejects_invalid_pagination(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    admin, _ = _admin_headers(env, client)
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        response = client.get("/admin/audit-log", params=params, headers=admin)
        assert response.status_code == 422, response.text
