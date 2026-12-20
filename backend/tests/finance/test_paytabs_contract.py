from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("httpx", reason="FastAPI TestClient needs httpx")

from fastapi.testclient import TestClient  # noqa: E402
from geoalchemy2.elements import WKTElement  # noqa: E402
from sqlalchemy import func, select, text  # noqa: E402
from sqlalchemy.dialects.postgresql import insert  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

from app.api.deps import get_current_user, get_db  # noqa: E402
from app.db.session import create_test_database_engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.catalog import Branch, Brand  # noqa: E402
from app.models.finance import (  # noqa: E402
    FinanceAuditLog,
    FinanceCommission,
    FinanceJournalEntry,
    FinanceJournalLine,
    FinancePaymentIntent,
    FinancePaymentStatusEvent,
    FinanceRefund,
    FinanceWebhookEvent,
)
from app.models.identity import Role, User  # noqa: E402
from app.models.orders import Order  # noqa: E402
from app.models.stores import Store, StoreMembership, StoreRole  # noqa: E402
from app.services.authorization import (  # noqa: E402
    require_store_permission as original_require_store_permission,
)
from app.services.finance import permissions as finance_permissions  # noqa: E402
from app.services.finance.policy import PolicyRequired  # noqa: E402
from app.services.finance.service import FinanceService  # noqa: E402
from app.services.finance.webhooks import (  # noqa: E402
    PAYTABS_ADAPTER,
)
from app.services.payments import (  # noqa: E402
    PaymentIntent,
    PaymentIntentRequest,
    PaymentProviderError,
    ProviderRefund,
)
from tests.ephemeral_postgres import ephemeral_test_database  # noqa: E402

NOW = datetime.now(timezone.utc)
WEBHOOK_SECRET = "local-paytabs-webhook-secret"
# Fields a scripted provider query may override on a created intent; staging
# also carries test-only keys (intent_id, order_id) that are not provider data.
_PAYMENT_INTENT_FIELDS = frozenset(
    {
        "provider_reference",
        "status",
        "checkout_url",
        "amount",
        "currency",
        "cart_id",
        "order_reference",
        "idempotency_key",
    }
)


