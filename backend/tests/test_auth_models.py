from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import ForeignKeyConstraint, func, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, configure_mappers

from app import models
from app.db.base import Base

EXPECTED_TABLES = {
    "users",
    "roles",
    "permissions",
    "stores",
    "store_roles",
    "store_role_permissions",
    "store_memberships",
    "account_invitations",
    "phone_verification_codes",
    "phone_verification_limits",
    "refresh_sessions",
    "refresh_token_history",
    "auth_audit_logs",
}


@pytest.fixture
def db_session(test_engine):
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _user(phone: str = "+962790000001", role_id=None) -> models.User:
    return models.User(
        phone_e164=phone,
        password_hash="argon2id$test-hash-placeholder",
        role_id=role_id,
        status="active",
    )


def _role(session: Session, key: str) -> models.Role:
    role = session.scalar(select(models.Role).where(models.Role.key == key))
    if role is None:
        role = models.Role(key=key, name=key.title())
        session.add(role)
        session.flush()
    return role


def test_all_auth_models_are_registered_and_mappers_configure() -> None:
    configure_mappers()
    assert EXPECTED_TABLES <= set(Base.metadata.tables)
    assert len(EXPECTED_TABLES) == 13


def test_user_phone_is_unique_and_global_role_is_optional(db_session: Session) -> None:
    user = _user()
    db_session.add(user)
    db_session.flush()
    assert user.global_role is None

    db_session.add(_user())
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_invalid_phone_and_missing_password_are_rejected(db_session: Session) -> None:
    db_session.add(_user("0790000001"))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    db_session.add(models.User(phone_e164="+962790000002", password_hash=""))
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_user_can_have_memberships_in_multiple_stores(db_session: Session) -> None:
    user = _user()
    stores = [models.Store(name="Store A"), models.Store(name="Store B")]
    db_session.add_all([user, *stores])
    db_session.flush()
    roles = [
        models.StoreRole(store_id=store.id, key="owner", name="Owner")
        for store in stores
    ]
    db_session.add_all(roles)
    db_session.flush()
    db_session.add_all(
        [
            models.StoreMembership(
                store_id=store.id,
                user_id=user.id,
                store_role_id=role.id,
            )
            for store, role in zip(stores, roles, strict=True)
        ]
    )
    db_session.flush()
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(models.StoreMembership)
            .where(models.StoreMembership.user_id == user.id)
        )
        == 2
    )


