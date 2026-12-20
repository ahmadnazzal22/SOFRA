"""HTTP-level tests for the financial command API.

These tests use the isolated SQLite finance fixture and override FastAPI
dependencies: no shared database, no real authentication provider, no network
calls and no production provider credentials are involved.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("httpx", reason="FastAPI TestClient needs httpx")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event, func, select  # noqa: E402
from sqlalchemy.exc import IntegrityError, OperationalError  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.api.deps import get_admin_user, get_current_user  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.finance import FinanceChargeback, FinanceJournalEntry  # noqa: E402
from app.services.authorization import AuthorizationDenied  # noqa: E402
from app.services.finance import permissions as finance_permissions  # noqa: E402
from app.services.finance.ledger.entries import credit, debit  # noqa: E402
from app.services.finance.service import FinanceService  # noqa: E402


def _actor(global_role: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        global_role=SimpleNamespace(key=global_role) if global_role else None,
    )


@pytest.fixture()
def api(finance_db, monkeypatch):
    """Return a TestClient whose database/auth dependencies are isolated."""
    admin = _actor("admin")
    staff = _actor("store_staff")

    # The isolated fixture intentionally has no RBAC tables; scoped endpoints
    # are wired through this helper, which individual tests may rebind.
    monkeypatch.setattr(
        finance_permissions, "require_store_permission", lambda *args, **kwargs: None
    )

    def override_db():
        yield finance_db.session

    def override_current_user():
        return staff

    def override_admin_user():
        if admin.global_role is None or admin.global_role.key != "admin":
            raise AuthorizationDenied("Insufficient permissions.")
        return admin

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_current_user
    app.dependency_overrides[get_admin_user] = override_admin_user
    try:
        with TestClient(app) as client:
            yield client, finance_db, admin, staff
    finally:
        app.dependency_overrides.clear()


def test_admin_journal_post_is_idempotent_and_rejects_float(api):
    client, fixture, _, _ = api
    payload = {
        "reference": "manual-adjustment",
        "postings": [
            {"account": "cash.korsera", "side": "debit", "amount": "5.000"},
            {"account": "revenue.other", "side": "credit", "amount": "5.000"},
        ],
        "idempotency_key": "manual-adjustment-001",
        "source_type": "manual",
    }
    first = client.post("/finance/journal", json=payload)
    assert first.status_code == 201, first.text
    second = client.post("/finance/journal", json=payload)
    assert second.status_code == 201, second.text
    assert first.json()["id"] == second.json()["id"]
    count = fixture.session.scalar(
        select(func.count()).select_from(FinanceJournalEntry)
    )
    assert count == 1

    bad = dict(payload)
    bad["idempotency_key"] = "manual-adjustment-float"
    bad["postings"] = [
        {"account": "cash.korsera", "side": "debit", "amount": 5.0},
        {"account": "revenue.other", "side": "credit", "amount": 5.0},
    ]
    rejected = client.post("/finance/journal", json=bad)
    assert rejected.status_code == 422


def test_non_admin_cannot_post_manual_journal(api):
    client, _, _, staff = api

    # get_admin_user sees the override's admin actor; simulate a non-admin by
    # temporarily replacing the dependency with the staff actor.
    def override_admin_user():
        if staff.global_role is None or staff.global_role.key != "admin":
            from fastapi import HTTPException

            raise HTTPException(status_code=403, detail="Insufficient permissions.")
        return staff

    app.dependency_overrides[get_admin_user] = override_admin_user
    response = client.post(
        "/finance/journal",
        json={
            "reference": "unauthorised",
            "postings": [
                {"account": "cash.korsera", "side": "debit", "amount": "1.000"},
                {"account": "revenue.other", "side": "credit", "amount": "1.000"},
            ],
            "idempotency_key": "unauthorised-001",
            "source_type": "manual",
        },
    )
    assert response.status_code == 403


def test_non_admin_cannot_record_chargeback(api):
    """Regression: a scoped/customer actor must never post a chargeback journal."""
    client, fixture, _, staff = api
    order_id = fixture.order(total="10.000")
    fixture.commit()
    intent = client.post(
        "/finance/payment-intents",
        json={
            "order_id": str(order_id),
            "idempotency_key": "chargeback-auth-intent",
            "amount": "10.000",
            "method": "cod",
        },
    )
    assert intent.status_code == 201, intent.text
    intent_id = intent.json()["id"]

    from fastapi import HTTPException

    def deny_admin():
        raise HTTPException(status_code=403, detail="Insufficient permissions.")

    original_admin_override = app.dependency_overrides[get_admin_user]
    app.dependency_overrides[get_admin_user] = deny_admin
    try:
        response = client.post(
            "/finance/chargebacks",
            json={
                "payment_intent_id": intent_id,
                "provider_case_id": "cb-auth-gap",
                "amount": "10.000",
                "reason": "unauthorised attempt",
            },
        )
        assert response.status_code == 403
    finally:
        app.dependency_overrides[get_admin_user] = original_admin_override

    assert (
        fixture.session.scalar(select(func.count()).select_from(FinanceChargeback)) == 0
    )


def test_non_admin_cannot_approve_cod_reconciliation(api, fixed_now):
    """COD approval posts a real journal, so it must stay admin-only."""
    client, fixture, _, _ = api
    service = fixture.service
    courier = fixture.user()
    collection = service.record_cod_collection(
        order_id=fixture.order(total="5.000"),
        courier_id=courier,
        collected_amount=Decimal("5.000"),
        collected_at=fixed_now,
    )
    service.record_handover(
        courier_id=courier,
        collection_ids=[collection.id],
        handed_amount=Decimal("5.000"),
        handed_at=fixed_now + timedelta(hours=1),
        idempotency_key="cod-api-handover",
    )
    reconciliation = service.reconcile_cod(
        courier_id=courier,
        starts_at=fixed_now - timedelta(hours=1),
        ends_at=fixed_now + timedelta(hours=2),
        variance_policy="post_on_approval",
        idempotency_key="cod-api-reconciliation",
    )
    fixture.commit()

    from fastapi import HTTPException

    def deny_admin():
        raise HTTPException(status_code=403, detail="Insufficient permissions.")

    original = app.dependency_overrides[get_admin_user]
    app.dependency_overrides[get_admin_user] = deny_admin
    try:
        response = client.post(
            f"/finance/cod/reconciliations/{reconciliation.id}/approve"
        )
        assert response.status_code == 403
    finally:
        app.dependency_overrides[get_admin_user] = original

    count = fixture.session.scalar(
        select(func.count())
        .select_from(FinanceJournalEntry)
        .where(FinanceJournalEntry.source_type == "cod_reconciliation")
    )
    assert count == 0


def test_scoped_permission_required_and_admin_bypass(api, monkeypatch):
    client, fixture, _, staff = api
    store_id, _ = fixture.store_and_branch()
    fixture.order(pair=(store_id, _))
    fixture.commit()

    def denied(*args, **kwargs):
        raise AuthorizationDenied("no finance permission")

    monkeypatch.setattr(finance_permissions, "require_store_permission", denied)
    blocked = client.get(f"/finance/reports/restaurant/{store_id}")
    assert blocked.status_code == 403

    monkeypatch.setattr(
        finance_permissions, "require_store_permission", lambda *a, **k: None
    )
    allowed = client.get(f"/finance/reports/restaurant/{store_id}")
    assert allowed.status_code == 200, allowed.text
    assert "due_to_restaurant" in allowed.json()


def test_payment_intent_idempotency_and_scoped_denial(api, monkeypatch):
    client, fixture, _, _ = api
    order_id = fixture.order(total="10.000")
    fixture.commit()
    payload = {
        "order_id": str(order_id),
        "idempotency_key": "intent-api-001",
        "amount": "10.000",
        "method": "cod",
    }
    first = client.post("/finance/payment-intents", json=payload)
    assert first.status_code == 201, first.text
    second = client.post("/finance/payment-intents", json=payload)
    assert second.status_code == 201, second.text
    assert first.json()["id"] == second.json()["id"]

    def denied(*args, **kwargs):
        raise AuthorizationDenied("no payment permission")

    monkeypatch.setattr(finance_permissions, "require_store_permission", denied)
    third = client.post(
        "/finance/payment-intents",
        json={**payload, "idempotency_key": "intent-api-002"},
    )
    assert third.status_code == 403


def test_webhook_signature_replay_and_missing_secret(api, monkeypatch):
    client, fixture, _, _ = api
    order_id = fixture.order(total="7.500")
    fixture.commit()
    intent_payload = {
        "order_id": str(order_id),
        "idempotency_key": "webhook-intent-001",
        "amount": "7.500",
        "method": "cod",
    }
    created = client.post("/finance/payment-intents", json=intent_payload)
    assert created.status_code == 201, created.text
    intent_id = created.json()["id"]

    secret = "unit-test-webhook-secret"
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("FINANCE_WEBHOOK_SECRET", secret)
    raw = json.dumps(
        {
            "event_id": "event-api-001",
            "provider": "test",
            "payment_intent_id": intent_id,
            "status": "captured",
            "provider_reference": "evt-1",
            "sequence": 1,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = hmac.new(
        secret.encode("utf-8"), timestamp.encode("ascii") + b"." + raw, hashlib.sha256
    ).hexdigest()
    headers = {
        "x-finance-event-id": "event-api-001",
        "x-finance-signature": f"t={timestamp},v1={signature}",
    }
    first = client.post("/finance/webhooks/test", content=raw, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["created"] is True
    replay = client.post("/finance/webhooks/test", content=raw, headers=headers)
    assert replay.status_code == 200, replay.text
    assert replay.json()["created"] is False
    count = fixture.session.scalar(
        select(func.count()).select_from(FinanceJournalEntry)
    )
    assert count == 1

    forged = client.post(
        "/finance/webhooks/test",
        content=raw,
        headers={
            **headers,
            "x-finance-event-id": "event-api-002",
            "x-finance-signature": "t=0,v1=deadbeef",
        },
    )
    assert forged.status_code == 403

    monkeypatch.delenv("FINANCE_WEBHOOK_SECRET")
    monkeypatch.delenv("FINANCE_WEBHOOK_SECRET_TEST", raising=False)
    unconfigured = client.post("/finance/webhooks/test", content=raw, headers=headers)
    assert unconfigured.status_code == 503


def test_exports_are_bom_csv_and_searchable_arabic_pdf(api):
    client, _, _, _ = api
    csv_response = client.get("/finance/exports/trial-balance?format=csv")
    assert csv_response.status_code == 200
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    assert "attachment" in csv_response.headers["content-disposition"]

    pdf_response = client.get("/finance/exports/trial-balance?format=pdf")
    assert pdf_response.status_code == 200
    assert pdf_response.content.startswith(b"%PDF-")
    pypdf = pytest.importorskip("pypdf", reason="PDF text extraction needs pypdf")
    text = "\n".join(
        page.extract_text() or ""
        for page in pypdf.PdfReader(io.BytesIO(pdf_response.content)).pages
    )
    assert "ميزان المراجعة" in text
    assert "الحساب" in text
    assert "\ufffd" not in text


def test_concurrent_duplicate_journal_writes_upload_once(finance_db):
    """Two sessions racing the same idempotency key cannot double-post."""
    from sqlalchemy.pool import NullPool

    from app.db.base import Base

    handle, path = tempfile.mkstemp(prefix="finance-race-", suffix=".sqlite")
    os.close(handle)
    url = "sqlite:///" + Path(path).as_posix()
    engine = create_engine(
        url, connect_args={"check_same_thread": False}, poolclass=NullPool
    )

    @event.listens_for(engine, "connect")
    def _shim(dbapi_connection, _record):
        dbapi_connection.create_function("AsEWKB", 1, lambda value: value)

    with engine.begin() as connection:
        for statement in finance_db.parent_ddl.strip().split(";"):
            if statement.strip():
                connection.exec_driver_sql(statement)
    Base.metadata.create_all(engine, tables=finance_db.finance_tables)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        with factory() as seed_session:
            FinanceService(seed_session, actor="test.admin").seed_chart()
            seed_session.commit()

        payload = dict(
            reference="race",
            idempotency_key="race-key",
            source_type="manual",
            postings=(debit("cash.korsera", "1.000"), credit("revenue.other", "1.000")),
        )

        def post_once():
            with factory() as session:
                try:
                    FinanceService(session, actor="test.admin").post_journal(**payload)
                    session.commit()
                    return "ok"
                except (IntegrityError, OperationalError):
                    session.rollback()
                    return "rejected"
                finally:
                    session.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: post_once(), range(2)))

        # One caller wins; the other either sees the stored row (idempotent
        # replay) or is rejected by the unique key/lock. Both must leave one row.
        assert outcomes, outcomes
        with factory() as check:
            count = check.scalar(select(func.count()).select_from(FinanceJournalEntry))
        assert count == 1
    finally:
        engine.dispose()
        os.remove(path)


def test_file_backed_sqlite_dashboard_routes(finance_db):
    """Regression: Browser E2E found 500s only on a file-backed SQLite DB.

    The in-memory fixture masks a nested-cursor bug in SqlLedgerStore and did
    not cover the admin-only periods route. Exercise both against a real file.
    """
    from sqlalchemy.pool import StaticPool

    from app.db.base import Base

    handle, path = tempfile.mkstemp(prefix="finance-file-", suffix=".sqlite")
    os.close(handle)
    engine = create_engine(
        "sqlite:///" + Path(path).as_posix(),
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _shim(dbapi_connection, _record):
        dbapi_connection.create_function("AsEWKB", 1, lambda value: value)

    with engine.begin() as connection:
        for statement in finance_db.parent_ddl.strip().split(";"):
            if statement.strip():
                connection.exec_driver_sql(statement)
    Base.metadata.create_all(engine, tables=finance_db.finance_tables)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    admin = _actor("admin")

    def override_db():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    try:
        with factory() as session:
            FinanceService(session, actor="test.admin").seed_chart()
            session.commit()

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_admin_user] = lambda: admin
        with TestClient(app) as client:
            for endpoint in (
                "/finance/periods",
                "/finance/reports/overview",
                "/finance/reports/payables",
            ):
                response = client.get(endpoint)
                assert response.status_code == 200, (endpoint, response.text)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
        os.remove(path)


# ------------------------------------------------- provider-error disclosure
def test_customer_visa_provider_error_never_reaches_the_client(api, monkeypatch):
    """A provider failure must not echo provider text, hosts or identifiers.

    ``PaymentProviderError`` messages can carry the request URL, a profile id or
    an echoed header value, so the route answers with a stable 502 body.
    """
    from app.services.payments import PaymentProviderError

    client, fixture, _, staff = api
    order_id = fixture.order(total="12.000", customer_id=staff.id)
    provider_text = (
        "PayTabs request failed: 400 from https://secure-jordan.paytabs.com "
        "profile_id=998877 Authorization=sk_live_ABC123 order=ACCT-42"
    )

    def _boom(self, **kwargs):  # noqa: ANN003 - matches the service signature
        raise PaymentProviderError(provider_text)

    monkeypatch.setattr(FinanceService, "start_visa_payment", _boom)

    response = client.post(
        "/finance/payment-intents/customer",
        json={
            "order_id": str(order_id),
            "method": "visa",
            "idempotency_key": "visa-provider-leak-001",
        },
    )

    assert response.status_code == 502, response.text
    body = response.text
    assert response.json()["detail"] == (
        "The payment provider could not start this payment."
    )
    for fragment in (
        "PayTabs",
        "paytabs.com",
        "secure-jordan",
        "998877",
        "sk_live",
        "ACCT-42",
        "Authorization",
    ):
        assert fragment not in body, fragment