def _hmac_sha256(raw_body: bytes) -> str:
    """HMAC-SHA256 hex over the raw body, as PayTabsWebhookAdapter.verify does."""
    import hashlib
    import hmac as _hmac

    return _hmac.new(
        WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()


class ScriptedPayTabs:
    """In-memory provider with a fixed script; performs zero HTTP requests."""

    provider_code = "paytabs"
    checkout_url = "https://paytabs.invalid/hosted-checkout"

    def __init__(self) -> None:
        self.created: list[PaymentIntentRequest] = []
        self.queried: list[str] = []
        self.captures: list[Any] = []
        self._responses: dict[str, PaymentIntent] = {}
        self.refund_requests: list[dict[str, Any]] = []
        self.refund_queries: list[str] = []
        self.refund_responses: dict[str, ProviderRefund] = {}
        self.refund_status = "succeeded"
        self.refund_error: BaseException | None = None
        self.refund_query_errors: dict[str, BaseException] = {}
        self.refund_overrides: dict[str, Any] = {}
        self._staged: dict[str, Any] = {}

    # -- provider seam

    def stage(
        self,
        reference: str,
        *,
        status: str = "captured",
        cart_id: Any = None,
        **kwargs: Any,
    ) -> None:
        """Record a scripted provider transaction, pending or captured."""
        self._staged[reference] = {
            "status": status,
            "cart_id": str(cart_id) if cart_id is not None else None,
            "kwargs": kwargs,
        }

    def _intent_by_reference(self, reference: str) -> Any:
        return self._responses.get(reference)

    def _response_for(self, reference: str) -> PaymentIntent:
        """Return the scripted response for *reference* (raises when unknown)."""
        if reference in self._staged:
            raise PaymentProviderError(
                f"PayTabs query failed: unknown reference {reference}"
            )
        return self._responses[reference]

    def create_intent(self, request: PaymentIntentRequest) -> PaymentIntent:
        intent = PaymentIntent(
            provider_reference=f"po_ref_{request.intent_id}",
            status="pending",
            checkout_url=self.checkout_url,
            amount=request.amount,
            currency=request.currency,
            cart_id=str(request.intent_id),
            idempotency_key=request.idempotency_key,
        )
        self.created.append(request)
        self._responses[str(request.intent_id)] = intent
        return intent

    def get_intent(self, provider_reference: str) -> PaymentIntent:
        """Return the scripted provider state for *provider_reference*.

        Staging only overrides a reference this provider actually created:
        the staged status/amount/cart is what a provider query then reports
        (a capture, a failure, or a disagreed amount). A staged reference that
        ``create_intent`` never issued stays a provider-side absence, so a
        capture can never settle an intent it cannot prove exists.
        """
        self.queried.append(provider_reference)
        for intent in self._responses.values():
            if intent.provider_reference != provider_reference:
                continue
            staged = self._staged.get(provider_reference)
            if staged is None:
                return intent
            overrides = {
                key: value
                for key, value in staged["kwargs"].items()
                if key in _PAYMENT_INTENT_FIELDS and value is not None
            }
            overrides["status"] = staged["status"]
            if staged["cart_id"] is not None:
                overrides["cart_id"] = staged["cart_id"]
            return replace(intent, **overrides)
        raise PaymentProviderError(
            f"PayTabs query failed: unknown reference {provider_reference}"
        )

    def refund_intent(
        self,
        *,
        provider_reference: str,
        amount: Decimal,
        currency: str,
        reason: str = "",
        cart_id: str = "",
    ) -> ProviderRefund:
        self.refund_requests.append(
            {
                "provider_reference": provider_reference,
                "amount": amount,
                "currency": currency,
                "reason": reason,
                "cart_id": cart_id,
            }
        )
        if self.refund_error is not None:
            raise self.refund_error
        refund = ProviderRefund(
            provider_reference=f"paytabs-refund-{len(self.refund_requests)}",
            status=self.refund_status,
            amount=amount,
            currency=currency,
            original_reference=provider_reference,
            cart_id=cart_id,
            # A declined refund carries the provider's own decline code, which
            # the service must persist instead of its generic fallback.
            failure_code=(
                "paytabs_declined" if self.refund_status == "failed" else ""
            ),
        )
        if self.refund_overrides:
            refund = replace(refund, **self.refund_overrides)
        self.refund_responses[refund.provider_reference] = refund
        return refund

    def restage_refund(self, provider_reference: str, **overrides: Any) -> None:
        """Change what a provider refund query reports for *provider_reference*."""
        base = self.refund_responses.get(provider_reference) or ProviderRefund(
            provider_reference=provider_reference,
            status="pending",
            currency="JOD",
        )
        self.refund_responses[provider_reference] = replace(base, **overrides)

    def get_refund(self, provider_reference: str) -> ProviderRefund:
        self.refund_queries.append(provider_reference)
        error = self.refund_query_errors.get(provider_reference)
        if error is not None:
            raise error
        staged = self.refund_responses.get(provider_reference)
        if staged is not None:
            return staged
        raise PaymentProviderError(
            f"PayTabs refund query failed: unknown reference {provider_reference}"
        )


@pytest.fixture()
def paytabs_engine() -> Generator[Any, None, None]:
    """Give committed contract rows their own disposable cluster.

    These tests deliberately commit (including the concurrent webhook race), so
    they must not share the session ``test_engine`` with rolled-back suites.
    """
    with ephemeral_test_database():
        engine = create_test_database_engine(poolclass=NullPool)
        try:
            yield engine
        finally:
            engine.dispose()


@pytest.fixture()
def paytabs(paytabs_engine: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    factory = sessionmaker(bind=paytabs_engine, expire_on_commit=False)
    provider = ScriptedPayTabs()
    suffix = uuid.uuid4().hex[:8]

    with factory() as db:
        FinanceService(db, actor="paytabs-fixture").seed_chart()
        db.execute(
            insert(Role)
            .values(key="customer", name="Customer")
            .on_conflict_do_nothing(index_elements=["key"])
        )
        db.flush()
        customer_role = db.scalar(select(Role).where(Role.key == "customer"))
        assert customer_role is not None
        customer = User(
            phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
            password_hash="fixture-not-a-login-test",
            role_id=customer_role.id,
            status="active",
            phone_verified_at=NOW,
        )
        db.add(customer)
        db.flush()
        store = Store(name=f"PayTabs Store {suffix}")
        db.add(store)
        db.flush()
        owner_role = StoreRole(
            store_id=store.id, key="owner", name="Owner", is_active=True
        )
        db.add(owner_role)
        db.flush()
        owner = User(
            phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
            password_hash="fixture-not-a-login-test",
            role_id=customer_role.id,
            status="active",
            phone_verified_at=NOW,
        )
        db.add(owner)
        db.flush()
        db.add(
            StoreMembership(
                store_id=store.id,
                user_id=owner.id,
                store_role_id=owner_role.id,
                status="active",
            )
        )
        db.flush()
        owner_id = owner.id
        brand = Brand(name=f"PayTabs Brand {suffix}", is_active=True)
        db.add(brand)
        db.flush()
        branch = Branch(
            brand_id=brand.id,
            store_id=store.id,
            name=f"PayTabs Branch {suffix}",
            timezone_name="Asia/Amman",
            is_test_data=True,
            data_verification_status="test_fixture",
            review_status="approved",
        )
        db.add(branch)
        db.flush()
        customer_id, store_id, branch_id = customer.id, store.id, branch.id
        order = Order(
            customer_id=customer_id,
            branch_id=branch_id,
            store_id=store_id,
            status="pending",
            payment_status="unpaid",
            total=Decimal("10.000"),
            subtotal=Decimal("10.000"),
            delivery_fee=Decimal("0.000"),
            delivery_fee_source="manual",
            idempotency_key=f"fixture-order-{uuid.uuid4().hex[:8]}",
            request_hash="fixture-request-hash",
            delivery_address="Test order delivery",
            latitude=Decimal("31.95"),
            longitude=Decimal("35.91"),
            delivery_location=WKTElement("POINT(35.91 31.95)", 4326),
            currency="JOD",
        )
        db.add(order)
        db.flush()
        order_id = order.id
        db.commit()

    customer_actor = SimpleNamespace(
        id=customer_id, global_role=SimpleNamespace(key="customer")
    )
    store_actor = SimpleNamespace(
        id=uuid.uuid4(), global_role=SimpleNamespace(key="store_staff")
    )
    owner_actor = SimpleNamespace(
        id=owner_id, global_role=SimpleNamespace(key="customer")
    )
    admin_actor = SimpleNamespace(
        id=uuid.uuid4(), global_role=SimpleNamespace(key="admin")
    )
    state: dict[str, Any] = {"actor": store_actor, "order_id": order_id}
    env = PayTabsEnv(
        factory=factory,
        client=None,  # type: ignore[arg-type]
        provider=provider,
        customer_id=customer_id,
        store_id=store_id,
        branch_id=branch_id,
        customer_actor=customer_actor,
        store_actor=store_actor,
        owner_actor=owner_actor,
        admin_actor=admin_actor,
        _state=state,
        _order_id=order_id,
    )

    monkeypatch.setattr(
        finance_permissions, "require_store_permission", lambda *a, **k: None
    )
    # The route now delegates to FinanceService, so patching the service is
    # sufficient; there is no second provider entrypoint left in the route.
    monkeypatch.setattr(
        "app.services.finance.service.get_payment_provider", lambda: provider
    )
    monkeypatch.setenv("PAYTABS_SERVER_KEY", WEBHOOK_SECRET)
    monkeypatch.setenv("PAYTABS_ENABLED", "true")
    monkeypatch.setenv("PAYTABS_PROFILE_ID", "123456")
    monkeypatch.setenv("PAYTABS_REGION", "jordan")

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = lambda: state["actor"]
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            env.client = client
            yield env
    finally:
        app.dependency_overrides.clear()



@dataclass
class PayTabsEnv:
    """Fixture wiring: provider seam, dependency overrides and live TestClient."""

    factory: Any
    client: Any
    provider: Any
    customer_id: uuid.UUID
    store_id: uuid.UUID
    branch_id: uuid.UUID
    customer_actor: Any
    store_actor: Any
    owner_actor: Any
    admin_actor: Any
    _state: dict[str, Any]
    _order_id: uuid.UUID

    def checkout_url(self, cart_id: str) -> str:
        return "https://paytabs.invalid/hosted-checkout"

    def direct_intent(self, order_id: uuid.UUID, key: str) -> Any:
        """Create a stored intent without touching the provider."""
        with self.factory() as db:
            order = db.get(Order, order_id)
            assert order is not None
            intent = FinancePaymentIntent(
                order_id=order_id,
                customer_id=order.customer_id,
                store_id=order.store_id,
                amount=Decimal("10.000"),
                currency="JOD",
                method="online",
                status="pending",
                provider_code="paytabs",
                idempotency_key=key,
                metadata_json={},
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
            )
            db.add(intent)
            db.commit()
            db.refresh(intent)
            return intent

    def stage_webhook(
        self,
        reference: str,
        *,
        intent_id: uuid.UUID,
        order_id: uuid.UUID,
        cart_id: uuid.UUID | None = None,
        **kwargs: Any,
    ) -> None:
        """Load a capture/refund event into the scripted provider and post it."""
        self.provider.stage(reference, status="captured", **kwargs)
        body = _webhook_body(
            tran_ref=reference,
            intent_id=intent_id,
            order_id=order_id,
            cart_id=cart_id,
        )
        self.client.post(
            "/finance/webhooks/paytabs",
            content=body,
            headers={"Signature": _hmac_sha256(body)},
        )

    def use_customer(self) -> None:
        """Switch the authenticated actor to the store's customer."""
        self._state["actor"] = self.customer_actor

    def use_store(self) -> None:
        """Switch the authenticated actor back to the store member."""
        self._state["actor"] = self.store_actor

    def use_owner(self) -> None:
        """Switch the authenticated actor to the store owner."""
        self._state["actor"] = self.owner_actor

    def use_admin(self) -> None:
        """Switch the authenticated actor to a platform finance admin."""
        self._state["actor"] = self.admin_actor

    def order(self, total: str | None = None) -> uuid.UUID:
        """Return the fixture cart, or create a fresh order for *total*."""
        if total is None:
            return self._order_id
        with self.factory() as db:
            order = Order(
                customer_id=self.customer_id,
                branch_id=self.branch_id,
                store_id=self.store_id,
                status="pending",
                payment_status="unpaid",
                total=Decimal(total),
                subtotal=Decimal(total),
                delivery_fee=Decimal("0.000"),
                delivery_fee_source="manual",
                idempotency_key=f"fixture-order-{uuid.uuid4().hex[:8]}",
                request_hash="fixture-request-hash",
                delivery_address="Test order delivery",
                latitude=Decimal("31.95"),
                longitude=Decimal("35.91"),
                delivery_location=WKTElement("POINT(35.91 31.95)", 4326),
                currency="JOD",
            )
            db.add(order)
            db.commit()
            return order.id

    def start_visa(self, order_id: uuid.UUID, key: str) -> dict[str, Any]:
        """Submit a fresh checkout for *order_id* and return the created intent."""
        with self.factory() as db:
            service = FinanceService(db, actor="paytabs-test")
            intent, result = service.start_visa_payment(
                order_id=order_id,
                idempotency_key=key,
                customer_id=self.customer_id,
            )
            db.commit()
            # The durable column is authoritative: a provider reference that
            # was recovered after the checkout call lives only there.
            reference = str(
                (intent.metadata_json or {}).get("provider_reference")
                or intent.provider_reference
                or ""
            )
            checkout_url = (result.checkout_url if result else "") or (
                (intent.metadata_json or {}).get("checkout_url") or ""
            )
            return {
                "id": str(intent.id),
                "checkout_url": checkout_url,
                "provider_reference": reference,
                "provider_reference_from_db": str(
                    intent.provider_reference or ""
                ),
                "metadata_json": intent.metadata_json or {},
            }

    def capture(self, intent_id: uuid.UUID, cart_id: uuid.UUID, tran_ref: str, **kwargs: Any) -> Any:
        """POST a verified capture webhook (reuses the shared webhook builder)."""
        return self._post_webhook(intent_id=intent_id, cart_id=cart_id, tran_ref=tran_ref, **kwargs)

    def submit_refund(
        self,
        *,
        refund_id: uuid.UUID,
        cart_id: uuid.UUID,
        amount: str,
        reason: str | None = None,
        actor: Any | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """POST the refund endpoint with the fixture's auth/DB overrides."""
        from app.api.deps import get_current_user, get_db

        body: dict[str, Any] = {
            "cart_id": str(cart_id),
            "amount": amount,
        }
        if reason is not None:
            body["reason"] = reason
        app.dependency_overrides[get_current_user] = actor or self.store_actor

        def _db():
            db = self.factory()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = _db
        try:
            r = self.client.post(f"/api/v1/finance/refunds/{refund_id}", json=body)
            return r.status_code, r.json() if r.content else {}
        finally:
            app.dependency_overrides.clear()




def _webhook_body(
    *,
    tran_ref: str,
    intent_id: uuid.UUID,
    order_id: uuid.UUID,
    response_status: str = "A",
    amount: str = "10.000",
    currency: str = "JOD",
    sequence: int = 1,
    cart_id: uuid.UUID | str | None = None,
    intent_field: str | None = "cart_id",
    tran_date: datetime | None = None,
) -> bytes:
    body = {
        "tran_ref": tran_ref,
        "cart_id": str(cart_id if cart_id is not None else intent_id),
        "cart_amount": amount,
        "cart_currency": currency,
        "cart_description": f"SOFRA order {order_id} intent {intent_id}",
        "payment_result": {"response_status": response_status},
        "sequence": sequence,
        # Fresh per call: replay tests must not flake after 300 seconds.
        "tran_date": (
            tran_date or datetime.now(timezone.utc)
        ).isoformat(),
    }
    if intent_field is not None and intent_field != "cart_id":
        # PayTabs-signing adapters bind cart_id only; a canonical adapter may
        # carry the intent id under its own name.
        body["payment_intent_id"] = intent_field
    return json.dumps(body, separators=(",", ":")).encode("utf-8")


def _post_webhook(
    env: PayTabsEnv, body: bytes, *, signature: str | None = None
) -> Any:
    headers = {}
    if signature is not None:
        headers["Signature"] = signature
    return env.client.post("/finance/webhooks/paytabs", content=body, headers=headers)


def _journal_state(factory: Any, intent_id: uuid.UUID) -> tuple[int, int]:
    with factory() as db:
        entries = db.scalar(
            select(func.count())
            .select_from(FinanceJournalEntry)
            .where(FinanceJournalEntry.source_id == str(intent_id))
        )
        lines = db.scalar(
            select(func.count())
            .select_from(FinanceJournalLine)
            .join(
                FinanceJournalEntry,
                FinanceJournalEntry.id == FinanceJournalLine.transaction_id,
            )
            .where(FinanceJournalEntry.source_id == str(intent_id))
        )
    return int(entries or 0), int(lines or 0)


def _intent_state(factory: Any, intent_id: uuid.UUID) -> tuple[str, str]:
    with factory() as db:
        intent = db.get(FinancePaymentIntent, intent_id)
        order = db.get(Order, intent.order_id) if intent is not None else None
        assert intent is not None and order is not None
        return intent.status, order.payment_status


def _status_events(factory: Any, intent_id: uuid.UUID) -> int:
    with factory() as db:
        return int(
            db.scalar(
                select(func.count())
                .select_from(FinancePaymentStatusEvent)
                .where(FinancePaymentStatusEvent.intent_id == intent_id)
            )
            or 0
        )


def _insert_failed_event(
    env: PayTabsEnv,
    *,
    intent_id: uuid.UUID,
    body: bytes,
    signature: str,
    sequence: int = 1,
    attempts: int | None = None,
    next_attempt_at: datetime | None = None,
) -> uuid.UUID:
    """Seed a durable failed event; omitting attempts exercises the DDL default."""
    columns = (
        "id, provider_code, event_id, payment_intent_id, sequence, payload_hash, "
        "signature_verified, status, error, raw_body, signature_header"
    )
    values = (
        "gen_random_uuid(), :provider_code, :event_id, :intent_id, :sequence, "
        ":payload_hash, TRUE, 'failed', 'legacy_failure', :raw_body, :signature_header"
    )
    params: dict[str, Any] = {
        "provider_code": "paytabs",
        "event_id": f"legacy-{uuid.uuid4().hex[:12]}",
        "intent_id": intent_id,
        "sequence": sequence,
        "payload_hash": hashlib.sha256(body).hexdigest(),
        "raw_body": body,
        "signature_header": signature,
    }
    if attempts is not None:
        columns += ", attempts"
        values += ", :attempts"
        params["attempts"] = attempts
    if next_attempt_at is not None:
        columns += ", next_attempt_at"
        values += ", :next_attempt_at"
        params["next_attempt_at"] = next_attempt_at
    with env.factory() as db:
        db.execute(
            text(f"INSERT INTO finance_webhook_events ({columns}) VALUES ({values})"),
            params,
        )
        db.commit()
        event_id = db.scalar(
            select(FinanceWebhookEvent.id).where(
                FinanceWebhookEvent.event_id == params["event_id"]
            )
        )
        assert event_id is not None
        return event_id


def test_provider_creation_uses_intent_id_as_cart_and_is_idempotent(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    first = paytabs.start_visa(order_id, "visa-create-1")
    intent_id = uuid.UUID(first["id"])
    assert first["checkout_url"] == paytabs.provider.checkout_url
    assert first["metadata_json"]["provider_status"] == "pending"
    assert len(paytabs.provider.created) == 1
    request = paytabs.provider.created[0]
    reference = first["provider_reference"] or first["provider_reference_from_db"]
    assert request.order_id == order_id
    assert request.intent_id == intent_id
    assert request.idempotency_key == "visa-create-1"
    assert request.amount == Decimal("10.000")
    assert request.currency == "JOD"

    with paytabs.factory() as db:
        intent = db.get(FinancePaymentIntent, intent_id)
        order = db.get(Order, order_id)
        assert intent is not None and order is not None
        assert intent.provider_reference == reference
        assert order.payment_status == "unpaid"
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)

    repeat = paytabs.start_visa(order_id, "visa-create-1")
    assert repeat["id"] == first["id"]
    assert repeat["checkout_url"] == first["checkout_url"]
    assert len(paytabs.provider.created) == 1


def test_concurrent_starts_with_same_key_call_provider_once(
    paytabs: PayTabsEnv,
) -> None:
    """The unique key plus a durable claim serialise provider checkout creation."""
    order_id = paytabs.order()
    barrier = Barrier(2)

    def start() -> tuple[str, str | None]:
        with paytabs.factory() as db:
            barrier.wait(timeout=10)
            service = FinanceService(db, actor="paytabs-concurrent")
            intent, result = service.start_visa_payment(
                order_id=order_id,
                idempotency_key="visa-concurrent-key",
                customer_id=paytabs.customer_id,
            )
            db.commit()
            checkout = (
                result.checkout_url
                if result is not None
                else (intent.metadata_json or {}).get("checkout_url")
            )
            return str(intent.id), checkout

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: start(), range(2)))

    assert outcomes[0][0] == outcomes[1][0]
    assert outcomes[0][1] == paytabs.provider.checkout_url
    assert outcomes[1][1] == paytabs.provider.checkout_url
    assert len(paytabs.provider.created) == 1
    assert paytabs.provider.created[0].idempotency_key == "visa-concurrent-key"


def test_provider_timeout_keeps_durable_claim_and_never_calls_provider_twice(
    paytabs: PayTabsEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An ambiguous first call fails closed; a retry reuses the stored claim."""
    order_id = paytabs.order()
    original = paytabs.provider.create_intent
    timed_out: list[Any] = []

    def timeout(request: Any) -> Any:
        timed_out.append(request)
        raise RuntimeError("provider timed out after the request was sent")

    monkeypatch.setattr(paytabs.provider, "create_intent", timeout)
    paytabs.use_customer()
    first = paytabs.client.post(
        "/finance/payment-intents/customer",
        json={
            "order_id": str(order_id),
            "idempotency_key": "visa-timeout-claim",
            "method": "visa",
        },
    )
    assert first.status_code == 502, first.text

    with paytabs.factory() as db:
        intent = db.scalar(
            select(FinancePaymentIntent).where(
                FinancePaymentIntent.idempotency_key == "visa-timeout-claim"
            )
        )
        assert intent is not None
        assert intent.status == "pending"
        assert intent.provider_reference is None
        assert (intent.metadata_json or {}).get("provider_started") is True
        intent_id = intent.id

    monkeypatch.setattr(paytabs.provider, "create_intent", original)
    second = paytabs.start_visa(order_id, "visa-timeout-claim")
    assert second["id"] == str(intent_id)
    assert (second["checkout_url"] or "") == ""
    assert len(timed_out) == 1
    assert paytabs.provider.created == []
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)
    assert _status_events(paytabs.factory, intent_id) == 1


def test_capture_requires_provider_verification_and_posts_exactly_once(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-capture-1")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.use_store()

    forged = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/capture",
        json={"provider_reference": "arbitrary-store-reference"},
    )
    assert forged.status_code == 403, forged.text
    assert _intent_state(paytabs.factory, intent_id) == ("pending", "unpaid")
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)

    status_claim = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/reconcile",
        json={
            "provider_status": "captured",
            "provider_reference": "another-arbitrary-reference",
        },
    )
    assert status_claim.status_code == 403, status_claim.text
    assert _intent_state(paytabs.factory, intent_id) == ("pending", "unpaid")

    mismatched_order = paytabs.order()
    mismatched_intent = paytabs.direct_intent(mismatched_order, "visa-mismatch-1")
    paytabs.provider.stage(
        "mismatched-capture",
        status="captured",
        intent_id=mismatched_intent.id,
        order_id=mismatched_order,
        cart_id=uuid.uuid4(),  # a real captured transaction for another cart
        amount=Decimal("10.000"),
    )
    mismatched = paytabs.client.post(
        f"/finance/payment-intents/{mismatched_intent.id}/capture",
        json={"provider_reference": "mismatched-capture"},
    )
    assert mismatched.status_code == 403, mismatched.text
    assert _intent_state(paytabs.factory, mismatched_intent.id) == ("pending", "unpaid")
    assert _journal_state(paytabs.factory, mismatched_intent.id) == (0, 0)

    paytabs.provider.stage(
        reference,
        status="captured",
        intent_id=intent_id,
        order_id=order_id,
    )
    captured = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/capture",
        json={"provider_reference": reference},
    )
    assert captured.status_code == 200, captured.text
    assert captured.json()["status"] == "captured"
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)
    assert _status_events(paytabs.factory, intent_id) == 2

    repeated = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/capture",
        json={"provider_reference": reference},
    )
    assert repeated.status_code == 200, repeated.text
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)
    assert _status_events(paytabs.factory, intent_id) == 2

    late_failure = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/reconcile",
        json={"provider_status": "failed", "provider_reference": reference},
    )
    assert late_failure.status_code == 200, late_failure.text
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)


def test_paytabs_webhook_valid_replay_duplicate_and_late_failure(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-webhook-1")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    assert reference, started
    paytabs.provider.stage(
        reference,
        status="captured",
        intent_id=intent_id,
        order_id=order_id,
    )

    body = _webhook_body(
        tran_ref=reference,
        intent_id=intent_id,
        order_id=order_id,
        cart_id=str(intent_id),
        intent_field=str(intent_id),
        tran_date=datetime.now(timezone.utc),
    )
    first = paytabs.client.post(
        "/finance/webhooks/paytabs",
        content=body,
        headers={"Signature": _hmac_sha256(body)},
    )
    assert first.status_code == 200, first.text
    assert first.json()["created"] is True
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)

    replay = _post_webhook(paytabs, body, signature=_hmac_sha256(body))
    assert replay.status_code == 200, replay.text
    assert replay.json()["created"] is False
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)

    # Same tran_ref with a different body/signature is still the same event.
    changed = _webhook_body(
        tran_ref=reference,
        intent_id=intent_id,
        order_id=order_id,
        response_status="D",
        sequence=9,
    )
    duplicate = _post_webhook(paytabs, changed, signature=_hmac_sha256(changed))
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["created"] is False
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)

    forged = _webhook_body(
        tran_ref="forged-tran-1", intent_id=intent_id, order_id=order_id
    )
    wrong_secret = hmac.new(
        "wrong-secret".encode("utf-8"), forged, hashlib.sha256
    ).hexdigest()
    bad_signature = _post_webhook(paytabs, forged, signature=wrong_secret)
    assert bad_signature.status_code == 403, bad_signature.text
    missing_signature = _post_webhook(paytabs, forged)
    assert missing_signature.status_code == 400, missing_signature.text
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")

    # A signed callback whose tran_ref is not the ref bound to this intent is
    # rejected before any ledger work. PayTabs event identity is the tran_ref.
    late_ref = "late-failure-tran"
    paytabs.provider.stage(
        late_ref,
        status="failed",
        intent_id=intent_id,
        order_id=order_id,
    )
    late_body = _webhook_body(
        tran_ref=late_ref,
        intent_id=intent_id,
        order_id=order_id,
        response_status="D",
        sequence=2,
    )
    late_webhook = _post_webhook(
        paytabs, late_body, signature=_hmac_sha256(late_body)
    )
    assert late_webhook.status_code == 403, late_webhook.text
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")

    # A late failure for the bound reference cannot undo the settled capture;
    # the client's provider_status claim is ignored and the provider query now
    # says failed, but the terminal-state guard keeps the order paid.
    paytabs.provider.stage(
        reference,
        status="failed",
        intent_id=intent_id,
        order_id=order_id,
    )
    late = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/reconcile",
        json={"provider_status": "failed", "provider_reference": reference},
    )
    assert late.status_code == 200, late.text
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _status_events(paytabs.factory, intent_id) == 2
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)
    with paytabs.factory() as db:
        refs = {
            row.event_id: row.status
            for row in db.scalars(
                select(FinanceWebhookEvent).where(
                    FinanceWebhookEvent.provider_code == "paytabs"
                )
            )
        }
    # The rejected late event is now a durable failed outbox row, not an
    # invisible side effect; it is never replayed into a settled capture.
    assert refs == {reference: "processed", "late-failure-tran": "failed"}


@pytest.mark.parametrize(
    ("response_status", "provider_status", "mapped_status"),
    [
        ("D", "failed", "failed"),
        ("V", "cancelled", "cancelled"),
        ("X", "expired", "expired"),
    ],
)
def test_failed_cancelled_and_expired_payments_never_pay_the_order(
    paytabs: PayTabsEnv,
    response_status: str,
    provider_status: str,
    mapped_status: str,
) -> None:
    order_id = paytabs.order()
    started = paytabs.start_visa(
        order_id, f"visa-{response_status.lower()}-{uuid.uuid4().hex[:6]}"
    )
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference,
        status=provider_status,
        intent_id=intent_id,
        order_id=order_id,
    )
    body = _webhook_body(
        tran_ref=reference,
        intent_id=intent_id,
        order_id=order_id,
        response_status=response_status,
    )
    normalized = PAYTABS_ADAPTER.parse(
        json.loads(body.decode("utf-8")),
        event_id=reference,
        provider_code="paytabs",
    )
    assert normalized.provider_status == mapped_status

    response = _post_webhook(paytabs, body, signature=_hmac_sha256(body))
    assert response.status_code == 200, response.text
    assert _intent_state(paytabs.factory, intent_id) == ("failed", "unpaid")
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)


def test_webhook_with_provider_binding_mismatch_never_captures(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-binding-mismatch")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference,
        status="captured",
        intent_id=intent_id,
        order_id=order_id,
        amount=Decimal("1.000"),  # provider disagrees with the stored intent
    )
    body = _webhook_body(tran_ref=reference, intent_id=intent_id, order_id=order_id)
    response = _post_webhook(paytabs, body, signature=_hmac_sha256(body))
    assert response.status_code == 403, response.text
    assert _intent_state(paytabs.factory, intent_id) == ("pending", "unpaid")
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)


def test_paytabs_webhook_rejects_stale_future_and_tampered_events(
    paytabs: PayTabsEnv,
) -> None:
    """Freshness is enforced from the signed provider timestamp, not a header."""
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-freshness-window")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )

    now = datetime.now(timezone.utc)
    for label, offset in (("stale", -301), ("future", 301)):
        body = _webhook_body(
            tran_ref=reference,
            intent_id=intent_id,
            order_id=order_id,
            tran_date=now + timedelta(seconds=offset),
        )
        response = _post_webhook(paytabs, body, signature=_hmac_sha256(body))
        assert response.status_code == 403, (label, response.text)

    valid = _webhook_body(tran_ref=reference, intent_id=intent_id, order_id=order_id)
    tampered = json.dumps(
        {**json.loads(valid.decode("utf-8")), "cart_amount": "99.999"},
        separators=(",", ":"),
    ).encode("utf-8")
    response = _post_webhook(paytabs, tampered, signature=_hmac_sha256(valid))
    assert response.status_code == 403, response.text
    assert _intent_state(paytabs.factory, intent_id) == ("pending", "unpaid")
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)


def test_paytabs_replay_of_valid_webhook_has_no_second_side_effect(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-replay-once")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )
    body = _webhook_body(tran_ref=reference, intent_id=intent_id, order_id=order_id)

    first = paytabs.client.post(
        "/finance/webhooks/paytabs",
        content=body,
        headers={"Signature": _hmac_sha256(body)},
    )
    replay = _post_webhook(paytabs, body, signature=_hmac_sha256(body))
    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert first.json()["created"] is True
    assert replay.json()["created"] is False
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)
    assert _status_events(paytabs.factory, intent_id) == 2


def test_transient_failure_is_durable_and_retryable_by_owner(
    paytabs: PayTabsEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed IPN keeps its signed body and can be retried once, by an owner."""
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-retry-transient")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )
    body = _webhook_body(
        tran_ref=reference, intent_id=intent_id, order_id=order_id, sequence=1
    )
    signature = _hmac_sha256(body)

    original = paytabs.provider.get_intent
    state = {"fail": True}

    def flaky(reference: str) -> Any:
        if state["fail"]:
            state["fail"] = False
            raise RuntimeError("transient provider outage")
        return original(reference)

    monkeypatch.setattr(paytabs.provider, "get_intent", flaky)
    failed = _post_webhook(paytabs, body, signature=signature)
    # The canonical verifier fails closed as an authorization error; the
    # important part is that the failure row was committed before responding.
    assert failed.status_code == 403, failed.text

    with paytabs.factory() as db:
        event = db.scalar(
            select(FinanceWebhookEvent).where(
                FinanceWebhookEvent.event_id == reference
            )
        )
        assert event is not None
        assert event.status == "failed"
        assert event.error == "AuthorizationError"  # verifier wraps outage
        assert event.raw_body == body
        assert event.signature_header == signature
        assert event.attempts == 1
        assert event.next_attempt_at is not None
        event_id = event.id
    assert _intent_state(paytabs.factory, intent_id) == ("pending", "unpaid")
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)

    paytabs.use_store()  # a non-owner must not be able to retry
    denied = paytabs.client.post(f"/finance/webhooks/events/{event_id}/retry")
    assert denied.status_code == 403, denied.text

    paytabs.use_owner()
    retried = paytabs.client.post(f"/finance/webhooks/events/{event_id}/retry")
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "processed"
    assert retried.json()["attempts"] == 2
    # A retry response carries metadata only: the retained signed body and
    # signature stay in the database and must never be echoed to the caller.
    assert "raw_body" not in retried.json()
    assert "signature_header" not in retried.json()
    assert "last_error" not in retried.json()
    assert signature not in retried.text
    assert WEBHOOK_SECRET not in retried.text
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)
    assert _status_events(paytabs.factory, intent_id) == 2


