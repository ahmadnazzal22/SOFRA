from __future__ import annotations

import uuid

import pytest
import sqlalchemy
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.routes.catalog import create_store_branch
from app.main import app
from app.models.catalog import Branch, Brand
from app.models.identity import Role, User
from app.models.stores import Store
from app.schemas.catalog import StoreBranchCreateRequest


def test_store_branch_creation_route_registered() -> None:
    paths = app.openapi()["paths"]
    assert "/stores/{store_id}/branches" in paths
    assert "post" in paths["/stores/{store_id}/branches"]


def _setup_store_and_admin(db_session: Session):
    admin_role = db_session.scalar(
        sqlalchemy.select(Role).where(Role.key == "admin")
    )
    if admin_role is None:
        admin_role = Role(key="admin", name="Admin")
        db_session.add(admin_role)
        db_session.flush()

    admin = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="x",
        role_id=admin_role.id,
        status="active",
    )
    db_session.add(admin)
    db_session.flush()

    store = Store(name="Test Store", is_active=True)
    db_session.add(store)
    db_session.flush()

    brand = Brand(name="Test Brand", review_status="draft", is_active=False)
    db_session.add(brand)
    db_session.flush()

    return admin, store, brand


def test_create_branch_under_existing_store_service_level(test_engine: Engine) -> None:
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"

        admin, store, brand = _setup_store_and_admin(session)
        before = session.query(Branch).filter(Branch.store_id == store.id).count()

        body = StoreBranchCreateRequest(
            brand_id=brand.id,
            name="فرع ثانٍ",
            timezone_name="Asia/Amman",
            address="عنوان اختبار",
            latitude=31.95,
            longitude=35.91,
        )
        branch = create_store_branch(store.id, body, admin, session)
        session.flush()

        after = session.query(Branch).filter(Branch.store_id == store.id).count()
        assert after == before + 1
        assert branch.store_id == store.id
        assert branch.brand_id == brand.id
        assert branch.name == "فرع ثانٍ"
        assert branch.address == "عنوان اختبار"
        assert branch.latitude is not None
        assert branch.longitude is not None
    finally:
        transaction.rollback()
        connection.close()


def test_unauthorized_user_cannot_create_branch(test_engine: Engine) -> None:
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"

        admin, store, brand = _setup_store_and_admin(session)

        customer_role = session.scalar(
            sqlalchemy.select(Role).where(Role.key == "customer")
        )
        if customer_role is None:
            customer_role = Role(key="customer", name="Customer")
            session.add(customer_role)
            session.flush()
        outsider = User(
            phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
            password_hash="x",
            role_id=customer_role.id,
            status="active",
        )
        session.add(outsider)
        session.flush()

        body = StoreBranchCreateRequest(
            brand_id=brand.id,
            name="فرع غير مصرح",
            timezone_name="Asia/Amman",
        )
        try:
            create_store_branch(store.id, body, outsider, session)
            assert False, "Expected authorization denial"
        except HTTPException as exc:
            assert exc.status_code == 403
    finally:
        transaction.rollback()
        connection.close()


def test_cross_store_branch_creation_blocked(test_engine: Engine) -> None:
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"

        admin, store, brand = _setup_store_and_admin(session)

        other_store = Store(name="Other Store", is_active=True)
        session.add(other_store)
        session.flush()

        customer_role = session.scalar(
            sqlalchemy.select(Role).where(Role.key == "customer")
        )
        if customer_role is None:
            customer_role = Role(key="customer", name="Customer")
            session.add(customer_role)
            session.flush()
        outsider = User(
            phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
            password_hash="x",
            role_id=customer_role.id,
            status="active",
        )
        session.add(outsider)
        session.flush()

        body = StoreBranchCreateRequest(
            brand_id=brand.id,
            name="فرع cross-store",
            timezone_name="Asia/Amman",
        )
        try:
            create_store_branch(other_store.id, body, outsider, session)
            assert False, "Expected authorization denial"
        except HTTPException as exc:
            assert exc.status_code == 403
    finally:
        transaction.rollback()
        connection.close()


def test_invalid_branch_data_rejected() -> None:
    # missing required fields
    with pytest.raises(ValidationError):
        StoreBranchCreateRequest(brand_id=uuid.uuid4())
    # invalid timezone
    with pytest.raises(ValidationError):
        StoreBranchCreateRequest(
            brand_id=uuid.uuid4(),
            name="X",
            timezone_name="Invalid/Zone",
        )
    # lat/long mismatch
    with pytest.raises(ValidationError):
        StoreBranchCreateRequest(
            brand_id=uuid.uuid4(),
            name="X",
            timezone_name="Asia/Amman",
            latitude=31.0,
        )


def test_create_branch_unknown_store_returns_404(test_engine: Engine) -> None:
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"

        admin, store, brand = _setup_store_and_admin(session)
        body = StoreBranchCreateRequest(
            brand_id=brand.id,
            name="فرع",
            timezone_name="Asia/Amman",
        )
        try:
            create_store_branch(uuid.uuid4(), body, admin, session)
            assert False, "Expected 404"
        except HTTPException as exc:
            assert exc.status_code == 404
    finally:
        transaction.rollback()
        connection.close()


def test_create_branch_unknown_brand_returns_404(test_engine: Engine) -> None:
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"

        admin, store, brand = _setup_store_and_admin(session)
        body = StoreBranchCreateRequest(
            brand_id=uuid.uuid4(),
            name="فرع",
            timezone_name="Asia/Amman",
        )
        try:
            create_store_branch(store.id, body, admin, session)
            assert False, "Expected 404"
        except HTTPException as exc:
            assert exc.status_code == 404
    finally:
        transaction.rollback()
        connection.close()