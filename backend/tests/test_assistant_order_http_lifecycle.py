"""Real HTTP customer journey: conversation, quote, confirmation, order.

Every request goes through the actual FastAPI app and the real routers, so the
assistant model boundary, the confirmation token and the order service are all
exercised together.  The database is the shared ``sofra_test`` engine inside the
rolled-back ``http_env`` transaction; the seeded test catalog fixtures are read
only, except where a test deliberately changes a price and then restores it
inside the same transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from sqlalchemy import func, select, update

from app.main import app
from app.models.assistant import AssistantOrderConfirmation
from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.orders import Order
from app.services.assistant_errors import AssistantProviderRateLimited
from app.services.pydantic_ai_assistant_adapter import PydanticAIAssistantAdapter
from tests.test_http_auth import (
    HttpAuthEnvironment,
    _auth,
    _login,
    _register_and_verify,
)


def _available_fixture(session):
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


def _has_tool_return(messages) -> bool:
    return any(
        type(part).__name__ == "ToolReturnPart"
        for message in messages
        for part in getattr(message, "parts", ())
    )


@contextmanager
def _catalog_agent(item_name: str) -> Generator[None, None, None]:
    """Install a real Pydantic AI agent that calls the real search tool."""

    def model_fn(messages, info):
        assert any(tool.name == "search_catalog" for tool in info.function_tools)
        if not _has_tool_return(messages):
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="search_catalog",
                        args={"query": item_name},
                        tool_call_id="http-call-1",
                    )
                ]
            )
        return ModelResponse(parts=[TextPart(f"لقيت {item_name} في الكتالوج.")])

    sentinel = object()
    previous = getattr(app.state, "assistant_model_adapter", sentinel)
    app.state.assistant_model_adapter = PydanticAIAssistantAdapter(
        FunctionModel(model_fn)
    )
    try:
        yield
    finally:
        if previous is sentinel:
            try:
                del app.state.assistant_model_adapter
            except AttributeError:  # pragma: no cover - nothing to remove
                pass
        else:
            app.state.assistant_model_adapter = previous


def _customer_session(
    env: HttpAuthEnvironment, client: TestClient
) -> tuple[dict, dict[str, str]]:
    """Register, verify and log in a customer; return (user, auth headers)."""
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    return user, _auth(tokens["access_token"])


def _payload(
    branch: Branch,
    item: Item,
    latitude: float,
    longitude: float,
    *,
    quantity: int = 2,
    conversation_id: str | None = None,
) -> dict:
    body = {
        "branch_id": str(branch.id),
        "items": [{"item_id": str(item.id), "quantity": quantity}],
        "delivery_address": "شارع المدينة المنورة، عمّان",
        "latitude": latitude,
        "longitude": longitude,
    }
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    return body


def _quote(env, client, headers, payload) -> dict:
    response = client.post(
        "/assistant/orders/quote", json=payload, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def _confirm(env, client, headers, payload, token: str, key: str):
    body = dict(payload)
    body["confirmation_token"] = token
    return client.post(
        "/assistant/orders/confirm",
        json=body,
        headers={**headers, "Idempotency-Key": key},
    )


def _order_count(env, customer_id: str) -> int:
    with env.session() as db:
        return int(
            db.scalar(
                select(func.count())
                .select_from(Order)
                .where(Order.customer_id == uuid.UUID(customer_id))
            )
            or 0
        )


@pytest.fixture
def test_environment(monkeypatch) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")


def test_customer_journey_from_conversation_to_tracked_order(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    user, headers = _customer_session(env, client)
    with env.session() as db:
        branch, _, item, latitude, longitude = _available_fixture(db)
        item_name = item.name

    # 1. Assistant conversation with a real model tool call and grounded answer.
    with _catalog_agent(item_name):
        chat = client.post(
            "/assistant/chat",
            json={"message": f"بدي {item_name}", "locale": "ar-JO"},
            headers=headers,
        )
    assert chat.status_code == 200, chat.text
    turn = chat.json()
    assert turn["tools_used"] == ["search_catalog"]
    assert turn["conversation_id"]
    assert turn["blocks"], "catalog tool results must render grounded blocks"
    assert item_name in turn["answer"]

    # 2. Server-generated quote with a full pricing breakdown.
    payload = _payload(
        branch,
        item,
        latitude,
        longitude,
        conversation_id=turn["conversation_id"],
    )
    quoted = _quote(env, client, headers, payload)
    quote = quoted["quote"]
    assert quote["items"][0]["quantity"] == 2
    assert quote["items"][0]["item_name"] == item_name
    assert Decimal(quote["total"]) == Decimal(quote["subtotal"]) + Decimal(
        quote["delivery_fee"]
    )
    assert quoted["confirmation_token"]
    assert quoted["expires_at"]
    assert quoted["conversation_id"] == turn["conversation_id"]

    # 3. Explicit confirmation consumes the token and creates exactly one order.
    confirmed = _confirm(
        env, client, headers, payload, quoted["confirmation_token"], "http:journey:1"
    )
    assert confirmed.status_code == 201, confirmed.text
    order = confirmed.json()
    assert order["customer_id"] == user["id"]
    assert Decimal(order["total"]) == Decimal(quote["total"])
    assert [line["quantity"] for line in order["items"]] == [2]

    # 4. Replay with the same idempotency key returns the same order.
    replay = _confirm(
        env, client, headers, payload, quoted["confirmation_token"], "http:journey:1"
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["id"] == order["id"]
    assert _order_count(env, order["customer_id"]) == 1

    # 5. Retrieve and track the order over the customer and assistant surfaces.
    fetched = client.get(f"/orders/{order['id']}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["id"] == order["id"]

    tracked = client.post(
        "/assistant/tools/execute",
        json={"tool_name": "track_order", "arguments": {"order_id": order["id"]}},
        headers=headers,
    )
    assert tracked.status_code == 200, tracked.text
    assert tracked.json()["result"]["id"] == order["id"]

    # 6. A different idempotency key cannot mint a second order from one token.
    second = _confirm(
        env, client, headers, payload, quoted["confirmation_token"], "http:journey:2"
    )
    assert second.status_code == 409, second.text
    assert _order_count(env, order["customer_id"]) == 1


def test_confirmation_token_is_bound_to_the_authenticated_customer(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    owner, owner_headers = _customer_session(env, client)
    intruder, intruder_headers = _customer_session(env, client)
    with env.session() as db:
        branch, _, item, latitude, longitude = _available_fixture(db)

    payload = _payload(branch, item, latitude, longitude)
    quoted = _quote(env, client, owner_headers, payload)

    stolen = _confirm(
        env,
        client,
        intruder_headers,
        payload,
        quoted["confirmation_token"],
        "http:intruder:1",
    )
    assert stolen.status_code == 404, stolen.text
    assert _order_count(env, intruder["id"]) == 0


def test_expired_quote_requires_a_new_quote(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    user, headers = _customer_session(env, client)
    with env.session() as db:
        branch, _, item, latitude, longitude = _available_fixture(db)

    payload = _payload(branch, item, latitude, longitude)
    quoted = _quote(env, client, headers, payload)
    with env.session() as db:
        row = db.scalar(
            select(AssistantOrderConfirmation).where(
                AssistantOrderConfirmation.user_id == uuid.UUID(user["id"])
            )
        )
        assert row is not None
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    expired = _confirm(
        env, client, headers, payload, quoted["confirmation_token"], "http:expired:1"
    )
    assert expired.status_code == 409, expired.text
    assert "expired" in expired.json()["detail"].lower()
    assert _order_count(env, user["id"]) == 0

    # The customer must obtain a fresh quote; the new token then succeeds.
    refreshed = _quote(env, client, headers, payload)
    assert refreshed["confirmation_token"] != quoted["confirmation_token"]
    accepted = _confirm(
        env,
        client,
        headers,
        payload,
        refreshed["confirmation_token"],
        "http:expired:2",
    )
    assert accepted.status_code == 201, accepted.text


def test_modified_cart_rejects_the_previous_quote(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    user, headers = _customer_session(env, client)
    with env.session() as db:
        branch, _, item, latitude, longitude = _available_fixture(db)

    payload = _payload(branch, item, latitude, longitude)
    quoted = _quote(env, client, headers, payload)
    modified = _payload(branch, item, latitude, longitude, quantity=3)

    rejected = _confirm(
        env, client, headers, modified, quoted["confirmation_token"], "http:cart:1"
    )
    assert rejected.status_code == 409, rejected.text
    assert "cart" in rejected.json()["detail"].lower()
    assert _order_count(env, user["id"]) == 0


def test_changed_price_invalidates_the_quote_and_requires_renewed_approval(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    user, headers = _customer_session(env, client)
    with env.session() as db:
        branch, branch_item, item, latitude, longitude = _available_fixture(db)
        original_price = branch_item.price
        new_price = original_price + Decimal("1.000")

    payload = _payload(branch, item, latitude, longitude)
    quoted = _quote(env, client, headers, payload)

    with env.session() as db:
        db.execute(
            update(BranchItem)
            .where(BranchItem.id == branch_item.id)
            .values(price=new_price)
        )
        db.commit()

    stale = _confirm(
        env, client, headers, payload, quoted["confirmation_token"], "http:price:1"
    )
    assert stale.status_code == 409, stale.text
    assert "quote" in stale.json()["detail"].lower()
    assert _order_count(env, user["id"]) == 0

    renewed = _quote(env, client, headers, payload)
    assert Decimal(renewed["quote"]["total"]) == Decimal(
        renewed["quote"]["subtotal"]
    ) + Decimal(renewed["quote"]["delivery_fee"])
    assert Decimal(renewed["quote"]["total"]) > Decimal(quoted["quote"]["total"])

    approved = _confirm(
        env,
        client,
        headers,
        payload,
        renewed["confirmation_token"],
        "http:price:2",
    )
    assert approved.status_code == 201, approved.text
    assert Decimal(approved.json()["total"]) == Decimal(renewed["quote"]["total"])

    with env.session() as db:
        db.execute(
            update(BranchItem)
            .where(BranchItem.id == branch_item.id)
            .values(price=original_price)
        )
        db.commit()


def test_confirmation_without_a_token_is_rejected(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    user, headers = _customer_session(env, client)
    with env.session() as db:
        branch, _, item, latitude, longitude = _available_fixture(db)

    payload = _payload(branch, item, latitude, longitude)
    response = client.post(
        "/assistant/orders/confirm",
        json=payload,
        headers={**headers, "Idempotency-Key": "http:missing-token"},
    )
    assert response.status_code == 422, response.text
    assert _order_count(env, user["id"]) == 0


def test_generic_tool_endpoint_cannot_create_an_order(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    user, headers = _customer_session(env, client)
    with env.session() as db:
        branch, _, item, latitude, longitude = _available_fixture(db)

    response = client.post(
        "/assistant/tools/execute",
        json={
            "tool_name": "create_order",
            "arguments": _payload(branch, item, latitude, longitude),
        },
        headers=headers,
    )
    assert response.status_code == 404, response.text
    assert _order_count(env, user["id"]) == 0


def test_exhausted_provider_quota_fails_closed_over_http(
    http_env: tuple[HttpAuthEnvironment, TestClient],
    test_environment: None,
) -> None:
    env, client = http_env
    user, headers = _customer_session(env, client)

    class _RateLimitedAdapter:
        provider_name = "openai-compatible"

        def complete(self, *args, **kwargs):
            raise AssistantProviderRateLimited("quota exhausted")

    sentinel = object()
    previous = getattr(app.state, "assistant_model_adapter", sentinel)
    app.state.assistant_model_adapter = _RateLimitedAdapter()
    try:
        response = client.post(
            "/assistant/chat",
            json={"message": "بدي شاورما", "locale": "ar-JO"},
            headers=headers,
        )
    finally:
        if previous is sentinel:
            del app.state.assistant_model_adapter
        else:
            app.state.assistant_model_adapter = previous

    assert response.status_code == 429, response.text
    assert response.headers["Retry-After"] == "60"
    assert "quota" in response.json()["detail"].lower()
    with env.session() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(Order)
                .where(Order.customer_id == uuid.UUID(user["id"]))
            )
            == 0
        )