def test_retry_refuses_applied_and_out_of_order_events(
    paytabs: PayTabsEnv,
) -> None:
    """Retry never replays processed work or a sequence already superseded."""
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-retry-refusal")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )
    body = _webhook_body(
        tran_ref=reference, intent_id=intent_id, order_id=order_id, sequence=2
    )
    applied = _post_webhook(paytabs, body, signature=_hmac_sha256(body))
    assert applied.status_code == 200, applied.text
    event_id = uuid.UUID(applied.json()["id"])

    paytabs.use_admin()
    replayed = paytabs.client.post(f"/finance/webhooks/events/{event_id}/retry")
    assert replayed.status_code == 409, replayed.text
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)

    stale_body = _webhook_body(
        tran_ref=f"stale-{uuid.uuid4().hex[:8]}",
        intent_id=intent_id,
        order_id=order_id,
        sequence=1,
    )
    with paytabs.factory() as db:
        stale = FinanceWebhookEvent(
            provider_code="paytabs",
            event_id=f"stale-{uuid.uuid4().hex[:8]}",
            payment_intent_id=intent_id,
            sequence=1,
            payload_hash="manually-seeded-failed-event",
            signature_verified=True,
            status="failed",
            received_at=datetime.now(timezone.utc),
            raw_body=stale_body,
            signature_header=_hmac_sha256(stale_body),
            attempts=1,
        )
        db.add(stale)
        db.commit()
        stale_id = stale.id

    refused = paytabs.client.post(f"/finance/webhooks/events/{stale_id}/retry")
    assert refused.status_code == 409, refused.text
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)


