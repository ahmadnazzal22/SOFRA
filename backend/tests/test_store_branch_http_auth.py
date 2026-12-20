from __future__ import annotations

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models.catalog import Branch, Brand
from app.models.identity import User
from app.models.stores import Store, StoreMembership, StoreRole
from app.services.store_provisioning import provision_store_roles
from tests.test_http_auth import (
    HttpAuthEnvironment,
    _auth,
    _login,
    _register_and_verify,
)


def _register_and_login(
    env: HttpAuthEnvironment, client: TestClient
) -> tuple[str, str]:
    _register_and_verify(env, client)
    phone = env._phones[-1]
    login = _login(client, phone)
    return phone, login["access_token"]


def _branch_count(env: HttpAuthEnvironment, store_id: uuid.UUID) -> int:
    session = env.session()
    try:
        return session.query(Branch).filter(Branch.store_id == store_id).count()
    finally:
        session.close()


def _user_by_phone(env: HttpAuthEnvironment, phone: str) -> User | None:
    session = env.session()
    try:
        return session.scalar(select(User).where(User.phone_e164 == phone))
    finally:
        session.close()


def _provision_owner(env: HttpAuthEnvironment, store_id: uuid.UUID, phone: str) -> None:
    session = env.session()
    try:
        store = session.get(Store, store_id)
        assert store is not None
        user = session.scalar(select(User).where(User.phone_e164 == phone))
        assert user is not None
        provision_store_roles(session, store.id)
        owner_role = session.scalar(
            select(StoreRole).where(
                StoreRole.store_id == store.id, StoreRole.key == "owner"
            )
        )
        assert owner_role is not None
        session.add(
            StoreMembership(
                store_id=store.id,
                user_id=user.id,
                store_role_id=owner_role.id,
                status="active",
            )
        )
        session.commit()
    finally:
        session.close()


def _provision_menu_staff(
    env: HttpAuthEnvironment, store_id: uuid.UUID, phone: str
) -> None:
    session = env.session()
    try:
        store = session.get(Store, store_id)
        assert store is not None
        user = session.scalar(select(User).where(User.phone_e164 == phone))
        assert user is not None
        provision_store_roles(session, store.id)
        menu_role = session.scalar(
            select(StoreRole).where(
                StoreRole.store_id == store.id, StoreRole.key == "menu_staff"
            )
        )
        assert menu_role is not None
        session.add(
            StoreMembership(
                store_id=store.id,
                user_id=user.id,
                store_role_id=menu_role.id,
                status="active",
            )
        )
        session.commit()
    finally:
        session.close()


def _create_store_and_brand(
    env: HttpAuthEnvironment,
) -> tuple[uuid.UUID, uuid.UUID]:
    session = env.session()
    try:
        store = Store(name="HTTP Test Store", is_active=True)
        session.add(store)
        session.flush()
        brand = Brand(name="HTTP Test Brand", review_status="draft", is_active=False)
        session.add(brand)
        session.flush()
        session.commit()
        return store.id, brand.id
    finally:
        session.close()


def test_store_branch_creation_route_registered() -> None:
    from app.main import app

    paths = app.openapi()["paths"]
    assert "/stores/{store_id}/branches" in paths
    assert "post" in paths["/stores/{store_id}/branches"]


def test_http_branch_create_authorized_owner(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone, token = _register_and_login(env, client)
    store_id, brand_id = _create_store_and_brand(env)
    _provision_owner(env, store_id, phone)

    response = client.post(
        f"/stores/{store_id}/branches",
        json={
            "brand_id": str(brand_id),
            "name": "HTTP Branch",
            "timezone_name": "Asia/Amman",
            "address": "HTTP Test Address",
            "latitude": 31.95,
            "longitude": 35.91,
        },
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["name"] == "HTTP Branch"
    assert body["address"] == "HTTP Test Address"


def test_http_branch_create_unauthenticated(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    _, client = http_env
    response = client.post(
        f"/stores/{uuid.uuid4()}/branches",
        json={
            "brand_id": str(uuid.uuid4()),
            "name": "X",
            "timezone_name": "Asia/Amman",
        },
    )
    assert response.status_code == 401


def test_http_branch_create_no_permission(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone, token = _register_and_login(env, client)
    store_id, brand_id = _create_store_and_brand(env)
    _provision_menu_staff(env, store_id, phone)

    response = client.post(
        f"/stores/{store_id}/branches",
        json={
            "brand_id": str(brand_id),
            "name": "No Perm Branch",
            "timezone_name": "Asia/Amman",
        },
        headers=_auth(token),
    )
    assert response.status_code == 403, response.text


def test_http_branch_create_cross_store(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone, token = _register_and_login(env, client)
    store_a_id, _ = _create_store_and_brand(env)
    store_b_id, brand_b_id = _create_store_and_brand(env)
    _provision_owner(env, store_a_id, phone)

    before = _branch_count(env, store_b_id)
    response = client.post(
        f"/stores/{store_b_id}/branches",
        json={
            "brand_id": str(brand_b_id),
            "name": "Cross Store Branch",
            "timezone_name": "Asia/Amman",
        },
        headers=_auth(token),
    )
    assert response.status_code == 403, response.text
    after = _branch_count(env, store_b_id)
    assert after == before


def test_http_branch_create_revoked_membership(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone, token = _register_and_login(env, client)
    store_id, brand_id = _create_store_and_brand(env)
    _provision_owner(env, store_id, phone)

    session = env.session()
    try:
        membership = session.scalar(
            select(StoreMembership).where(
                StoreMembership.store_id == store_id,
                StoreMembership.user_id == _user_by_phone(env, phone).id,  # type: ignore[union-attr]
            )
        )
        assert membership is not None
        membership.status = "revoked"
        session.commit()
    finally:
        session.close()

    response = client.post(
        f"/stores/{store_id}/branches",
        json={
            "brand_id": str(brand_id),
            "name": "Revoked Branch",
            "timezone_name": "Asia/Amman",
        },
        headers=_auth(token),
    )
    assert response.status_code == 403, response.text


def test_http_branch_create_invalid_data(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone, token = _register_and_login(env, client)
    store_id, brand_id = _create_store_and_brand(env)
    _provision_owner(env, store_id, phone)

    before_count = _branch_count(env, store_id)
    response = client.post(
        f"/stores/{store_id}/branches",
        json={
            "brand_id": str(brand_id),
            "name": "Invalid Branch",
            "timezone_name": "Invalid/Zone",
        },
        headers=_auth(token),
    )
    assert response.status_code == 422, response.text
    after_count = _branch_count(env, store_id)
    assert after_count == before_count