"""Provisioning helpers for the development database.

These cover the two commands approved for the ``sofra_dev`` repair:

* ``app.scripts.seed_global_roles`` — insert only the missing global roles;
* ``app.scripts.create_test_customer`` — one synthetic verified customer.

The database assertions run inside a savepoint that is always rolled back, so
``sofra_test`` is never modified.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.models.authentication import AuthAuditLog
from app.models.identity import Role, User
from app.scripts.create_test_customer import (
    SyntheticAccountError,
    create_verified_customer,
    is_synthetic_account,
    mask_phone,
    rotate_synthetic_password,
    validate_account_target,
)
from app.scripts.seed_global_roles import (
    GLOBAL_ROLES,
    SeedTargetError,
    seed_global_roles,
    validate_seed_target,
)
from app.services.password import verify_password

PASSWORD = "Synthetic-test-2026!"


@pytest.fixture
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


# --- seed_global_roles guards -------------------------------------------------


def test_seed_target_rejects_the_test_database() -> None:
    with pytest.raises(SeedTargetError, match="sofra_test"):
        validate_seed_target("sofra_test", "sofra_test")


@pytest.mark.parametrize(
    "confirmation", [None, "", "sofra_test", "postgres", "sofra_dev "]
)
def test_seed_target_requires_an_exact_confirmation(confirmation: str | None) -> None:
    with pytest.raises(SeedTargetError):
        validate_seed_target("sofra_dev", confirmation)


def test_seed_target_accepts_a_confirmed_development_database() -> None:
    validate_seed_target("sofra_dev", "sofra_dev")


# --- seed_global_roles behaviour ---------------------------------------------


def test_seeding_adds_only_the_missing_global_roles(db_session: Session) -> None:
    expected_keys = {key for key, _ in GLOBAL_ROLES}
    before = set(
        db_session.scalars(select(Role.key).where(Role.key.in_(expected_keys)))
    )
    missing = sorted(expected_keys - before)

    added = seed_global_roles(db_session)

    assert sorted(added) == missing
    assert set(db_session.scalars(select(Role.key))) >= expected_keys


def test_seeding_is_idempotent(db_session: Session) -> None:
    seed_global_roles(db_session)
    counts = {key: _role_count(db_session, key) for key, _ in GLOBAL_ROLES}

    assert seed_global_roles(db_session) == []
    assert {key: _role_count(db_session, key) for key, _ in GLOBAL_ROLES} == counts
    assert all(count == 1 for count in counts.values())


def test_seeding_never_renames_an_existing_role(db_session: Session) -> None:
    customer = db_session.scalar(select(Role).where(Role.key == "customer"))
    if customer is None:
        customer = Role(key="customer", name="Custom Name")
        db_session.add(customer)
        db_session.flush()
    else:
        customer.name = "Custom Name"
        db_session.flush()

    seed_global_roles(db_session)

    assert db_session.scalar(select(Role.name).where(Role.key == "customer")) == (
        "Custom Name"
    )


def _role_count(session: Session, key: str) -> int:
    return len(list(session.scalars(select(Role.id).where(Role.key == key))))


# --- create_test_customer guards ---------------------------------------------


def test_account_target_rejects_the_test_database() -> None:
    with pytest.raises(SyntheticAccountError, match="sofra_test"):
        validate_account_target("sofra_test", "sofra_test")


@pytest.mark.parametrize("confirmation", [None, "", "sofra_test", "sofra_dev "])
def test_account_target_requires_an_exact_confirmation(
    confirmation: str | None,
) -> None:
    with pytest.raises(SyntheticAccountError):
        validate_account_target("sofra_dev", confirmation)


def test_account_target_accepts_a_confirmed_development_database() -> None:
    validate_account_target("sofra_dev", "sofra_dev")


# --- create_test_customer behaviour ------------------------------------------


def test_customer_is_created_active_and_phone_verified(db_session: Session) -> None:
    seed_global_roles(db_session)
    phone = f"+96279{uuid.uuid4().int % 10**7:07d}"

    user = create_verified_customer(db_session, phone, PASSWORD)

    assert user.phone_e164 == phone
    assert user.status == "active"
    assert user.phone_verified_at is not None
    assert user.global_role is not None
    assert user.global_role.key == "customer"
    assert user.password_hash != PASSWORD
    assert verify_password(user.password_hash, PASSWORD)


def test_creation_records_a_credential_free_audit_event(db_session: Session) -> None:
    seed_global_roles(db_session)
    phone = f"+96278{uuid.uuid4().int % 10**7:07d}"

    user = create_verified_customer(db_session, phone, PASSWORD)
    db_session.flush()

    event = db_session.scalar(
        select(AuthAuditLog)
        .where(
            AuthAuditLog.subject_user_id == user.id,
            AuthAuditLog.event_type == "auth.phone.verified",
        )
        .order_by(AuthAuditLog.created_at.desc())
    )
    assert event is not None
    assert event.details == {"method": "synthetic_test_account"}
    assert PASSWORD not in str(event.details)


def test_creation_refuses_an_existing_phone_number(db_session: Session) -> None:
    seed_global_roles(db_session)
    phone = f"+96277{uuid.uuid4().int % 10**7:07d}"
    create_verified_customer(db_session, phone, PASSWORD)

    with pytest.raises(SyntheticAccountError, match="already exists"):
        create_verified_customer(db_session, phone, "Another-test-2026!")

    assert (
        len(list(db_session.scalars(select(User.id).where(User.phone_e164 == phone))))
        == 1
    )


def test_creation_refuses_a_short_password(db_session: Session) -> None:
    seed_global_roles(db_session)

    with pytest.raises(SyntheticAccountError, match="at least 12"):
        create_verified_customer(
            db_session, f"+96276{uuid.uuid4().int % 10**7:07d}", "too-short"
        )


def test_creation_requires_the_customer_role(db_session: Session) -> None:
    customer = db_session.scalar(select(Role).where(Role.key == "customer"))
    if customer is not None:
        # The role is a foreign-key parent; move the users that reference it in
        # this throw-away transaction so the delete can happen at all.
        db_session.execute(
            User.__table__.update()
            .where(User.role_id == customer.id)
            .values(role_id=None)
        )
        db_session.delete(customer)
        db_session.flush()

    with pytest.raises(SyntheticAccountError, match="customer role is missing"):
        create_verified_customer(
            db_session, f"+96275{uuid.uuid4().int % 10**7:07d}", PASSWORD
        )


def test_mask_phone_hides_all_but_the_last_two_digits() -> None:
    masked = mask_phone("+962790000004")
    assert masked.endswith("04")
    assert masked[:-2] == "*" * 11


# --- password rotation is limited to the synthetic account -------------------


def test_created_account_carries_the_synthetic_marker(db_session: Session) -> None:
    seed_global_roles(db_session)
    user = create_verified_customer(
        db_session, f"+96274{uuid.uuid4().int % 10**7:07d}", PASSWORD
    )

    assert is_synthetic_account(db_session, user.id) is True


def test_rotation_only_touches_the_synthetic_account(db_session: Session) -> None:
    seed_global_roles(db_session)
    user = create_verified_customer(
        db_session, f"+96273{uuid.uuid4().int % 10**7:07d}", PASSWORD
    )

    rotate_synthetic_password(db_session, user, "Rotated-test-2026!")
    db_session.flush()

    assert verify_password(user.password_hash, "Rotated-test-2026!")
    assert not verify_password(user.password_hash, PASSWORD)
    assert user.status == "active"


def test_rotation_refuses_an_account_it_did_not_create(db_session: Session) -> None:
    seed_global_roles(db_session)
    customer = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert customer is not None
    user = User(
        phone_e164=f"+96272{uuid.uuid4().int % 10**7:07d}",
        password_hash="not-a-real-hash",
        role_id=customer.id,
        status="active",
    )
    db_session.add(user)
    db_session.flush()

    with pytest.raises(SyntheticAccountError, match="did not create"):
        rotate_synthetic_password(db_session, user, "Rotated-test-2026!")