def test_concurrent_duplicate_webhooks_apply_one_capture(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-webhook-race")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference,
        status="captured",
        intent_id=intent_id,
        order_id=order_id,
    )
    body = _webhook_body(tran_ref=reference, intent_id=intent_id, order_id=order_id)
    signature = _hmac_sha256(body)
    barrier = Barrier(2)

    def deliver() -> bool:
        with paytabs.factory() as db:
            barrier.wait(timeout=10)
            service = FinanceService(db, actor="webhook:paytabs")

            def handler(event: Any) -> str:
                service.reconcile_verified_payment(
                    event.payment_intent_id,
                    event.provider_reference,
                    signed_event=event,
                )
                return "processed"

            _event, created = service.handle_webhook(
                provider_code="paytabs",
                event_id=reference,
                raw_body=body,
                signature_header=signature,
                secret=WEBHOOK_SECRET,
                adapter=PAYTABS_ADAPTER,
                handler=handler,
            )
            db.commit()
            return created

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: deliver(), range(2)))

    assert sorted(outcomes) == [False, True]
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)
    assert _status_events(paytabs.factory, intent_id) == 2


def test_due_batch_treats_legacy_null_next_attempt_as_due_and_applies_once(
    paytabs: PayTabsEnv,
) -> None:
    """A row upgraded by i20261126whook with NULL next time is immediately due."""
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-batch-legacy-null")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )
    body = _webhook_body(
        tran_ref=reference, intent_id=intent_id, order_id=order_id, sequence=1
    )
    event_id = _insert_failed_event(
        paytabs, intent_id=intent_id, body=body, signature=_hmac_sha256(body)
    )
    with paytabs.factory() as db:
        legacy = db.get(FinanceWebhookEvent, event_id)
        assert legacy is not None
        assert legacy.attempts == 1  # DDL default on an upgraded row
        assert legacy.next_attempt_at is None

    paytabs.use_owner()
    response = paytabs.client.post("/finance/webhooks/events/retry-due?limit=10")
    assert response.status_code == 200, response.text
    result = response.json()
    assert str(event_id) in result["processed"]
    assert result["counts"] == {
        "attempted": 1,
        "processed": 1,
        "failed": 0,
        "skipped": 0,
    }
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)
    assert _status_events(paytabs.factory, intent_id) == 2
    with paytabs.factory() as db:
        event = db.get(FinanceWebhookEvent, event_id)
        assert event is not None
        assert event.status == "processed"
        assert event.attempts == 2
        assert event.next_attempt_at is None


