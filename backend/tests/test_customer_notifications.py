"""Tests for the customer notification inbox.

The suites run against the disposable PostgreSQL cluster from
``tests.conftest`` (never ``sofra_dev``) and use the same rolled-back
transaction as the other HTTP suites.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import app
from app.models.identity import User
from app.models.notifications import CustomerNotification
from app.services.customer_notifications import (
    record_notification,
    record_order_notification,
)
from tests.test_http_auth import HttpAuthEnvironment, _login


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _token(client: TestClient, phone: str) -> str:
    return _login(client, phone)["access_token"]


def _user_id(env: HttpAuthEnvironment, phone: str) -> uuid.UUID:
    with env.session() as db:
        user_id = db.scalar(select(User.id).where(User.phone_e164 == phone))
    assert user_id is not None
    return user_id


def _seed(
    env: HttpAuthEnvironment,
    user_id: uuid.UUID,
    *,
    dedupe_key: str,
    kind: str = "order.status",
    title: str = "تحديث على طلبك",
    body: str | None = "تغيّرت حالة الطلب.",
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    created_at: datetime | None = None,
) -> uuid.UUID:
    with env.session() as db:
        row = record_notification(
            db,
            user_id=user_id,
            kind=kind,
            title=title,
            body=body,
            entity_type=entity_type,
            entity_id=entity_id,
            dedupe_key=dedupe_key,
            created_at=created_at,
        )
        db.commit()
        return row.id


def _row_count(env: HttpAuthEnvironment, user_id: uuid.UUID) -> int:
    with env.session() as db:
        return int(
            db.scalar(
                select(func.count())
                .select_from(CustomerNotification)
                .where(CustomerNotification.user_id == user_id)
            )
            or 0
        )


def test_inbox_is_owner_scoped(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    alice = env.create_verified_user()
    bob = env.create_verified_user()
    alice_id = _user_id(env, alice)
    bob_id = _user_id(env, bob)
    _seed(env, alice_id, dedupe_key="a-1")
    _seed(env, alice_id, dedupe_key="a-2")
    _seed(env, bob_id, dedupe_key="b-1")

    alice_body = client.get(
        "/notifications", headers=_auth(_token(client, alice))
    ).json()
    bob_body = client.get("/notifications", headers=_auth(_token(client, bob))).json()

    assert alice_body["total"] == 2
    assert alice_body["unread"] == 2
    assert bob_body["total"] == 1
    assert bob_body["unread"] == 1
    assert {item["id"] for item in alice_body["items"]} & {
        item["id"] for item in bob_body["items"]
    } == set()


def test_pagination_is_newest_first_and_stable(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = env.create_verified_user()
    user_id = _user_id(env, phone)
    base = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    ids = [
        _seed(
            env,
            user_id,
            dedupe_key=f"page-{index}",
            created_at=base + timedelta(minutes=index),
        )
        for index in range(5)
    ]
    headers = _auth(_token(client, phone))

    first = client.get("/notifications?limit=2", headers=headers).json()
    second = client.get("/notifications?limit=2&offset=2", headers=headers).json()
    third = client.get("/notifications?limit=2&offset=4", headers=headers).json()

    assert [item["id"] for item in first["items"]] == [str(ids[4]), str(ids[3])]
    assert [item["id"] for item in second["items"]] == [str(ids[2]), str(ids[1])]
    assert [item["id"] for item in third["items"]] == [str(ids[0])]
    # ``total`` describes the whole inbox, not the page.
    assert first["total"] == second["total"] == third["total"] == 5
    assert first["limit"] == 2 and third["offset"] == 4


def test_pagination_bounds_are_validated(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = env.create_verified_user()
    headers = _auth(_token(client, phone))

    assert client.get("/notifications?limit=0", headers=headers).status_code == 422
    assert client.get("/notifications?limit=101", headers=headers).status_code == 422
    assert client.get("/notifications?offset=-1", headers=headers).status_code == 422


def test_unread_count_and_unread_only_filter(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = env.create_verified_user()
    user_id = _user_id(env, phone)
    first = _seed(env, user_id, dedupe_key="unread-1")
    _seed(env, user_id, dedupe_key="unread-2")
    headers = _auth(_token(client, phone))

    assert client.get("/notifications/unread-count", headers=headers).json() == {
        "unread": 2
    }
    client.post(f"/notifications/{first}/read", headers=headers)

    assert client.get("/notifications/unread-count", headers=headers).json() == {
        "unread": 1
    }
    filtered = client.get(
        "/notifications?unread_only=true", headers=headers
    ).json()
    assert filtered["total"] == 1
    assert [item["id"] for item in filtered["items"]] != [str(first)]
    # The badge stays the whole-inbox count even when the list is filtered.
    assert filtered["unread"] == 1


def test_mark_read_is_idempotent_and_persists(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = env.create_verified_user()
    user_id = _user_id(env, phone)
    notification_id = _seed(env, user_id, dedupe_key="read-once")
    headers = _auth(_token(client, phone))

    first = client.post(f"/notifications/{notification_id}/read", headers=headers)
    assert first.status_code == 200
    assert first.json()["read_at"] is not None
    second = client.post(f"/notifications/{notification_id}/read", headers=headers)
    assert second.status_code == 200
    assert second.json()["read_at"] == first.json()["read_at"]

    page = client.get("/notifications", headers=headers).json()
    assert page["unread"] == 0
    assert page["items"][0]["read_at"] is not None


def test_mark_all_read_only_touches_the_caller(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    alice = env.create_verified_user()
    bob = env.create_verified_user()
    alice_id = _user_id(env, alice)
    bob_id = _user_id(env, bob)
    _seed(env, alice_id, dedupe_key="all-a-1")
    _seed(env, alice_id, dedupe_key="all-a-2")
    _seed(env, bob_id, dedupe_key="all-b-1")

    response = client.post(
        "/notifications/read-all", headers=_auth(_token(client, alice))
    )
    assert response.status_code == 200
    assert response.json() == {"unread": 0, "marked": 2}
    again = client.post(
        "/notifications/read-all", headers=_auth(_token(client, alice))
    )
    assert again.json() == {"unread": 0, "marked": 0}

    bob_body = client.get("/notifications", headers=_auth(_token(client, bob))).json()
    assert bob_body["unread"] == 1


def test_foreign_or_unknown_notification_id_is_not_found(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    alice = env.create_verified_user()
    bob = env.create_verified_user()
    alice_id = _user_id(env, alice)
    notification_id = _seed(env, alice_id, dedupe_key="idor")

    response = client.post(
        f"/notifications/{notification_id}/read",
        headers=_auth(_token(client, bob)),
    )
    assert response.status_code == 404
    missing = client.post(
        f"/notifications/{uuid.uuid4()}/read",
        headers=_auth(_token(client, alice)),
    )
    assert missing.status_code == 404

    # Bob's attempt did not mark Alice's notification read.
    alice_body = client.get(
        "/notifications", headers=_auth(_token(client, alice))
    ).json()
    assert alice_body["unread"] == 1


def test_unauthenticated_requests_are_rejected(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    _, client = http_env
    random_id = uuid.uuid4()

    assert client.get("/notifications").status_code == 401
    assert client.get("/notifications/unread-count").status_code == 401
    assert client.post("/notifications/read-all").status_code == 401
    assert client.post(f"/notifications/{random_id}/read").status_code == 401
    assert (
        client.get("/notifications", headers=_auth("not-a-jwt")).status_code == 401
    )


def test_duplicate_event_writes_one_notification(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, _ = http_env
    phone = env.create_verified_user()
    user_id = _user_id(env, phone)
    order = SimpleNamespace(id=uuid.uuid4(), customer_id=user_id)

    with env.session() as db:
        key = f"order-status:{order.id}:preparing"
        first = record_order_notification(
            db,
            order=order,
            event_type="order_status_update",
            status_value="preparing",
            dedupe_key=key,
        )
        second = record_order_notification(
            db,
            order=order,
            event_type="order_status_update",
            status_value="preparing",
            dedupe_key=key,
        )
        first_id, second_id = first.id, second.id
        db.commit()

    assert first_id == second_id
    assert _row_count(env, user_id) == 1


def test_retry_after_rollback_writes_exactly_one_row(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    """A failed attempt leaves nothing; the retry re-creates one row."""

    env, _ = http_env
    phone = env.create_verified_user()
    user_id = _user_id(env, phone)
    order = SimpleNamespace(id=uuid.uuid4(), customer_id=user_id)
    key = f"order-created:{order.id}"

    with env.session() as db:
        record_order_notification(
            db, order=order, event_type="order_created", dedupe_key=key
        )
        db.flush()
        db.rollback()

    assert _row_count(env, user_id) == 0

    with env.session() as db:
        record_order_notification(
            db, order=order, event_type="order_created", dedupe_key=key
        )
        db.commit()
    with env.session() as db:
        record_order_notification(
            db, order=order, event_type="order_created", dedupe_key=key
        )
        db.commit()

    assert _row_count(env, user_id) == 1


def test_order_notification_shape_and_privacy(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = env.create_verified_user()
    user_id = _user_id(env, phone)
    order = SimpleNamespace(id=uuid.uuid4(), customer_id=user_id)
    with env.session() as db:
        record_order_notification(
            db,
            order=order,
            event_type="order_status_update",
            status_value="out_for_delivery",
            dedupe_key=f"order-status:{order.id}:out_for_delivery",
        )
        db.commit()

    body = client.get("/notifications", headers=_auth(_token(client, phone))).json()
    item = body["items"][0]

    assert item["kind"] == "order.out_for_delivery"
    assert item["entity_type"] == "order"
    assert item["entity_id"] == str(order.id)
    assert item["read_at"] is None
    assert item["title"] and item["body"]
    assert datetime.fromisoformat(item["created_at"]).tzinfo is not None
    # No phone number, address, totals or payment data in the visible text.
    assert phone not in item["title"] + (item["body"] or "")
    assert set(item) == {
        "id",
        "kind",
        "title",
        "body",
        "entity_type",
        "entity_id",
        "read_at",
        "created_at",
    }


def test_openapi_matches_the_flutter_client_contract() -> None:
    schema = app.openapi()
    paths = schema["paths"]

    for path in (
        "/notifications",
        "/notifications/unread-count",
        "/notifications/read-all",
        "/notifications/{notification_id}/read",
    ):
        assert path in paths
    assert "get" in paths["/notifications"]
    assert "post" in paths["/notifications/{notification_id}/read"]

    page_ref = paths["/notifications"]["get"]["responses"]["200"]["content"][
        "application/json"
    ]["schema"]["$ref"]
    page = schema["components"]["schemas"][page_ref.rsplit("/", 1)[-1]]
    assert {"items", "unread"} <= set(page["properties"])

    item_ref = page["properties"]["items"]["items"]["$ref"]
    item = schema["components"]["schemas"][item_ref.rsplit("/", 1)[-1]]
    assert {
        "id",
        "kind",
        "title",
        "body",
        "entity_type",
        "entity_id",
        "read_at",
        "created_at",
    } <= set(item["properties"])


def test_dedupe_key_is_required() -> None:
    with pytest.raises(ValueError):
        record_notification(
            None,  # type: ignore[arg-type]
            user_id=uuid.uuid4(),
            kind="order.status",
            title="t",
            dedupe_key="   ",
        )
