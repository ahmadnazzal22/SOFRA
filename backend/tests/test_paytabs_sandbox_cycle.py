"""The complete Visa/PayTabs cycle, driven through the real HTTP API.

The approved gateway for SOFRA is PayTabs (Jordan) and merchant sandbox
credentials are external. To still prove the integration end to end — not just
the adapter in isolation — a loopback HTTP server implements the two PayTabs
endpoints the adapter calls (``/payment/request`` and ``/payment/query``). The
adapter is pointed at it with ``PAYTABS_API_URL``, which is only accepted in the
test environment on a loopback origin.

What is proven here: intent creation with server-computed amount and currency,
hosted checkout URL, one provider call per idempotency key, signed IPN receipt,
provider-query reconciliation before any paid state, order payment status, the
success/failure/cancel/expiry outcomes, duplicate-IPN suppression, signature and
cart/amount mismatch rejection, and COD staying untouched.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import uuid
from collections.abc import Generator
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.finance import FinancePaymentIntent
from app.models.orders import Order
from tests.test_http_auth import HttpAuthEnvironment, _auth, http_env  # noqa: F401

PASSWORD = "correct-horse-battery-staple"
SERVER_KEY = "test-paytabs-server-key"


# --------------------------------------------------------------- fake provider
@pytest.fixture
def paytabs(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[dict[str, Any], None, None]:
    state: dict[str, Any] = {
        "sales": {},
        "status": "P",
        "request_calls": 0,
        "query_calls": 0,
        "query_amount_override": None,
        "query_cart_override": None,
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            return

        def _json(self, payload: dict[str, Any], status: int = 200) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            path = urlsplit(self.path).path
            if path == "/payment/request":
                if self.headers.get("Authorization") != SERVER_KEY:
                    self._json({"message": "unauthorized"}, 401)
                    return
                state["request_calls"] += 1
                tran_ref = f"TST{len(state['sales']) + 1}{uuid.uuid4().hex[:6].upper()}"
                state["sales"][tran_ref] = {
                    "cart_id": payload.get("cart_id"),
                    "amount": payload.get("cart_amount"),
                    "currency": payload.get("cart_currency"),
                    # The customer has not paid yet: the hosted page is issued
                    # in ``pending`` and only the IPN/query settles it.
                    "result": "P",
                }
                status = state["status"]
                state["status"] = "P"
                self._json(
                    {
                        "tran_ref": tran_ref,
                        "cart_id": payload.get("cart_id"),
                        "cart_amount": payload.get("cart_amount"),
                        "cart_currency": payload.get("cart_currency"),
                        "redirect_url": f"http://127.0.0.1/pay/{tran_ref}",
                        "payment_result": {"response_status": status},
                    }
                )
                return
            if path == "/payment/query":
                state["query_calls"] += 1
                tran_ref = payload.get("tran_ref")
                sale = state["sales"].get(tran_ref)
                if sale is None:
                    self._json({"message": "unknown"}, 404)
                    return
                self._json(
                    {
                        "tran_ref": tran_ref,
                        "cart_id": state["query_cart_override"] or sale["cart_id"],
                        "cart_amount": state["query_amount_override"] or sale["amount"],
                        "cart_currency": sale["currency"],
                        "payment_result": {"response_status": sale.get("result", "A")},
                    }
                )
                return
            self._json({"message": "not found"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("PAYTABS_ENABLED", "true")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "12345")
    monkeypatch.setenv("PAYTABS_SERVER_KEY", SERVER_KEY)
    monkeypatch.setenv("PAYTABS_REGION", "jordan")
    monkeypatch.setenv("PAYTABS_API_URL", base)
    state["base"] = base
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def _order_fixture(session) -> tuple[Branch, Item, float, float]:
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


def _create_order(
    env: HttpAuthEnvironment, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, dict[str, str], dict[str, Any]]:
    monkeypatch.setenv("SOFRA_ENABLE_TEST_CATALOG", "1")
    with env.session() as db:
        branch, item, latitude, longitude = _order_fixture(db)
    phone = env.create_verified_user(role_key="customer")
    customer = _login(client, phone)
    payload = {
        "branch_id": str(branch.id),
        "items": [{"item_id": str(item.id), "quantity": 2}],
        "delivery_address": "عمّان - اختبار الدفع",
        "latitude": latitude,
        "longitude": longitude,
    }
    quote = client.post("/orders/quote", json=payload, headers=customer)
    assert quote.status_code == 200, quote.text
    body = quote.json()
    created = client.post(
        "/orders",
        json=payload,
        headers={
            **customer,
            "Idempotency-Key": f"pay:{uuid.uuid4()}",
            "X-Expected-Order-Total": body["total"],
            "X-Quote-Fingerprint": body["quote_fingerprint"],
        },
    )
    assert created.status_code == 201, created.text
    return created.json()["id"], customer, created.json()


def _seed_chart(env: HttpAuthEnvironment) -> None:
    """Provision the ledger chart so a capture can post its journal entry."""
    from app.services.finance.service import FinanceService

    with env.session() as db:
        FinanceService(db, actor="test").seed_chart()
        db.commit()


def _start_visa(
    client: TestClient, order_id: str, customer: dict[str, str], key: str
) -> dict[str, Any]:
    response = client.post(
        "/finance/payment-intents/customer",
        json={"order_id": order_id, "method": "visa", "idempotency_key": key},
        headers=customer,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _ipn(
    client: TestClient,
    *,
    intent_id: str,
    tran_ref: str,
    status: str,
    amount: str | None = None,
    currency: str = "JOD",
    cart_id: str | None = None,
    secret: str = SERVER_KEY,
    provider: dict[str, Any] | None = None,
) -> Any:
    if provider is not None:
        provider["sales"].setdefault(tran_ref, {})
        provider["sales"][tran_ref]["result"] = status
    body = {
        "tran_ref": tran_ref,
        "cart_id": cart_id or intent_id,
        "cart_amount": amount,
        "cart_currency": currency,
        "payment_result": {"response_status": status},
        "tran_date": datetime.now(timezone.utc).isoformat(),
    }
    raw = json.dumps(body, separators=(",", ":")).encode()
    signature = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return client.post(
        "/finance/webhooks/paytabs",
        content=raw,
        headers={"Content-Type": "application/json", "Signature": signature},
    )


# ------------------------------------------------------------------- the cycle
def test_visa_payment_cycle_captures_and_marks_the_order_paid(
    http_env, paytabs, monkeypatch
) -> None:
    env, client = http_env
    _seed_chart(env)
    order_id, customer, order = _create_order(env, client, monkeypatch)
    assert order["payment_status"] == "unpaid"

    key = f"visa:{uuid.uuid4()}"
    started = _start_visa(client, order_id, customer, key)
    intent_id = started["id"]
    assert started["status"] == "pending"
    assert started["provider_code"] == "paytabs"
    assert started["amount"] == order["total"]
    assert started["currency"] == "JOD"
    assert started["checkout_url"].startswith("http://127.0.0.1/pay/")
    tran_ref = started["provider_reference"]
    assert paytabs["request_calls"] == 1

    # The same idempotency key reuses the intent and never opens a second
    # hosted checkout.
    again = _start_visa(client, order_id, customer, key)
    assert again["id"] == intent_id
    assert again["checkout_url"] == started["checkout_url"]
    assert paytabs["request_calls"] == 1

    capture = _ipn(
        client,
        intent_id=intent_id,
        tran_ref=tran_ref,
        status="A",
        amount=order["total"],
        provider=paytabs,
    )
    assert capture.status_code == 200, capture.text
    assert capture.json()["status"] == "processed"

    with env.session() as db:
        intent = db.get(FinancePaymentIntent, uuid.UUID(intent_id))
        assert intent is not None and intent.status == "captured"
        refreshed = db.get(Order, uuid.UUID(order_id))
        assert refreshed is not None and refreshed.payment_status == "paid"

    # A replayed IPN is deduplicated: the event is not applied twice.
    replay = _ipn(
        client,
        intent_id=intent_id,
        tran_ref=tran_ref,
        status="A",
        amount=order["total"],
        provider=paytabs,
    )
    assert replay.status_code == 200
    assert replay.json()["created"] is False
    with env.session() as db:
        refreshed = db.get(Order, uuid.UUID(order_id))
        assert refreshed is not None and refreshed.payment_status == "paid"


@pytest.mark.parametrize("provider_status", ["D", "V", "X"])
def test_non_success_provider_outcomes_do_not_pay_the_order(
    http_env, paytabs, monkeypatch, provider_status: str
) -> None:
    env, client = http_env
    order_id, customer, order = _create_order(env, client, monkeypatch)
    started = _start_visa(client, order_id, customer, f"visa:{uuid.uuid4()}")
    paytabs["sales"][started["provider_reference"]]["result"] = provider_status

    response = _ipn(
        client,
        intent_id=started["id"],
        tran_ref=started["provider_reference"],
        status=provider_status,
        amount=order["total"],
        provider=paytabs,
    )
    assert response.status_code == 200, response.text

    with env.session() as db:
        intent = db.get(FinancePaymentIntent, uuid.UUID(started["id"]))
        assert intent is not None and intent.status == "failed"
        refreshed = db.get(Order, uuid.UUID(order_id))
        assert refreshed is not None and refreshed.payment_status == "unpaid"


def test_unsigned_or_mislabelled_ipn_is_refused(
    http_env, paytabs, monkeypatch
) -> None:
    env, client = http_env
    order_id, customer, order = _create_order(env, client, monkeypatch)
    started = _start_visa(client, order_id, customer, f"visa:{uuid.uuid4()}")

    forged = _ipn(
        client,
        intent_id=started["id"],
        tran_ref=started["provider_reference"],
        status="A",
        amount=order["total"],
        secret="wrong-secret",
    )
    assert forged.status_code == 403

    wrong_cart = _ipn(
        client,
        intent_id=started["id"],
        tran_ref=started["provider_reference"],
        status="A",
        amount=order["total"],
        cart_id=str(uuid.uuid4()),
    )
    assert wrong_cart.status_code in {400, 403, 404, 409, 500}
    with env.session() as db:
        intent = db.get(FinancePaymentIntent, uuid.UUID(started["id"]))
        assert intent is not None and intent.status == "pending"


def test_amount_mismatch_never_pays(http_env, paytabs, monkeypatch) -> None:
    env, client = http_env
    order_id, customer, order = _create_order(env, client, monkeypatch)
    started = _start_visa(client, order_id, customer, f"visa:{uuid.uuid4()}")

    # The signed IPN claims a smaller amount than the stored intent.
    response = _ipn(
        client,
        intent_id=started["id"],
        tran_ref=started["provider_reference"],
        status="A",
        amount="1.000",
    )
    assert response.status_code >= 400
    with env.session() as db:
        intent = db.get(FinancePaymentIntent, uuid.UUID(started["id"]))
        assert intent is not None and intent.status == "pending"
        refreshed = db.get(Order, uuid.UUID(order_id))
        assert refreshed is not None and refreshed.payment_status == "unpaid"


def test_provider_query_mismatch_blocks_capture(http_env, paytabs, monkeypatch) -> None:
    env, client = http_env
    order_id, customer, order = _create_order(env, client, monkeypatch)
    started = _start_visa(client, order_id, customer, f"visa:{uuid.uuid4()}")
    # The signed IPN is valid, but the authoritative provider query reports a
    # different cart amount: no paid state may be derived.
    paytabs["query_amount_override"] = "0.500"

    response = _ipn(
        client,
        intent_id=started["id"],
        tran_ref=started["provider_reference"],
        status="A",
        amount=order["total"],
        provider=paytabs,
    )
    assert response.status_code >= 400
    with env.session() as db:
        intent = db.get(FinancePaymentIntent, uuid.UUID(started["id"]))
        assert intent is not None and intent.status != "captured"


def test_another_customer_cannot_start_payment_for_the_order(
    http_env, paytabs, monkeypatch
) -> None:
    env, client = http_env
    order_id, _, _ = _create_order(env, client, monkeypatch)
    stranger = _login(client, env.create_verified_user(role_key="customer"))
    response = client.post(
        "/finance/payment-intents/customer",
        json={
            "order_id": order_id,
            "method": "visa",
            "idempotency_key": f"visa:{uuid.uuid4()}",
        },
        headers=stranger,
    )
    assert response.status_code == 404


def test_cash_on_delivery_creates_an_intent_without_a_provider_call(
    http_env, paytabs, monkeypatch
) -> None:
    env, client = http_env
    order_id, customer, _ = _create_order(env, client, monkeypatch)
    response = client.post(
        "/finance/payment-intents/customer",
        json={
            "order_id": order_id,
            "method": "cod",
            "idempotency_key": f"cod:{uuid.uuid4()}",
        },
        headers=customer,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["method"] == "cod"
    assert body["checkout_url"] is None
    assert paytabs["request_calls"] == 0


def test_production_environment_refuses_the_loopback_override(
    paytabs, monkeypatch
) -> None:
    from app.services.payments import PayTabsPaymentProvider, PaymentProviderNotConfigured

    monkeypatch.delenv("SOFRA_ENVIRONMENT", raising=False)
    with pytest.raises(PaymentProviderNotConfigured):
        PayTabsPaymentProvider()