def test_due_batch_records_backoff_and_does_not_retry_before_it_is_due(
    paytabs: PayTabsEnv,
) -> None:
    """A failed batch attempt moves the event forward, not into a hot loop."""
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-batch-backoff")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )
    # A signed body bound to a different cart fails verification after the
    # provider query, so the application savepoint rolls back with no posting.
    body = _webhook_body(
        tran_ref=reference,
        intent_id=intent_id,
        order_id=order_id,
        cart_id=uuid.uuid4(),
        sequence=1,
    )
    event_id = _insert_failed_event(
        paytabs, intent_id=intent_id, body=body, signature=_hmac_sha256(body)
    )

    paytabs.use_admin()
    first = paytabs.client.post("/finance/webhooks/events/retry-due?limit=10")
    assert first.status_code == 200, first.text
    assert str(event_id) in first.json()["failed"]
    with paytabs.factory() as db:
        failed = db.get(FinanceWebhookEvent, event_id)
        assert failed is not None
        assert failed.status == "failed"
        assert failed.attempts == 2
        assert failed.next_attempt_at is not None
        assert failed.next_attempt_at > datetime.now(timezone.utc)

    second = paytabs.client.post("/finance/webhooks/events/retry-due?limit=10")
    assert second.status_code == 200, second.text
    assert second.json()["attempted"] == []
    with paytabs.factory() as db:
        assert db.get(FinanceWebhookEvent, event_id).attempts == 2  # type: ignore[union-attr]
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)


def test_concurrent_due_batches_cannot_bypass_attempts_or_backoff(
    paytabs: PayTabsEnv,
) -> None:
    """SKIP LOCKED gives one caller the due event; the other sees nothing."""
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-batch-concurrent")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )
    body = _webhook_body(
        tran_ref=reference,
        intent_id=intent_id,
        order_id=order_id,
        cart_id=uuid.uuid4(),
        sequence=1,
    )
    event_id = _insert_failed_event(
        paytabs, intent_id=intent_id, body=body, signature=_hmac_sha256(body)
    )
    barrier = Barrier(2)

    def run_batch() -> dict[str, Any]:
        with paytabs.factory() as db:
            barrier.wait(timeout=10)
            service = FinanceService(db, actor="batch-race")
            result = service.retry_due_webhook_events(
                acting_user=paytabs.admin_actor, limit=10
            ).as_dict()
            db.commit()
            return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: run_batch(), range(2)))

    assert sum(len(outcome["attempted"]) for outcome in outcomes) == 1
    assert sum(len(outcome["failed"]) for outcome in outcomes) == 1
    with paytabs.factory() as db:
        event = db.get(FinanceWebhookEvent, event_id)
        assert event is not None
        assert event.attempts == 2
        assert event.status == "failed"
        assert event.next_attempt_at is not None
        assert event.next_attempt_at > datetime.now(timezone.utc)


def test_due_batch_never_replays_applied_or_superseded_events(
    paytabs: PayTabsEnv,
) -> None:
    """Applied and stale events stay out of the ledger under batch retry."""
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-batch-stale")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference, status="captured", intent_id=intent_id, order_id=order_id
    )
    applied_body = _webhook_body(
        tran_ref=reference, intent_id=intent_id, order_id=order_id, sequence=2
    )
    applied = _post_webhook(paytabs, applied_body, signature=_hmac_sha256(applied_body))
    assert applied.status_code == 200, applied.text

    stale_reference = f"stale-batch-{uuid.uuid4().hex[:8]}"
    stale_body = _webhook_body(
        tran_ref=stale_reference,
        intent_id=intent_id,
        order_id=order_id,
        sequence=1,
    )
    stale_id = _insert_failed_event(
        paytabs,
        intent_id=intent_id,
        body=stale_body,
        signature=_hmac_sha256(stale_body),
        sequence=1,
    )

    paytabs.use_admin()
    response = paytabs.client.post("/finance/webhooks/events/retry-due?limit=20")
    assert response.status_code == 200, response.text
    result = response.json()
    assert str(stale_id) in result["skipped"]
    assert result["processed"] == []
    with paytabs.factory() as db:
        stale = db.get(FinanceWebhookEvent, stale_id)
        assert stale is not None
        assert stale.status == "ignored"
        assert stale.error == "stale_sequence"
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)


def test_due_batch_endpoint_is_admin_or_owner_gated_and_bounded(
    paytabs: PayTabsEnv,
) -> None:
    """Store staff are denied; owners/admins get a bounded operator endpoint."""
    paytabs.use_store()
    denied = paytabs.client.post("/finance/webhooks/events/retry-due")
    assert denied.status_code == 403, denied.text

    paytabs.use_owner()
    allowed = paytabs.client.post("/finance/webhooks/events/retry-due?limit=100")
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["attempted"] == []

    too_many = paytabs.client.post("/finance/webhooks/events/retry-due?limit=101")
    assert too_many.status_code == 422, too_many.text


