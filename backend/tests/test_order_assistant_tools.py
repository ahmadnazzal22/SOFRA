from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.deps import get_current_user, require_test_environment
from app.api.routes import orders as order_routes
from app.api.routes.assistant import router as assistant_router
from app.api.routes.catalog import _test_catalog_enabled
from app.api.routes.orders import router as orders_router
from app.main import app
from app.schemas.catalog import CatalogSearchResponse
from app.schemas.orders import OrderCreateRequest, OrderQuoteResponse
from app.services import assistant_tools
from app.services.orders import (
    _event_actor_type,
    _is_isolated_test_db_name,
    _normalize_idempotency_key,
    _require_test_database,
)


def _customer():
    return SimpleNamespace(
        id=uuid.uuid4(),
        global_role=SimpleNamespace(key="customer"),
    )


def test_assistant_tool_catalog_exposes_only_registered_tool_schemas() -> None:
    definitions = assistant_tools.tool_catalog()

    assert {tool["name"] for tool in definitions} == {
            "search_catalog",
            "search_restaurants",
            "check_delivery",
            "create_order",
                        "track_order",
            "list_customer_orders",
            "list_branch_promotions",
            "get_loyalty_account",
            "start_visa_payment",
            "check_payment_status",
        }
    assert all(tool["input_schema"]["type"] == "object" for tool in definitions)
    paths = app.openapi()["paths"]
    assert "/assistant/tools/execute" in paths
    assert "/orders/quote" in paths
    assert "/orders" in paths
    assert "/orders/{order_id}/status" in paths


def test_order_and_assistant_routes_guard_environment_before_authentication() -> None:
    for route in [*orders_router.routes, *assistant_router.routes]:
        dependencies = route.dependant.dependencies
        assert dependencies[0].call is require_test_environment, route.path
        assert get_current_user in {
            dependency.call for dependency in dependencies
        }, route.path


def test_test_only_route_guard_rejects_non_test_environment(monkeypatch) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")

    with pytest.raises(HTTPException) as error:
        require_test_environment()

    assert error.value.status_code == 503


def test_order_quote_route_delegates_to_server_calculator(monkeypatch) -> None:
    customer = _customer()
    request = OrderCreateRequest(
        branch_id=uuid.uuid4(),
        items=[{"item_id": str(uuid.uuid4()), "quantity": 2}],
        delivery_address="Test address",
        latitude=32.07,
        longitude=36.09,
    )
    expected = OrderQuoteResponse(
        branch_id=request.branch_id,
        currency="JOD",
        subtotal="4.000",
        delivery_fee="1.000",
        total="5.000",
        delivery_fee_source="test_fixture",
        is_test_order=True,
        items=[],
    )
    called = {}

    def quote(session, user, payload):
        called.update(session=session, user=user, payload=payload)
        return expected

    monkeypatch.setattr(order_routes, "quote_order", quote)
    result = order_routes.post_order_quote(request, customer, "session")

    assert result == expected
    assert called == {"session": "session", "user": customer, "payload": request}


def test_order_route_forwards_the_confirmed_server_total(monkeypatch) -> None:
    customer = _customer()
    request = OrderCreateRequest(
        branch_id=uuid.uuid4(),
        items=[{"item_id": str(uuid.uuid4()), "quantity": 1}],
        delivery_address="Test address",
        latitude=32.07,
        longitude=36.09,
    )
    expected_total = Decimal("3.500")
    quote_fingerprint = "quote-fp-123"
    quote_expires_at = datetime(2030, 1, 1, 12, 0)
    called = {}

    def create(
        session,
        user,
        payload,
        idempotency_key,
        quoted_total,
        quote_fingerprint=None,
        quote_expires_at=None,
    ):
        called.update(
            session=session,
            user=user,
            payload=payload,
            idempotency_key=idempotency_key,
            expected_total=quoted_total,
            quote_fingerprint=quote_fingerprint,
            quote_expires_at=quote_expires_at,
        )
        return object()

    monkeypatch.setattr(order_routes, "create_order", create)
    order_routes.post_order(
        request,
        "order-key",
        expected_total,
        quote_fingerprint=quote_fingerprint,
        quote_expires_at=quote_expires_at,
        user=customer,
        session="session",
    )

    assert called == {
        "session": "session",
        "user": customer,
        "payload": request,
        "idempotency_key": "order-key",
        "expected_total": expected_total,
        "quote_fingerprint": quote_fingerprint,
        "quote_expires_at": quote_expires_at,
    }


