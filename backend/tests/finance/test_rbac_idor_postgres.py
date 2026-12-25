"""Real PostgreSQL evidence for finance RBAC and COD actor binding.

This suite starts a throwaway PostgreSQL 18.7 cluster in a temporary directory,
runs the full Alembic chain, and drives the real FastAPI app with real JWTs,
refresh sessions, users, roles and store memberships. Only ``get_db`` and
``get_auth_settings`` are overridden; ``get_current_user`` and ``get_admin_user``
are deliberately left untouched.

The local shared databases are never contacted.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("httpx", reason="FastAPI TestClient needs httpx")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from geoalchemy2.elements import WKTElement  # noqa: E402
from sqlalchemy import create_engine, func, select, text  # noqa: E402
from sqlalchemy.dialects.postgresql import insert  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.api.deps import get_admin_user, get_auth_settings, get_current_user, get_db  # noqa: E402
from app.core.auth_settings import AuthSettings  # noqa: E402
from app.main import app  # noqa: E402
from app.models.authentication import AdminMfaCredential, RefreshSession  # noqa: E402
from app.models.catalog import Branch, Brand  # noqa: E402
from app.models.finance import (  # noqa: E402
    FinanceAuditLog,
    FinanceJournalEntry,
    FinancePaymentIntent,
    FinancePaymentStatusEvent,
    FinanceRefund,
    FinanceWebhookEvent,
)
from app.models.identity import Permission, Role, User  # noqa: E402
from app.models.orders import Order  # noqa: E402
from app.models.stores import Store, StoreMembership, StoreRole, StoreRolePermission  # noqa: E402
from app.services.finance.permissions import (  # noqa: E402
    FINANCE_ROLE_PERMISSION_MATRIX,
)
from app.services.finance.service import FinanceService  # noqa: E402
from app.services.store_permissions import ROLE_PERMISSION_MATRIX  # noqa: E402
from app.services.store_provisioning import provision_store_roles  # noqa: E402
from app.services.tokens import create_access_token  # noqa: E402
from tests.ephemeral_postgres import BIN as _EPHEMERAL_BIN  # noqa: E402
from tests.ephemeral_postgres import INITDB_BIN, PG_CTL_BIN  # noqa: E402

BIN = _EPHEMERAL_BIN
ROOT = Path(__file__).resolve().parents[2]
SETTINGS = AuthSettings(
    jwt_signing_secret=b"r" * 32,
    jwt_algorithm="HS256",
    jwt_issuer="sofra-rbac-tests",
    jwt_audience="sofra-rbac-api",
    otp_hmac_secret=b"o" * 32,
    mfa_encryption_key=b"m" * 32,
)
NOW = datetime.now(timezone.utc)


def _fresh_now() -> datetime:
    """Webhook freshness is checked against wall-clock time at request time.

    A module-level timestamp goes stale in a long suite, which would test the
    fixture's lifetime instead of signature and timestamp validation.
    """
    return datetime.now(timezone.utc)


@dataclass
class Actor:
    key: str
    user_id: uuid.UUID
    token: str
    store_id: uuid.UUID | None = None

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}


@dataclass
class RbacEnv:
    client: TestClient
    factory: sessionmaker[Session]
    actors: dict[str, Actor]
    stores: dict[str, uuid.UUID]
    orders: dict[str, uuid.UUID]
    intents: dict[str, uuid.UUID]
    refunds: dict[str, uuid.UUID]
    courier_id: uuid.UUID
    other_courier_id: uuid.UUID


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
    assert port != 55620, "The shared PostgreSQL port is forbidden."
    return port


def _run(args: list[str]) -> None:
    # pg_ctl daemonizes the server; captured pipes stay open in the child.
    result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(args)}")


@pytest.fixture(scope="module")
def ephemeral_pg() -> Any:
    if not (BIN / INITDB_BIN).exists() or not (BIN / PG_CTL_BIN).exists():
        pytest.skip("PostgreSQL binaries are not available.")

    workdir = Path(
        tempfile.mkdtemp(prefix="sofra-rbac-pg-", dir=str(ROOT.parent))
    )
    data = workdir / "data"
    log = workdir / "postgres.log"
    port = _free_port()
    engine = None
    try:
        _run(
            [
                str(BIN / INITDB_BIN),
                "-D",
                str(data),
                "-U",
                "postgres",
                "--auth=trust",
                "--encoding=UTF8",
                "--locale=C",
                "--no-instructions",
            ]
        )
        _run(
            [
                str(BIN / PG_CTL_BIN),
                "-D",
                str(data),
                "-l",
                str(log),
                "-o",
                f"-p {port} -h 127.0.0.1 -c unix_socket_directories={workdir.as_posix()}",
                "-w",
                "start",
            ]
        )
        admin = create_engine(
            f"postgresql+psycopg://postgres@127.0.0.1:{port}/postgres",
            connect_args={"connect_timeout": 5},
        )
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("CREATE DATABASE sofra_test"))
        admin.dispose()

        schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
        admin_db = create_engine(
            f"postgresql+psycopg://postgres@127.0.0.1:{port}/sofra_test",
            connect_args={"connect_timeout": 5},
        )
        with admin_db.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
            conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
        admin_db.dispose()

        url = f"postgresql+psycopg://postgres@127.0.0.1:{port}/sofra_test"
        engine = create_engine(
            url,
            connect_args={
                "connect_timeout": 5,
                "options": f"-c search_path={schema},public",
            },
        )
        config = Config(str(ROOT / "alembic.ini"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            command.current(config, check_heads=True)

        with Session(engine) as db:
            FinanceService(db, actor="fixture").seed_chart()
            db.commit()

        yield engine, sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        if engine is not None:
            engine.dispose()
        _run([str(BIN / PG_CTL_BIN), "-D", str(data), "-m", "fast", "-w", "stop"])
        shutil.rmtree(workdir, ignore_errors=True)


def _role_id(db: Session, key: str) -> uuid.UUID:
    row = db.scalar(select(Role).where(Role.key == key))
    assert row is not None, f"Migration must seed global role {key!r}"
    return row.id


def _phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _new_user(
    db: Session, global_role: str, *, admin: bool = False
) -> tuple[User, RefreshSession]:
    user = User(
        phone_e164=_phone(),
        password_hash="fixture-not-a-login-test",
        role_id=_role_id(db, global_role),
        status="active",
        phone_verified_at=NOW,
    )
    db.add(user)
    db.flush()
    session = RefreshSession(user_id=user.id, mfa_verified=admin)
    db.add(session)
    db.flush()
    if admin:
        db.add(
            AdminMfaCredential(
                user_id=user.id, encrypted_secret=b"fixture-ciphertext" * 3
            )
        )
        db.flush()
    return user, session


def _new_store(db: Session, name: str) -> uuid.UUID:
    store = Store(name=name)
    db.add(store)
    db.flush()
    provision_store_roles(db, store.id)
    brand = Brand(name=f"{name} brand", is_active=True)
    db.add(brand)
    db.flush()
    branch = Branch(
        brand_id=brand.id,
        store_id=store.id,
        name=f"{name} branch",
        timezone_name="Asia/Amman",
        is_test_data=True,
        data_verification_status="test_fixture",
        review_status="approved",
    )
    db.add(branch)
    db.flush()
    return store.id, branch.id


def _membership(db: Session, user: User, store_id: uuid.UUID, role_key: str) -> None:
    role = db.scalar(
        select(StoreRole).where(
            StoreRole.store_id == store_id, StoreRole.key == role_key
        )
    )
    assert role is not None
    db.add(
        StoreMembership(
            store_id=store_id, user_id=user.id, store_role_id=role.id, status="active"
        )
    )
    db.flush()


def _new_order(
    db: Session, *, customer_id: uuid.UUID, store_id: uuid.UUID, branch_id: uuid.UUID
) -> uuid.UUID:
    order = Order(
        customer_id=customer_id,
        branch_id=branch_id,
        store_id=store_id,
        status="delivered",
        payment_status="unpaid",
        currency="JOD",
        subtotal=Decimal("10.000"),
        delivery_fee=Decimal("0.000"),
        total=Decimal("10.000"),
        promotion_discount=Decimal("0.000"),
        delivery_discount=Decimal("0.000"),
        loyalty_discount=Decimal("0.000"),
        discount_total=Decimal("0.000"),
        loyalty_points_redeemed=0,
        delivery_address="Amman",
        latitude=Decimal("31.9454000"),
        longitude=Decimal("35.9284000"),
        delivery_location=WKTElement("POINT(35.9284 31.9454)", 4326),
        delivery_fee_source="rbac-test",
        is_test_order=True,
        idempotency_key=f"rbac-order-{uuid.uuid4()}",
        request_hash=f"rbac-hash-{uuid.uuid4()}",
    )
    db.add(order)
    db.flush()
    return order.id


def _captured_intent(
    db: Session,
    *,
    order_id: uuid.UUID,
    customer_id: uuid.UUID,
    store_id: uuid.UUID,
    provider_code: str = "manual",
    status: str = "captured",
) -> uuid.UUID:
    intent = FinancePaymentIntent(
        order_id=order_id,
        customer_id=customer_id,
        store_id=store_id,
        amount=Decimal("10.000"),
        currency="JOD",
        method="online",
        status=status,
        provider_code=provider_code,
        provider_reference=f"rbac-{uuid.uuid4()}",
        idempotency_key=f"rbac-intent-{uuid.uuid4()}",
        metadata_json={},
    )
    db.add(intent)
    db.flush()
    return intent.id


def _refund(
    db: Session, *, intent_id: uuid.UUID, order_id: uuid.UUID, actor: str
) -> uuid.UUID:
    row = FinanceRefund(
        payment_intent_id=intent_id,
        order_id=order_id,
        amount=Decimal("4.000"),
        currency="JOD",
        status="requested",
        reason="rbac regression",
        commission_policy="reverse",
        requested_by=actor,
        idempotency_key=f"rbac-refund-{uuid.uuid4()}",
    )
    db.add(row)
    db.flush()
    return row.id


@pytest.fixture
def rbac(ephemeral_pg: Any) -> Any:
    engine, factory = ephemeral_pg
    app.dependency_overrides.clear()

    with factory() as db:
        for key in ("customer", "courier", "admin"):
            db.execute(
                insert(Role)
                .values(key=key, name=key.title())
                .on_conflict_do_nothing(index_elements=["key"])
            )
        db.flush()
        admin_user, admin_session = _new_user(db, "admin", admin=True)
        customer, customer_session = _new_user(db, "customer")
        courier, courier_session = _new_user(db, "courier")
        other_courier, other_courier_session = _new_user(db, "courier")

        store_a, branch_a = _new_store(db, "Store A")
        store_b, branch_b = _new_store(db, "Store B")

        owner, owner_session = _new_user(db, "customer")
        manager, manager_session = _new_user(db, "customer")
        order_staff, order_session = _new_user(db, "customer")
        menu_staff, menu_session = _new_user(db, "customer")
        _membership(db, owner, store_a, "owner")
        _membership(db, manager, store_a, "manager")
        _membership(db, order_staff, store_a, "order_staff")
        _membership(db, menu_staff, store_a, "menu_staff")

        order_a = _new_order(
            db, customer_id=customer.id, store_id=store_a, branch_id=branch_a
        )
        order_b = _new_order(
            db, customer_id=customer.id, store_id=store_b, branch_id=branch_b
        )
        intent_a = _captured_intent(
            db, order_id=order_a, customer_id=customer.id, store_id=store_a
        )
        intent_b = _captured_intent(
            db, order_id=order_b, customer_id=customer.id, store_id=store_b
        )
        intent_webhook = _captured_intent(
            db,
            order_id=order_a,
            customer_id=customer.id,
            store_id=store_a,
            provider_code="test",
            status="pending",
        )
        refund_a = _refund(db, intent_id=intent_a, order_id=order_a, actor="fixture")
        refund_b = _refund(db, intent_id=intent_b, order_id=order_b, actor="fixture")
        db.commit()

        def token_for(user_id: uuid.UUID, session_id: uuid.UUID) -> str:
            return create_access_token(user_id, session_id, SETTINGS)[0]

        actors = {
            "admin": Actor(
                "admin", admin_user.id, token_for(admin_user.id, admin_session.id)
            ),
            "owner": Actor(
                "owner", owner.id, token_for(owner.id, owner_session.id), store_a
            ),
            "manager": Actor(
                "manager",
                manager.id,
                token_for(manager.id, manager_session.id),
                store_a,
            ),
            "order_staff": Actor(
                "order_staff",
                order_staff.id,
                token_for(order_staff.id, order_session.id),
                store_a,
            ),
            "menu_staff": Actor(
                "menu_staff",
                menu_staff.id,
                token_for(menu_staff.id, menu_session.id),
                store_a,
            ),
            "courier": Actor(
                "courier", courier.id, token_for(courier.id, courier_session.id)
            ),
            "other_courier": Actor(
                "other_courier",
                other_courier.id,
                token_for(other_courier.id, other_courier_session.id),
            ),
            "customer": Actor(
                "customer", customer.id, token_for(customer.id, customer_session.id)
            ),
        }

    def override_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_auth_settings] = lambda: SETTINGS
    try:
        with TestClient(app) as client:
            yield RbacEnv(
                client=client,
                factory=factory,
                actors=actors,
                stores={"a": store_a, "b": store_b},
                orders={"a": order_a, "b": order_b},
                intents={"a": intent_a, "b": intent_b, "webhook": intent_webhook},
                refunds={"a": refund_a, "b": refund_b},
                courier_id=courier.id,
                other_courier_id=other_courier.id,
            )
    finally:
        app.dependency_overrides.clear()


def _payment_payload(env: RbacEnv, order_key: str = "a") -> dict[str, Any]:
    return {
        "order_id": str(env.orders[order_key]),
        "idempotency_key": f"rbac-api-{uuid.uuid4()}",
        "amount": "10.000",
        "method": "online",
        "provider_code": "manual",
        "metadata": {},
    }


def _cod_payload(env: RbacEnv, order_key: str, courier_id: uuid.UUID) -> dict[str, Any]:
    return {
        "order_id": str(env.orders[order_key]),
        "courier_id": str(courier_id),
        "collected_amount": "10.000",
        "collected_at": (NOW - timedelta(minutes=1)).isoformat(),
    }


def _webhook_body(
    rbac: RbacEnv,
    *,
    event_id: str,
    sequence: int,
    intent_key: str = "webhook",
    provider: str = "test",
    status: str = "captured",
    reference: str = "provider-ref-1",
) -> bytes:
    return json.dumps(
        {
            "event_id": event_id,
            "provider": provider,
            "payment_intent_id": str(rbac.intents[intent_key]),
            "status": status,
            "provider_reference": reference,
            "sequence": sequence,
            "occurred_at": _fresh_now().isoformat(),
        },
        separators=(",", ":"),
    ).encode("utf-8")


def _webhook_headers(
    body: bytes,
    *,
    secret: str,
    event_id: str,
    timestamp: datetime | None = None,
) -> dict[str, str]:
    sent = str(int((timestamp or _fresh_now()).timestamp()))
    digest = hmac.new(
        secret.encode("utf-8"), sent.encode("ascii") + b"." + body, hashlib.sha256
    ).hexdigest()
    return {
        "x-finance-event-id": event_id,
        "x-finance-signature": f"t={sent},v1={digest}",
    }


def _enable_test_webhook(monkeypatch: pytest.MonkeyPatch, secret: str) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("FINANCE_WEBHOOK_SECRET_TEST", secret)
    monkeypatch.delenv("FINANCE_WEBHOOK_SECRET", raising=False)


def test_real_auth_dependencies_are_not_overridden(rbac: RbacEnv) -> None:
    assert get_current_user not in app.dependency_overrides
    assert get_admin_user not in app.dependency_overrides
    assert set(app.dependency_overrides) == {get_db, get_auth_settings}


def test_finance_grant_matrix_matches_migration_snapshot_and_database(
    rbac: RbacEnv,
) -> None:
    path = ROOT / "migrations" / "versions" / "e20261121_finance_core.py"
    spec = importlib.util.spec_from_file_location("finance_core_migration", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert {
        key: frozenset(value) for key, value in migration.FINANCE_ROLE_GRANTS.items()
    } == FINANCE_ROLE_PERMISSION_MATRIX

    with rbac.factory() as db:
        for role_key in ("owner", "manager", "order_staff", "menu_staff"):
            keys = set(
                db.scalars(
                    select(Permission.key)
                    .join(
                        StoreRolePermission,
                        StoreRolePermission.permission_id == Permission.id,
                    )
                    .join(StoreRole, StoreRole.id == StoreRolePermission.store_role_id)
                    .where(
                        StoreRole.store_id == rbac.stores["a"],
                        StoreRole.key == role_key,
                    )
                )
            )
            expected = set(ROLE_PERMISSION_MATRIX[role_key]) | set(
                FINANCE_ROLE_PERMISSION_MATRIX[role_key]
            )
            assert keys == expected


def test_real_admin_authentication_unlocks_global_finance_control(
    rbac: RbacEnv,
) -> None:
    client = rbac.client
    assert (
        client.get("/finance/chart", headers=rbac.actors["admin"].headers).status_code
        == 200
    )
    assert (
        client.get("/finance/journal", headers=rbac.actors["admin"].headers).status_code
        == 200
    )
    assert client.get("/finance/chart").status_code == 401
    assert (
        client.get(
            "/finance/chart", headers={"Authorization": "Bearer bad"}
        ).status_code
        == 401
    )


def test_owner_has_scoped_finance_permissions_but_no_global_ledger_control(
    rbac: RbacEnv,
) -> None:
    client = rbac.client
    owner = rbac.actors["owner"]
    assert (
        client.post(
            "/finance/payment-intents",
            headers=owner.headers,
            json=_payment_payload(rbac),
        ).status_code
        == 201
    )
    assert (
        client.get(
            f"/finance/reports/restaurant/{rbac.stores['a']}", headers=owner.headers
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/finance/refunds/{rbac.refunds['a']}/approve", headers=owner.headers
        ).status_code
        == 200
    )

    assert client.get("/finance/chart", headers=owner.headers).status_code == 403
    assert client.get("/finance/journal", headers=owner.headers).status_code == 403
    assert (
        client.post(
            "/finance/settlements",
            headers=owner.headers,
            json={
                "store_id": str(rbac.stores["a"]),
                "starts_at": (NOW - timedelta(days=1)).isoformat(),
                "ends_at": NOW.isoformat(),
                "idempotency_key": f"rbac-settlement-{uuid.uuid4()}",
            },
        ).status_code
        == 403
    )


def test_manager_has_payment_and_report_access_but_cannot_approve_refunds(
    rbac: RbacEnv,
) -> None:
    client = rbac.client
    manager = rbac.actors["manager"]
    assert (
        client.post(
            "/finance/payment-intents",
            headers=manager.headers,
            json=_payment_payload(rbac),
        ).status_code
        == 201
    )
    assert (
        client.get(
            f"/finance/reports/restaurant/{rbac.stores['a']}", headers=manager.headers
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/finance/refunds/{rbac.refunds['a']}/approve", headers=manager.headers
        ).status_code
        == 403
    )
    assert client.get("/finance/journal", headers=manager.headers).status_code == 403


@pytest.mark.parametrize("role_key", ["order_staff", "menu_staff"])
def test_non_finance_store_roles_are_denied(rbac: RbacEnv, role_key: str) -> None:
    actor = rbac.actors[role_key]
    assert (
        rbac.client.post(
            "/finance/payment-intents",
            headers=actor.headers,
            json=_payment_payload(rbac),
        ).status_code
        == 403
    )
    assert (
        rbac.client.get(
            f"/finance/reports/restaurant/{rbac.stores['a']}", headers=actor.headers
        ).status_code
        == 403
    )
    assert rbac.client.get("/finance/journal", headers=actor.headers).status_code == 403


def test_customer_is_denied_all_finance_surfaces(rbac: RbacEnv) -> None:
    customer = rbac.actors["customer"]
    assert (
        rbac.client.post(
            "/finance/payment-intents",
            headers=customer.headers,
            json=_payment_payload(rbac),
        ).status_code
        == 403
    )
    assert (
        rbac.client.get(
            f"/finance/reports/restaurant/{rbac.stores['a']}", headers=customer.headers
        ).status_code
        == 403
    )
    assert (
        rbac.client.get("/finance/chart", headers=customer.headers).status_code == 403
    )


def test_cross_store_uuid_attempts_are_blocked_for_scoped_actors(rbac: RbacEnv) -> None:
    client = rbac.client
    owner = rbac.actors["owner"]
    manager = rbac.actors["manager"]

    assert (
        client.post(
            "/finance/payment-intents",
            headers=owner.headers,
            json=_payment_payload(rbac, "b"),
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/finance/reports/restaurant/{rbac.stores['b']}", headers=manager.headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/finance/refunds/{rbac.refunds['b']}/approve", headers=owner.headers
        ).status_code
        == 403
    )

    # Global admin may cross store boundaries by design.
    assert (
        client.get(
            f"/finance/reports/restaurant/{rbac.stores['b']}",
            headers=rbac.actors["admin"].headers,
        ).status_code
        == 200
    )


def test_cod_courier_is_bound_to_authenticated_actor(rbac: RbacEnv) -> None:
    client = rbac.client
    courier = rbac.actors["courier"]

    own = client.post(
        "/finance/cod/collections",
        headers=courier.headers,
        json=_cod_payload(rbac, "a", rbac.courier_id),
    )
    assert own.status_code == 201, own.text
    assert own.json()["courier_id"] == str(rbac.courier_id)

    wrong_courier = client.post(
        "/finance/cod/collections",
        headers=courier.headers,
        json=_cod_payload(rbac, "b", rbac.other_courier_id),
    )
    assert wrong_courier.status_code == 403, wrong_courier.text

    owner_for_another = client.post(
        "/finance/cod/collections",
        headers=rbac.actors["owner"].headers,
        json=_cod_payload(rbac, "b", rbac.courier_id),
    )
    assert owner_for_another.status_code == 403, owner_for_another.text

    customer_attempt = client.post(
        "/finance/cod/collections",
        headers=rbac.actors["customer"].headers,
        json=_cod_payload(rbac, "b", rbac.courier_id),
    )
    assert customer_attempt.status_code == 403, customer_attempt.text

    admin_record = client.post(
        "/finance/cod/collections",
        headers=rbac.actors["admin"].headers,
        json=_cod_payload(rbac, "b", rbac.courier_id),
    )
    assert admin_record.status_code == 201, admin_record.text


def test_webhook_needs_no_admin_jwt_and_rejects_forged_or_stale_signatures(
    rbac: RbacEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "provider-secret-rbac"
    _enable_test_webhook(monkeypatch, secret)
    body = _webhook_body(rbac, event_id="evt-auth-1", sequence=1)
    headers = _webhook_headers(body, secret=secret, event_id="evt-auth-1")

    # No Authorization header: provider signature is the only credential.
    first = rbac.client.post("/finance/webhooks/test", content=body, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["created"] is True

    forged = rbac.client.post(
        "/finance/webhooks/test",
        content=body,
        headers={**headers, "x-finance-signature": "t=1,v1=deadbeef"},
    )
    assert forged.status_code == 403, forged.text

    stale = rbac.client.post(
        "/finance/webhooks/test",
        content=body,
        headers=_webhook_headers(
            body,
            secret=secret,
            event_id="evt-auth-2",
            timestamp=_fresh_now() - timedelta(hours=1),
        ),
    )
    assert stale.status_code == 403, stale.text

    missing_headers = rbac.client.post("/finance/webhooks/test", content=body)
    assert missing_headers.status_code == 400

    unknown = rbac.client.post(
        "/finance/webhooks/unknown", content=body, headers=headers
    )
    assert unknown.status_code == 404

    monkeypatch.delenv("FINANCE_WEBHOOK_SECRET_TEST")
    unconfigured = rbac.client.post(
        "/finance/webhooks/test", content=body, headers=headers
    )
    assert unconfigured.status_code == 503


def test_webhook_event_provider_and_intent_are_signed_and_bound(
    rbac: RbacEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "provider-secret-binding"
    _enable_test_webhook(monkeypatch, secret)
    body = _webhook_body(rbac, event_id="evt-bind-1", sequence=1)
    headers = _webhook_headers(body, secret=secret, event_id="evt-bind-1")

    identity_mismatch = rbac.client.post(
        "/finance/webhooks/test",
        content=body,
        headers={**headers, "x-finance-event-id": "different-event"},
    )
    assert identity_mismatch.status_code == 400, identity_mismatch.text

    provider_mismatch = _webhook_body(
        rbac, event_id="evt-bind-2", sequence=1, provider="other"
    )
    mismatch_response = rbac.client.post(
        "/finance/webhooks/test",
        content=provider_mismatch,
        headers=_webhook_headers(
            provider_mismatch, secret=secret, event_id="evt-bind-2"
        ),
    )
    assert mismatch_response.status_code == 400, mismatch_response.text

    wrong_intent = _webhook_body(
        rbac, event_id="evt-bind-3", sequence=1, intent_key="a"
    )
    wrong_response = rbac.client.post(
        "/finance/webhooks/test",
        content=wrong_intent,
        headers=_webhook_headers(wrong_intent, secret=secret, event_id="evt-bind-3"),
    )
    assert wrong_response.status_code == 403, wrong_response.text

    bad_status = _webhook_body(
        rbac, event_id="evt-bind-4", sequence=1, status="unknown"
    )
    status_response = rbac.client.post(
        "/finance/webhooks/test",
        content=bad_status,
        headers=_webhook_headers(bad_status, secret=secret, event_id="evt-bind-4"),
    )
    assert status_response.status_code == 400, status_response.text


def test_webhook_replay_dedupe_and_ordering_have_one_ledger_effect(
    rbac: RbacEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "provider-secret-ordering"
    _enable_test_webhook(monkeypatch, secret)
    body = _webhook_body(rbac, event_id="evt-order-2", sequence=2)
    headers = _webhook_headers(body, secret=secret, event_id="evt-order-2")

    first = rbac.client.post("/finance/webhooks/test", content=body, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "processed"

    replay = rbac.client.post("/finance/webhooks/test", content=body, headers=headers)
    assert replay.status_code == 200, replay.text
    assert replay.json()["created"] is False

    stale_body = _webhook_body(rbac, event_id="evt-order-1", sequence=1)
    stale = rbac.client.post(
        "/finance/webhooks/test",
        content=stale_body,
        headers=_webhook_headers(stale_body, secret=secret, event_id="evt-order-1"),
    )
    assert stale.status_code == 200, stale.text
    assert stale.json()["status"] == "ignored"

    newer_body = _webhook_body(rbac, event_id="evt-order-3", sequence=3)
    newer = rbac.client.post(
        "/finance/webhooks/test",
        content=newer_body,
        headers=_webhook_headers(newer_body, secret=secret, event_id="evt-order-3"),
    )
    assert newer.status_code == 200, newer.text
    assert newer.json()["status"] == "processed"

    with rbac.factory() as db:
        journal_count = db.scalar(
            select(func.count())
            .select_from(FinanceJournalEntry)
            .where(FinanceJournalEntry.source_id == str(rbac.intents["webhook"]))
        )
        status_events = db.scalar(
            select(func.count())
            .select_from(FinancePaymentStatusEvent)
            .where(FinancePaymentStatusEvent.intent_id == rbac.intents["webhook"])
        )
        events = list(
            db.scalars(
                select(FinanceWebhookEvent).where(
                    FinanceWebhookEvent.event_id.like("evt-order-%")
                )
            )
        )
    assert journal_count == 1
    assert status_events == 1
    assert {row.event_id: row.status for row in events} == {
        "evt-order-1": "ignored",
        "evt-order-2": "processed",
        "evt-order-3": "processed",
    }


def test_webhook_audit_records_metadata_only(
    rbac: RbacEnv, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "provider-secret-audit"
    _enable_test_webhook(monkeypatch, secret)
    body = _webhook_body(
        rbac, event_id="evt-audit-secret", sequence=7, reference="secret-ref-9"
    )
    response = rbac.client.post(
        "/finance/webhooks/test",
        content=body,
        headers=_webhook_headers(body, secret=secret, event_id="evt-audit-secret"),
    )
    assert response.status_code == 200, response.text

    with rbac.factory() as db:
        rows = list(
            db.scalars(
                select(FinanceAuditLog).where(
                    FinanceAuditLog.action == "webhook.processed"
                )
            )
        )
    assert rows
    serialized = "\n".join(
        f"{row.entity_id}|{json.dumps(row.detail_json, ensure_ascii=False)}"
        for row in rows
    )
    assert "evt-audit-secret" not in serialized
    assert "secret-ref-9" not in serialized
    assert "provider-secret-audit" not in serialized
    assert '"provider": "test"' in serialized
    assert '"sequence": 7' in serialized