def _start_card(env: PayTabsEnv, order_id: uuid.UUID, key: str) -> Any:
    env.use_customer()
    return env.client.post(
        "/finance/payment-intents/customer",
        json={"order_id": str(order_id), "idempotency_key": key, "method": "visa"},
    )


def test_new_checkout_is_blocked_while_provider_work_is_pending(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    first = paytabs.start_visa(order_id, "visa-guard-first")
    intent_id = uuid.UUID(first["id"])
    assert len(paytabs.provider.created) == 1

    second = _start_card(paytabs, order_id, "visa-guard-second")
    assert second.status_code == 409, second.text
    assert len(paytabs.provider.created) == 1

    # An authorized fail is the explicit escape hatch for an ambiguous intent;
    # expiry alone is not treated as a provider failure verdict.
    paytabs.use_store()
    failed = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/fail",
        json={"failure_code": "operator_abandoned"},
    )
    assert failed.status_code == 200, failed.text

    fresh = _start_card(paytabs, order_id, "visa-guard-third")
    assert fresh.status_code == 201, fresh.text
    assert len(paytabs.provider.created) == 2


def test_local_expiry_then_late_verified_capture_posts_once(
    paytabs: PayTabsEnv,
) -> None:
    order_id = paytabs.order()
    started = paytabs.start_visa(order_id, "visa-expiry-late")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    future = datetime.now(timezone.utc) + timedelta(minutes=20)

    with paytabs.factory() as db:
        intent = db.get(FinancePaymentIntent, intent_id)
        assert intent is not None
        assert intent.expires_at > datetime.now(timezone.utc)
        intent.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()

    with paytabs.factory() as db:
        expired = FinanceService(db, actor="expiry-sweep").expire_stale_payment_intents(
            limit=10, now=future
        )
        db.commit()
    assert intent_id in expired.changed
    assert _intent_state(paytabs.factory, intent_id) == ("expired", "unpaid")
    assert _journal_state(paytabs.factory, intent_id) == (0, 0)

    paytabs.provider.stage(
        reference,
        status="captured",
        intent_id=intent_id,
        order_id=order_id,
    )
    with paytabs.factory() as db:
        swept = FinanceService(
            db, actor="provider-sweep"
        ).reconcile_provider_pending_intents(limit=10, now=future)
        db.commit()
    assert intent_id in swept.changed
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)

    with paytabs.factory() as db:
        repeat = FinanceService(
            db, actor="provider-sweep-repeat"
        ).reconcile_provider_pending_intents(limit=10, now=future)
        db.commit()
    assert intent_id not in repeat.attempted
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)


def test_synchronous_provider_paid_is_settled_durably(
    paytabs: PayTabsEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    class ImmediatePayTabs(ScriptedPayTabs):
        def create_intent(self, request: PaymentIntentRequest) -> PaymentIntent:
            created = super().create_intent(request)
            self.stage(
                created.provider_reference,
                status="captured",
                intent_id=request.intent_id,
                order_id=request.order_id,
                amount=request.amount,
                currency=request.currency,
            )
            return PaymentIntent(
                provider_reference=created.provider_reference,
                status="captured",
                checkout_url=self.checkout_url,
                amount=request.amount,
                currency=request.currency,
                cart_id=str(request.intent_id),
                order_reference=str(request.order_id),
            )

    immediate = ImmediatePayTabs()
    monkeypatch.setattr(
        "app.services.finance.service.get_payment_provider", lambda: immediate
    )
    order_id = paytabs.order()
    response = _start_card(paytabs, order_id, "visa-immediate-paid")
    assert response.status_code == 201, response.text
    payload = response.json()
    intent_id = uuid.UUID(payload["id"])
    assert payload["status"] == "captured"
    assert payload["checkout_url"] == immediate.checkout_url
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)

    replay = _start_card(paytabs, order_id, "visa-immediate-paid")
    assert replay.status_code == 201, replay.text
    assert replay.json()["status"] == "captured"
    assert len(immediate.created) == 1
    assert _journal_state(paytabs.factory, intent_id) == (1, 2)

# ------------------------------------------------------------------ refunds
def _refund_ledger(factory: Any, refund_id: uuid.UUID) -> tuple[int, int]:
    with factory() as db:
        entries = db.scalar(
            select(func.count())
            .select_from(FinanceJournalEntry)
            .where(FinanceJournalEntry.source_id == str(refund_id))
        )
        lines = db.scalar(
            select(func.count())
            .select_from(FinanceJournalLine)
            .join(
                FinanceJournalEntry,
                FinanceJournalEntry.id == FinanceJournalLine.transaction_id,
            )
            .where(FinanceJournalEntry.source_id == str(refund_id))
        )
    return int(entries or 0), int(lines or 0)


def _process_refund(env: PayTabsEnv, refund_id: uuid.UUID) -> Any:
    """Submit the refund to the provider through the HTTP route."""
    return env.client.post(f"/finance/refunds/{refund_id}/process", json={})


def _refund_row(
    factory: Any, refund_id: uuid.UUID
) -> tuple[str, str | None, str | None]:
    with factory() as db:
        row = db.get(FinanceRefund, refund_id)
        assert row is not None
        return row.status, row.provider_reference, row.failure_code


def _captured_payment(
    paytabs: PayTabsEnv, *, total: str = "10.000"
) -> tuple[uuid.UUID, uuid.UUID, str]:
    order_id = paytabs.order(total)
    started = paytabs.start_visa(order_id, f"visa-{uuid.uuid4().hex[:10]}")
    intent_id = uuid.UUID(started["id"])
    reference = started["provider_reference"]
    paytabs.provider.stage(
        reference,
        status="captured",
        intent_id=intent_id,
        order_id=order_id,
        amount=Decimal(total),
    )
    paytabs.use_store()
    captured = paytabs.client.post(
        f"/finance/payment-intents/{intent_id}/capture",
        json={"provider_reference": reference},
    )
    assert captured.status_code == 200, captured.text
    return order_id, intent_id, reference


def _approved_refund(
    paytabs: PayTabsEnv,
    *,
    total: str = "10.000",
    amount: str = "10.000",
    commission_policy: str = "keep",
) -> tuple[uuid.UUID, uuid.UUID, str, uuid.UUID]:
    order_id, intent_id, reference = _captured_payment(paytabs, total=total)
    paytabs.use_store()
    requested = paytabs.client.post(
        "/finance/refunds",
        json={
            "payment_intent_id": str(intent_id),
            "amount": amount,
            "reason": "paytabs refund contract test",
            "commission_policy": commission_policy,
            "idempotency_key": f"refund-{uuid.uuid4().hex[:10]}",
        },
    )
    assert requested.status_code == 201, requested.text
    refund_id = uuid.UUID(requested.json()["id"])
    approved = paytabs.client.post(f"/finance/refunds/{refund_id}/approve")
    assert approved.status_code == 200, approved.text
    return order_id, intent_id, reference, refund_id


def test_refund_submission_is_provider_backed_and_settles_once(
    paytabs: PayTabsEnv,
) -> None:
    _, intent_id, payment_reference, refund_id = _approved_refund(paytabs)

    submitted = paytabs.client.post(
        f"/finance/refunds/{refund_id}/process",
        json={"provider_reference": "forged-client-reference"},
    )
    assert submitted.status_code == 200, submitted.text
    body = submitted.json()
    assert body["status"] == "succeeded"
    assert body["provider_reference"].startswith("paytabs-refund-")
    assert body["provider_reference"] != "forged-client-reference"

    assert len(paytabs.provider.refund_requests) == 1
    request = paytabs.provider.refund_requests[0]
    assert request["provider_reference"] == payment_reference
    assert request["amount"] == Decimal("10.000")
    assert request["currency"] == "JOD"
    assert request["cart_id"] == str(refund_id)
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)
    assert _intent_state(paytabs.factory, intent_id) == ("refunded", "refunded")

    replay = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert replay.status_code == 200, replay.text
    assert replay.json()["provider_reference"] == body["provider_reference"]
    assert len(paytabs.provider.refund_requests) == 1
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)


def test_pending_provider_refund_stays_processing_until_verified(
    paytabs: PayTabsEnv,
) -> None:
    paytabs.provider.refund_status = "pending"
    _, intent_id, _, refund_id = _approved_refund(paytabs)

    submitted = paytabs.client.post(
        f"/finance/refunds/{refund_id}/process", json={}
    )
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "processing"
    reference = submitted.json()["provider_reference"]
    assert reference.startswith("paytabs-refund-")
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")

    paytabs.use_admin()
    still_pending = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert still_pending.status_code == 200, still_pending.text
    assert still_pending.json()["status"] == "processing"
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)

    paytabs.provider.restage_refund(reference, status="succeeded")
    verified = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert verified.status_code == 200, verified.text
    assert verified.json()["status"] == "succeeded"
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)
    assert _intent_state(paytabs.factory, intent_id) == ("refunded", "refunded")

    repeated = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert repeated.status_code == 200, repeated.text
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)