def test_membership_role_must_belong_to_same_store(db_session: Session) -> None:
    user = _user()
    store_a, store_b = models.Store(name="Store A"), models.Store(name="Store B")
    db_session.add_all([user, store_a, store_b])
    db_session.flush()
    role_a = models.StoreRole(store_id=store_a.id, key="manager", name="Manager")
    db_session.add(role_a)
    db_session.flush()
    db_session.add(
        models.StoreMembership(
            store_id=store_b.id,
            user_id=user.id,
            store_role_id=role_a.id,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_store_role_and_permission_links_are_relational(db_session: Session) -> None:
    store = models.Store(name="Store")
    permission = db_session.scalar(
        select(models.Permission).where(models.Permission.key == "orders.read")
    )
    if permission is None:
        permission = models.Permission(key="orders.read")
    db_session.add_all([store, permission])
    db_session.flush()
    role = models.StoreRole(store_id=store.id, key="order_staff", name="Order Staff")
    db_session.add(role)
    db_session.flush()
    link = models.StoreRolePermission(
        store_role_id=role.id,
        permission_id=permission.id,
    )
    db_session.add(link)
    db_session.flush()
    assert link.store_role.store_id == store.id
    assert link.permission.key == "orders.read"


def test_otp_expiry_hmac_and_single_unconsumed_code_constraints(
    db_session: Session,
) -> None:
    now = datetime.now(timezone.utc)
    code = models.PhoneVerificationCode(
        phone_e164="+962790000003",
        purpose="registration",
        channel="whatsapp",
        code_hmac="a" * 64,
        created_at=now,
        expires_at=now + timedelta(minutes=3),
    )
    db_session.add(code)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()

    valid = models.PhoneVerificationCode(
        phone_e164="+962790000003",
        purpose="registration",
        channel="whatsapp",
        code_hmac="b" * 64,
        created_at=now,
        expires_at=now + timedelta(minutes=1),
    )
    db_session.add(valid)
    db_session.flush()
    duplicate = models.PhoneVerificationCode(
        phone_e164=valid.phone_e164,
        purpose=valid.purpose,
        channel="sms",
        code_hmac="c" * 64,
        created_at=now,
        expires_at=now + timedelta(minutes=1),
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_otp_rate_limit_record_rejects_more_than_three_sends(
    db_session: Session,
) -> None:
    db_session.add(
        models.PhoneVerificationLimit(
            phone_e164="+962790000004",
            purpose="registration",
            sends_in_window=4,
            failed_attempts=0,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_invitation_scope_expiry_and_terminal_state_constraints(
    db_session: Session,
) -> None:
    now = datetime.now(timezone.utc)
    admin_role = _role(db_session, "admin")
    admin = _user("+962790000005")
    store = models.Store(name="Invited Store")
    db_session.add_all([admin, store])
    db_session.flush()
    invite = models.AccountInvitation(
        phone_e164="+962790000006",
        token_hash="d" * 64,
        invited_by_user_id=admin.id,
        global_role_id=admin_role.id,
        created_at=now,
        expires_at=now + timedelta(hours=72),
    )
    db_session.add(invite)
    db_session.flush()

    invalid = models.AccountInvitation(
        phone_e164="+962790000007",
        token_hash="e" * 64,
        invited_by_user_id=admin.id,
        global_role_id=admin_role.id,
        created_at=now,
        expires_at=now + timedelta(hours=73),
    )
    db_session.add(invalid)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_refresh_history_rotation_chain_and_reuse_evidence(
    db_session: Session,
) -> None:
    user = _user()
    db_session.add(user)
    db_session.flush()
    session = models.RefreshSession(user_id=user.id)
    db_session.add(session)
    db_session.flush()
    now = datetime.now(timezone.utc)
    old = models.RefreshTokenHistory(
        refresh_session_id=session.id,
        token_hash="1" * 64,
        issued_at=now,
    )
    db_session.add(old)
    db_session.flush()
    new = models.RefreshTokenHistory(
        refresh_session_id=session.id,
        token_hash="2" * 64,
        issued_at=now + timedelta(seconds=1),
    )
    old.consumed_at = now + timedelta(seconds=1)
    old.replaced_by_token_hash = new.token_hash
    db_session.flush()
    db_session.add(new)
    db_session.flush()
    assert old.consumed_at is not None
    assert old.replaced_by_token_hash == new.token_hash


def test_only_one_active_session_per_user(db_session: Session) -> None:
    user = _user()
    db_session.add(user)
    db_session.flush()
    db_session.add_all(
        [models.RefreshSession(user_id=user.id), models.RefreshSession(user_id=user.id)]
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_only_one_current_refresh_token_per_session(db_session: Session) -> None:
    user = _user()
    db_session.add(user)
    db_session.flush()
    session = models.RefreshSession(user_id=user.id)
    db_session.add(session)
    db_session.flush()
    db_session.add_all(
        [
            models.RefreshTokenHistory(
                refresh_session_id=session.id, token_hash="3" * 64
            ),
            models.RefreshTokenHistory(
                refresh_session_id=session.id, token_hash="4" * 64
            ),
        ]
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_audit_log_retains_events_without_secret_fields(db_session: Session) -> None:
    user = _user()
    db_session.add(user)
    db_session.flush()
    log = models.AuthAuditLog(
        actor_user_id=user.id,
        subject_user_id=user.id,
        event_type="auth.login.success",
        details={"method": "password"},
    )
    db_session.add(log)
    db_session.flush()
    assert log.details == {"method": "password"}
    assert "password" not in log.details


def test_store_membership_composite_constraint_is_registered() -> None:
    constraints = [
        item
        for item in models.StoreMembership.__table__.constraints
        if isinstance(item, ForeignKeyConstraint)
    ]
    assert any(
        item.name == "fk_store_memberships_store_role_scope" for item in constraints
    )


def test_terminal_auth_records_are_immutable(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    code = models.PhoneVerificationCode(
        phone_e164="+962790000008",
        purpose="registration",
        channel="whatsapp",
        code_hmac="f" * 64,
        created_at=now,
        expires_at=now + timedelta(minutes=1),
    )
    db_session.add(code)
    db_session.flush()
    code.consumed_at = now + timedelta(seconds=1)
    db_session.flush()
    code.code_hmac = "0" * 64
    with pytest.raises(DBAPIError):
        db_session.flush()
    db_session.rollback()


def test_accepted_invitation_cannot_be_reopened(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    inviter = _user("+962790000009")
    role = _role(db_session, "courier")
    db_session.add(inviter)
    db_session.flush()
    invitation = models.AccountInvitation(
        phone_e164="+962790000010",
        token_hash="a" * 64,
        invited_by_user_id=inviter.id,
        global_role_id=role.id,
        created_at=now,
        expires_at=now + timedelta(hours=72),
    )
    db_session.add(invitation)
    db_session.flush()
    invitation.accepted_at = now + timedelta(minutes=1)
    db_session.flush()
    invitation.accepted_at = None
    with pytest.raises(DBAPIError):
        db_session.flush()
    db_session.rollback()


def test_consumed_refresh_token_history_cannot_be_rewritten(
    db_session: Session,
) -> None:
    user = _user("+962790000011")
    db_session.add(user)
    db_session.flush()
    session = models.RefreshSession(user_id=user.id)
    db_session.add(session)
    db_session.flush()
    now = datetime.now(timezone.utc)
    old = models.RefreshTokenHistory(
        refresh_session_id=session.id,
        token_hash="5" * 64,
        issued_at=now - timedelta(seconds=1),
    )
    db_session.add(old)
    db_session.flush()
    new = models.RefreshTokenHistory(
        refresh_session_id=session.id,
        token_hash="6" * 64,
        issued_at=now + timedelta(seconds=1),
    )
    old.consumed_at = now
    old.replaced_by_token_hash = new.token_hash
    db_session.flush()
    db_session.add(new)
    db_session.flush()
    old.token_hash = "7" * 64
    with pytest.raises(DBAPIError):
        db_session.flush()
    db_session.rollback()