@pytest.mark.parametrize("path", ["/orders", "/assistant/tools"])
def test_test_only_http_routes_reject_before_auth_or_database(
    monkeypatch, path
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "production")

    response = TestClient(app).get(path)

    assert response.status_code == 503


@pytest.mark.parametrize(
    ("environment", "enabled", "database", "expected"),
    [
        ("test", "1", "sofra_test", True),
        ("production", "1", "sofra_test", False),
        ("test", "1", "sofra_dev", False),
        ("test", "0", "sofra_test", False),
    ],
)
def test_test_catalog_gate_requires_test_environment_and_database(
    monkeypatch, environment, enabled, database, expected
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", environment)
    monkeypatch.setenv("SOFRA_ENABLE_TEST_CATALOG", enabled)
    session = SimpleNamespace(scalar=lambda statement: database)

    assert _test_catalog_enabled(session) is expected


@pytest.mark.parametrize("database", ["sofra_test", "sofra_dev", "other"])
def test_order_database_guard_accepts_only_test_database(database) -> None:
    session = SimpleNamespace(scalar=lambda statement: database)

    if database == "sofra_test":
        _require_test_database(session)
    else:
        with pytest.raises(HTTPException) as error:
            _require_test_database(session)
        assert error.value.status_code == 503


def _guard_session(database, project="", branch=""):
    def scalar(statement):
        sql = str(statement)
        if "neon.project_id" in sql:
            return project
        if "neon.branch_id" in sql:
            return branch
        return database

    return SimpleNamespace(scalar=scalar)


@pytest.mark.parametrize(
    ("database", "expected"),
    [
        ("sofra_test", True),
        ("sofra_test_task73201", True),
        ("neondb", False),
        ("sofra_dev", False),
        ("", False),
        (None, False),
    ],
)
def test_isolated_test_db_name_defaults_to_canonical(monkeypatch, database, expected) -> None:
    monkeypatch.delenv("SOFRA_TEST_DATABASE_NAME", raising=False)

    assert _is_isolated_test_db_name(database) is expected


def test_isolated_test_db_name_honours_configured_name(monkeypatch) -> None:
    monkeypatch.setenv("SOFRA_TEST_DATABASE_NAME", "neondb")

    assert _is_isolated_test_db_name("neondb") is True
    assert _is_isolated_test_db_name("sofra_test") is False
    assert _is_isolated_test_db_name("postgres") is False


def test_isolated_test_db_name_rejects_invalid_configured_name(monkeypatch) -> None:
    monkeypatch.setenv("SOFRA_TEST_DATABASE_NAME", "bad name!")

    assert _is_isolated_test_db_name("bad name!") is False
    assert _is_isolated_test_db_name("sofra_test") is False


def test_order_database_guard_accepts_pinned_neon_test_database(monkeypatch) -> None:
    monkeypatch.setenv("SOFRA_TEST_DATABASE_NAME", "neondb")
    monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", "proj-test")
    monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", "br-test")

    _require_test_database(_guard_session("neondb", "proj-test", "br-test"))


@pytest.mark.parametrize(
    ("project_env", "branch_env", "actual_project", "actual_branch"),
    [
        (None, "br-test", "proj-test", "br-test"),
        ("proj-test", None, "proj-test", "br-test"),
        ("proj-other", "br-test", "proj-test", "br-test"),
        ("proj-test", "br-other", "proj-test", "br-test"),
        ("proj-test", "br-test", "", ""),
        ("proj-test", "br-test", "proj-test", ""),
    ],
)
def test_order_database_guard_fails_closed_without_exact_neon_pin(
    monkeypatch, project_env, branch_env, actual_project, actual_branch
) -> None:
    monkeypatch.setenv("SOFRA_TEST_DATABASE_NAME", "neondb")
    if project_env is None:
        monkeypatch.delenv("SOFRA_TEST_NEON_PROJECT_ID", raising=False)
    else:
        monkeypatch.setenv("SOFRA_TEST_NEON_PROJECT_ID", project_env)
    if branch_env is None:
        monkeypatch.delenv("SOFRA_TEST_NEON_BRANCH_ID", raising=False)
    else:
        monkeypatch.setenv("SOFRA_TEST_NEON_BRANCH_ID", branch_env)

    with pytest.raises(HTTPException) as error:
        _require_test_database(
            _guard_session("neondb", actual_project, actual_branch)
        )
    assert error.value.status_code == 503


@pytest.mark.parametrize(
    ("raw_key", "expected"),
    [
        ("order:client-1", "order:client-1"),
        ("  retry_1  ", "retry_1"),
    ],
)
def test_order_idempotency_keys_are_normalized(raw_key, expected) -> None:
    assert _normalize_idempotency_key(raw_key) == expected


@pytest.mark.parametrize(
    "invalid_key", ["", "  ", "contains space", "bad/key", "x" * 129]
)
def test_order_idempotency_keys_reject_unsupported_characters(invalid_key) -> None:
    with pytest.raises(HTTPException) as error:
        _normalize_idempotency_key(invalid_key)

    assert error.value.status_code == 422


@pytest.mark.parametrize(
    ("role", "expected"),
    [("customer", "customer"), ("admin", "admin"), ("courier", "store")],
)
def test_order_events_preserve_the_actual_actor_category(role, expected) -> None:
    user = SimpleNamespace(global_role=SimpleNamespace(key=role))

    assert _event_actor_type(user) == expected


def test_catalog_tool_returns_validated_database_result(monkeypatch) -> None:
    expected = CatalogSearchResponse(query="برجر", results=[])
    captured = {}

    def search(**kwargs):
        captured.update(kwargs)
        return expected

    monkeypatch.setattr(assistant_tools, "search_public_catalog", search)
    result = assistant_tools.execute_tool(
        session=object(),
        tool_name="search_catalog",
        arguments={"query": "برجر", "city": "الزرقاء"},
        user=_customer(),
    )

    assert result == expected
    assert captured["q"] == "برجر"
    assert captured["city"] == "الزرقاء"
    assert captured["session"] is not None


@pytest.mark.parametrize(
    "arguments",
    [
        {"query": "برجر", "unknown": True},
        {"query": "   "},
        {"latitude": 32.07},
        {"query": "برجر", "latitude": 91, "longitude": 36},
    ],
)
def test_catalog_tool_rejects_invalid_arguments_before_execution(arguments) -> None:
    with pytest.raises(HTTPException) as error:
        assistant_tools.execute_tool(
            session=object(),
            tool_name="search_catalog",
            arguments=arguments,
            user=_customer(),
        )

    assert error.value.status_code == 422


def test_unknown_tool_is_rejected() -> None:
    with pytest.raises(HTTPException) as error:
        assistant_tools.execute_tool(
            session=object(),
            tool_name="not_a_tool",
            arguments={},
            user=_customer(),
        )

    assert error.value.status_code == 404


def test_delivery_tool_passes_only_requested_branch_and_location(monkeypatch) -> None:
    branch_id = uuid.uuid4()
    captured = {}

    def quote(session, requested_branch_id, latitude, longitude):
        captured.update(
            session=session,
            branch_id=requested_branch_id,
            latitude=latitude,
            longitude=longitude,
        )
        return {
            "branch_id": requested_branch_id,
            "distance_m": 120.5,
            "delivery_fee": "1.000",
            "currency": "JOD",
            "is_test_data": True,
            "fee_source": "test_fixture",
        }

    monkeypatch.setattr(assistant_tools, "quote_test_delivery", quote)
    result = assistant_tools.execute_tool(
        session=object(),
        tool_name="check_delivery",
        arguments={
            "branch_id": str(branch_id),
            "latitude": 32.07,
            "longitude": 36.09,
        },
        user=_customer(),
    )

    assert result.branch_id == branch_id
    assert result.is_test_data is True
    assert result.fee_source == "test_fixture"
    assert captured["branch_id"] == branch_id