def test_provider_refund_failure_marks_failed_without_journal(
    paytabs: PayTabsEnv,
) -> None:
    paytabs.provider.refund_status = "failed"
    _, intent_id, _, refund_id = _approved_refund(paytabs)

    failed = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert failed.status_code == 200, failed.text
    assert failed.json()["status"] == "failed"
    assert failed.json()["failure_code"] == "paytabs_declined"
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")

    # A failed refund cannot be resubmitted, and it released its capacity.
    resubmitted = paytabs.client.post(
        f"/finance/refunds/{refund_id}/process", json={}
    )
    assert resubmitted.status_code == 409, resubmitted.text
    assert len(paytabs.provider.refund_requests) == 1

    paytabs.provider.refund_status = "succeeded"
    paytabs.use_store()
    replacement = paytabs.client.post(
        "/finance/refunds",
        json={
            "payment_intent_id": str(intent_id),
            "amount": "10.000",
            "reason": "capacity released after provider decline",
            "commission_policy": "keep",
            "idempotency_key": f"refund-{uuid.uuid4().hex[:10]}",
        },
    )
    assert replacement.status_code == 201, replacement.text
    replacement_id = replacement.json()["id"]
    paytabs.client.post(f"/finance/refunds/{replacement_id}/approve")
    recovered = paytabs.client.post(
        f"/finance/refunds/{replacement_id}/process", json={}
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["status"] == "succeeded"
    assert len(paytabs.provider.refund_requests) == 2


def test_ambiguous_submission_stays_processing_and_never_resubmits(
    paytabs: PayTabsEnv,
) -> None:
    _, intent_id, _, refund_id = _approved_refund(paytabs)
    paytabs.provider.refund_error = RuntimeError(
        "upstream timeout Authorization: Bearer sk_live_secret "
        "for customer@example.com"
    )

    timed_out = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert timed_out.status_code == 502, timed_out.text
    assert len(paytabs.provider.refund_requests) == 1
    status, reference, _ = _refund_row(paytabs.factory, refund_id)
    assert status == "processing"
    assert reference is None
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")

    # No second provider refund while the first outcome is unresolved.
    paytabs.provider.refund_error = None
    retry = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert retry.status_code == 409, retry.text
    assert len(paytabs.provider.refund_requests) == 1

    paytabs.use_admin()
    unqueryable = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert unqueryable.status_code == 409, unqueryable.text
    assert paytabs.provider.refund_queries == []
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)

    with paytabs.factory() as db:
        audit = db.scalar(
            select(FinanceAuditLog).where(
                FinanceAuditLog.action == "refund.submission_ambiguous",
                FinanceAuditLog.entity_id == str(refund_id),
            )
        )
    assert audit is not None
    assert audit.reason == "RuntimeError"
    recorded = json.dumps(audit.detail_json) + (audit.reason or "")
    assert "sk_live_secret" not in recorded
    assert "customer@example.com" not in recorded


def test_provider_refund_evidence_must_match_the_local_refund(
    paytabs: PayTabsEnv,
) -> None:
    paytabs.provider.refund_status = "pending"
    _, intent_id, payment_reference, refund_id = _approved_refund(paytabs)
    submitted = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert submitted.status_code == 200, submitted.text
    reference = submitted.json()["provider_reference"]

    paytabs.use_admin()
    paytabs.provider.restage_refund(reference, cart_id=str(uuid.uuid4()))
    wrong_cart = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert wrong_cart.status_code == 403, wrong_cart.text
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)

    paytabs.provider.restage_refund(
        reference, cart_id=str(refund_id), amount=Decimal("1.000")
    )
    wrong_amount = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert wrong_amount.status_code == 403, wrong_amount.text
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)

    paytabs.provider.restage_refund(
        reference,
        amount=Decimal("10.000"),
        original_reference="paytabs-tran-someone-else",
    )
    wrong_payment = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert wrong_payment.status_code == 403, wrong_payment.text
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)

    paytabs.provider.restage_refund(
        reference,
        original_reference=payment_reference,
        status="succeeded",
    )
    verified = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert verified.status_code == 200, verified.text
    assert verified.json()["status"] == "succeeded"
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)


def test_legacy_process_refund_cannot_bypass_provider_verification(
    paytabs: PayTabsEnv,
) -> None:
    _, intent_id, _, refund_id = _approved_refund(paytabs)
    with paytabs.factory() as db:
        service = FinanceService(db, actor="legacy-refund-probe")
        with pytest.raises(PolicyRequired, match="verified provider success"):
            service.process_refund(refund_id, provider_reference="forged-reference")
        db.rollback()

    assert paytabs.provider.refund_requests == []
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")
    assert _refund_row(paytabs.factory, refund_id)[0] == "approved"


def test_concurrent_submissions_create_one_provider_refund(
    paytabs: PayTabsEnv,
) -> None:
    _, _, _, refund_id = _approved_refund(paytabs)
    barrier = Barrier(2)

    def submit() -> Any:
        barrier.wait(timeout=30)
        return paytabs.client.post(
            f"/finance/refunds/{refund_id}/process", json={}
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        responses = [future.result(timeout=120) for future in futures]

    assert len(paytabs.provider.refund_requests) == 1
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)
    codes = sorted(response.status_code for response in responses)
    # One submission wins; the other either reconciles the same provider refund
    # (200) or fails closed while the first outcome is still unresolved (409).
    assert codes[0] == 200, [
        (response.status_code, response.text) for response in responses
    ]
    assert set(codes) <= {200, 409}, codes


def test_refund_capacity_is_enforced_before_provider_submission(
    paytabs: PayTabsEnv,
) -> None:
    _, intent_id, _, refund_id = _approved_refund(
        paytabs, total="10.000", amount="6.000"
    )
    paid = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "succeeded"
    assert len(paytabs.provider.refund_requests) == 1

    paytabs.use_store()
    over = paytabs.client.post(
        "/finance/refunds",
        json={
            "payment_intent_id": str(intent_id),
            "amount": "6.000",
            "reason": "must exceed the remaining refundable amount",
            "commission_policy": "keep",
            "idempotency_key": f"refund-{uuid.uuid4().hex[:10]}",
        },
    )
    assert over.status_code in {409, 422}, over.text
    assert len(paytabs.provider.refund_requests) == 1


def test_refund_http_boundary_is_store_scoped_and_admin_gated(
    paytabs: PayTabsEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    paytabs.provider.refund_status = "pending"
    _, intent_id, _, refund_id = _approved_refund(paytabs)
    submitted = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert submitted.status_code == 200, submitted.text
    reference = submitted.json()["provider_reference"]

    paytabs.use_customer()
    as_customer = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert as_customer.status_code == 403, as_customer.text
    paytabs.use_owner()
    as_owner = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert as_owner.status_code == 403, as_owner.text
    assert paytabs.provider.refund_queries == []

    # A second approved refund proves the submit route checks finance permission.
    _, _, _, other_refund = _approved_refund(paytabs)
    monkeypatch.setattr(
        finance_permissions,
        "require_store_permission",
        original_require_store_permission,
    )
    paytabs.use_customer()
    denied = paytabs.client.post(f"/finance/refunds/{other_refund}/process", json={})
    assert denied.status_code == 403, denied.text
    assert len(paytabs.provider.refund_requests) == 1

    paytabs.provider.restage_refund(reference, status="succeeded")
    paytabs.use_admin()
    settled = paytabs.client.post(f"/finance/refunds/{refund_id}/reconcile")
    assert settled.status_code == 200, settled.text
    assert settled.json()["status"] == "succeeded"
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)
    assert _intent_state(paytabs.factory, intent_id) == ("refunded", "refunded")


def test_refund_maintenance_sweep_reconciles_and_isolates_failures(
    paytabs: PayTabsEnv,
) -> None:
    paytabs.provider.refund_status = "pending"
    _, _, _, first_refund = _approved_refund(paytabs)
    _, _, _, second_refund = _approved_refund(paytabs)
    first = paytabs.client.post(f"/finance/refunds/{first_refund}/process", json={})
    second = paytabs.client.post(f"/finance/refunds/{second_refund}/process", json={})
    assert first.status_code == 200 and second.status_code == 200
    first_reference = first.json()["provider_reference"]
    second_reference = second.json()["provider_reference"]

    paytabs.provider.restage_refund(first_reference, status="succeeded")
    paytabs.provider.refund_query_errors[second_reference] = RuntimeError("boom")

    paytabs.use_admin()
    sweep = paytabs.client.post("/finance/provider/reconciliation?limit=10")
    assert sweep.status_code == 200, sweep.text
    refunds = sweep.json()["refunds"]
    assert str(first_refund) in refunds["changed"]
    assert str(second_refund) in refunds["failed"]
    assert refunds["counts"]["changed"] == len(refunds["changed"])
    assert refunds["counts"]["failed"] == len(refunds["failed"])
    assert _refund_ledger(paytabs.factory, first_refund) == (1, 2)
    assert _refund_ledger(paytabs.factory, second_refund) == (0, 0)
    assert _refund_row(paytabs.factory, second_refund)[0] == "processing"


def test_partial_and_full_refunds_preserve_accounting(paytabs: PayTabsEnv) -> None:
    order_id, intent_id, _ = _captured_payment(paytabs, total="20.000")
    with paytabs.factory() as db:
        service = FinanceService(db, actor="refund-accounting")
        rule = service.create_commission_rule(
            basis="order_total",
            rate=Decimal("0.100"),
            note="refund contract rate",
        )
        service.accrue_commission(order_id, rule_id=rule.id)
        db.commit()

    def request_and_settle(amount: str) -> dict[str, Any]:
        paytabs.use_store()
        requested = paytabs.client.post(
            "/finance/refunds",
            json={
                "payment_intent_id": str(intent_id),
                "amount": amount,
                "reason": f"refund {amount}",
                "commission_policy": "reverse",
                "idempotency_key": f"refund-{uuid.uuid4().hex[:10]}",
            },
        )
        assert requested.status_code == 201, requested.text
        refund_id = requested.json()["id"]
        paytabs.client.post(f"/finance/refunds/{refund_id}/approve")
        settled = paytabs.client.post(
            f"/finance/refunds/{refund_id}/process", json={}
        )
        assert settled.status_code == 200, settled.text
        assert settled.json()["status"] == "succeeded"
        return settled.json()

    request_and_settle("8.000")
    with paytabs.factory() as db:
        intent = db.get(FinancePaymentIntent, intent_id)
        assert intent is not None and intent.status == "partially_refunded"
        commission = db.scalar(
            select(FinanceCommission).where(FinanceCommission.order_id == order_id)
        )
        assert commission is not None
        assert commission.reversal_journal_id is not None
        assert commission.status == "accrued"
        assert FinanceService(db, actor="probe")._ledger().trial_balance().is_balanced

    request_and_settle("12.000")
    with paytabs.factory() as db:
        intent = db.get(FinancePaymentIntent, intent_id)
        order = db.get(Order, order_id)
        assert intent is not None and intent.status == "refunded"
        assert order is not None and order.payment_status == "refunded"
        events = list(
            db.scalars(
                select(FinancePaymentStatusEvent).where(
                    FinancePaymentStatusEvent.intent_id == intent_id
                )
            )
        )
        assert any(
            event.from_status == "partially_refunded"
            and event.to_status == "refunded"
            for event in events
        )
        assert FinanceService(db, actor="probe")._ledger().trial_balance().is_balanced


def test_local_failure_cannot_override_a_submitted_refund(
    paytabs: PayTabsEnv,
) -> None:
    paytabs.provider.refund_status = "pending"
    _, intent_id, _, refund_id = _approved_refund(paytabs)
    submitted = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert submitted.status_code == 200, submitted.text

    local_failure = paytabs.client.post(
        f"/finance/refunds/{refund_id}/process",
        json={"failure_code": "operator_abandoned"},
    )
    assert local_failure.status_code == 409, local_failure.text
    status, _, failure_code = _refund_row(paytabs.factory, refund_id)
    assert status == "processing"
    assert failure_code is None
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")


def test_concurrent_refund_requests_share_one_idempotent_row(
    paytabs: PayTabsEnv,
) -> None:
    _, intent_id, _ = _captured_payment(paytabs)
    key = f"refund.concurrent.{uuid.uuid4().hex[:12]}"
    payload = {
        "payment_intent_id": str(intent_id),
        "amount": "10.000",
        "reason": "concurrent idempotency probe",
        "commission_policy": "keep",
        "idempotency_key": key,
    }
    barrier = Barrier(2)

    def send() -> Any:
        barrier.wait(timeout=30)
        return paytabs.client.post("/finance/refunds", json=payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(send) for _ in range(2)]
        responses = [future.result(timeout=120) for future in futures]

    assert [response.status_code for response in responses] == [201, 201]
    assert len({response.json()["id"] for response in responses}) == 1
    with paytabs.factory() as db:
        rows = list(
            db.scalars(
                select(FinanceRefund).where(FinanceRefund.idempotency_key == key)
            )
        )
    assert len(rows) == 1


def test_ambiguous_refund_resolves_only_from_verified_provider_evidence(
    paytabs: PayTabsEnv,
) -> None:
    _, intent_id, payment_reference, refund_id = _approved_refund(paytabs)
    paytabs.provider.refund_error = RuntimeError("upstream timeout")
    timed_out = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert timed_out.status_code == 502, timed_out.text
    paytabs.provider.refund_error = None

    dashboard_reference = f"paytabs-refund-dashboard-{uuid.uuid4().hex[:12]}"
    paytabs.provider.refund_responses[dashboard_reference] = ProviderRefund(
        provider_reference=dashboard_reference,
        status="succeeded",
        amount=Decimal("10.000"),
        currency="JOD",
        original_reference=payment_reference,
        cart_id=str(refund_id),
        failure_code="",
    )

    paytabs.use_customer()
    as_customer = paytabs.client.post(
        f"/finance/refunds/{refund_id}/resolve",
        json={"provider_reference": dashboard_reference},
    )
    assert as_customer.status_code == 403, as_customer.text
    paytabs.use_owner()
    as_owner = paytabs.client.post(
        f"/finance/refunds/{refund_id}/resolve",
        json={"provider_reference": dashboard_reference},
    )
    assert as_owner.status_code == 403, as_owner.text
    assert paytabs.provider.refund_queries == []

    paytabs.use_admin()
    resolved = paytabs.client.post(
        f"/finance/refunds/{refund_id}/resolve",
        json={"provider_reference": dashboard_reference},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "succeeded"
    assert paytabs.provider.refund_queries == [dashboard_reference]
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)
    assert _intent_state(paytabs.factory, intent_id) == ("refunded", "refunded")
    assert _refund_row(paytabs.factory, refund_id)[1] == dashboard_reference


def test_resolution_rejects_a_foreign_cart_without_poisoning_the_refund(
    paytabs: PayTabsEnv,
) -> None:
    _, intent_id, payment_reference, refund_id = _approved_refund(paytabs)
    paytabs.provider.refund_error = RuntimeError("upstream timeout")
    timed_out = paytabs.client.post(
        f"/finance/refunds/{refund_id}/process", json={}
    )
    assert timed_out.status_code == 502, timed_out.text
    paytabs.provider.refund_error = None

    foreign_reference = f"paytabs-refund-foreign-{uuid.uuid4().hex[:12]}"
    paytabs.provider.refund_responses[foreign_reference] = ProviderRefund(
        provider_reference=foreign_reference,
        status="succeeded",
        amount=Decimal("10.000"),
        currency="JOD",
        original_reference=payment_reference,
        cart_id=str(uuid.uuid4()),
        failure_code="",
    )
    paytabs.use_admin()
    rejected = paytabs.client.post(
        f"/finance/refunds/{refund_id}/resolve",
        json={"provider_reference": foreign_reference},
    )
    assert rejected.status_code == 403, rejected.text
    status, reference, _ = _refund_row(paytabs.factory, refund_id)
    assert status == "processing"
    assert reference is None
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")


def test_provider_refund_without_cart_binding_never_settles(
    paytabs: PayTabsEnv,
) -> None:
    paytabs.provider.refund_overrides = {"cart_id": ""}
    _, intent_id, _, refund_id = _approved_refund(paytabs)
    submitted = paytabs.client.post(f"/finance/refunds/{refund_id}/process", json={})
    assert submitted.status_code == 403, submitted.text
    status, reference, _ = _refund_row(paytabs.factory, refund_id)
    assert status == "processing"
    assert reference
    assert _refund_ledger(paytabs.factory, refund_id) == (0, 0)
    assert _intent_state(paytabs.factory, intent_id) == ("captured", "paid")


def test_refund_submission_is_idempotent_after_restart(
    paytabs: PayTabsEnv,
) -> None:
    """A replay after a "restart" (new session, new provider object) is a no-op.

    The result must come from the committed provider reference, never from the
    in-memory request: the provider is not called twice and no second journal is
    posted.
    """
    _, _, _, refund_id = _approved_refund(paytabs)
    submitted = _process_refund(paytabs, refund_id)
    assert submitted.status_code == 200, submitted.text
    first_reference = submitted.json()["provider_reference"]
    assert first_reference.startswith("paytabs-refund-")

    # Hand the route a brand-new provider object and a brand-new session: the
    # dependency re-resolves per request, which is what a restart looks like.
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(
        "app.services.finance.service.get_payment_provider",
        lambda: paytabs.provider,
    )
    try:
        replay = _process_refund(paytabs, refund_id)
    finally:
        monkeypatch.undo()

    assert replay.status_code == 200, replay.text
    assert replay.json()["provider_reference"] == first_reference
    assert len(paytabs.provider.refund_requests) == 1
    assert _refund_ledger(paytabs.factory, refund_id) == (1, 2)
    assert _refund_row(paytabs.factory, refund_id) == (
        "succeeded",
        first_reference,
        None,
    )



