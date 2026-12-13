"""M11 authentication edge-case regressions (PostgreSQL, sofra_test only).

Each test uses the rolled-back ``db_session`` fixture (a savepoint inside an
outer transaction), so nothing it writes survives the test and no shared data
is deleted.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.admin import change_user_status, create_membership
from app.core.auth_settings import AuthSettings
from app.models.authentication import PhoneVerificationCode
from app.models.identity import Role, User
from app.models.stores import Store, StoreMembership, StoreRole
from app.schemas.auth import MembershipCreateRequest, UserStatusRequest
from app.services.auth import request_otp
from app.services.invitations import (
    InvitationRejected,
    accept_invitation,
    cancel_invitation,
    create_invitation,
    request_invitation_otp,
)
from app.services.otp import verify_otp
from app.services.password import hash_password


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
    )


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def roles(db_session: Session) -> dict[str, Role]:
    result: dict[str, Role] = {}
    for key in ("customer", "courier", "admin"):
        role = db_session.scalar(select(Role).where(Role.key == key))
        if role is None:
            role = Role(key=key, name=key.title())
            db_session.add(role)
            db_session.flush()
        result[key] = role
    return result


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _user(
    session: Session,
    phone: str,
    role_id: uuid.UUID | None = None,
    status: str = "active",
    verified: bool = True,
) -> User:
    user = User(
        phone_e164=phone,
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role_id,
        status=status,
        phone_verified_at=datetime.now(timezone.utc) if verified else None,
    )
    session.add(user)
    session.flush()
    return user


def _store_with_role(session: Session, key: str = "owner") -> tuple[Store, StoreRole]:
    store = Store(name=f"Store {uuid.uuid4().hex[:8]}")
    session.add(store)
    session.flush()
    role = StoreRole(store_id=store.id, key=key, name=key.title())
    session.add(role)
    session.flush()
    return store, role


# ---------------------------------------------------------------------------
# M11-1  multiple active invitations for the same phone
# ---------------------------------------------------------------------------


def test_new_invitation_supersedes_pending_invitations_for_the_phone(
    db_session: Session, auth_settings: AuthSettings, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)
    phone = _unique_phone()

    first, first_token = create_invitation(
        db_session, inviter_id=admin.id, phone=phone, global_role_key="courier"
    )
    second, second_token = create_invitation(
        db_session, inviter_id=admin.id, phone=phone, global_role_key="courier"
    )

    db_session.refresh(first)
    assert first.cancelled_at is not None
    assert second.cancelled_at is None
    assert first_token != second_token
    # Only the newest invitation can be used, so an older link cannot be
    # redeemed after re-inviting the same person.
    with pytest.raises(InvitationRejected):
        request_invitation_otp(
            db_session, token=first_token, phone=phone, settings=auth_settings
        )
    assert cancel_invitation(db_session, first.id, admin.id) is False


def test_duplicate_store_invitation_for_existing_member_is_rejected(
    db_session: Session, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)
    phone = _unique_phone()
    user = _user(db_session, phone, roles["customer"].id)
    store, role = _store_with_role(db_session)
    db_session.add(
        StoreMembership(store_id=store.id, user_id=user.id, store_role_id=role.id)
    )
    db_session.flush()

    with pytest.raises(ValueError, match="already has this store membership"):
        create_invitation(
            db_session,
            inviter_id=admin.id,
            phone=phone,
            store_id=store.id,
            store_role_id=role.id,
        )


# ---------------------------------------------------------------------------
# M11-7  StoreRole.is_active checked when accepting an invitation
# ---------------------------------------------------------------------------


def test_deactivated_store_role_blocks_invitation_otp_and_acceptance(
    db_session: Session, auth_settings: AuthSettings, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)
    phone = _unique_phone()
    store, role = _store_with_role(db_session, key="manager")
    _, token = create_invitation(
        db_session,
        inviter_id=admin.id,
        phone=phone,
        store_id=store.id,
        store_role_id=role.id,
    )

    role.is_active = False
    db_session.flush()

    with pytest.raises(InvitationRejected):
        request_invitation_otp(
            db_session, token=token, phone=phone, settings=auth_settings
        )
    with pytest.raises(InvitationRejected):
        accept_invitation(
            db_session,
            token=token,
            phone=phone,
            otp="123456",
            password="correct-horse-battery-staple",
            settings=auth_settings,
        )
    # No account was created for the rejected invitation.
    assert db_session.scalar(select(User.id).where(User.phone_e164 == phone)) is None


def test_deactivated_store_blocks_invitation_acceptance(
    db_session: Session, auth_settings: AuthSettings, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)
    phone = _unique_phone()
    store, role = _store_with_role(db_session)
    _, token = create_invitation(
        db_session,
        inviter_id=admin.id,
        phone=phone,
        store_id=store.id,
        store_role_id=role.id,
    )

    store.is_active = False
    db_session.flush()

    with pytest.raises(InvitationRejected):
        accept_invitation(
            db_session,
            token=token,
            phone=phone,
            otp="123456",
            password="correct-horse-battery-staple",
            settings=auth_settings,
        )


# ---------------------------------------------------------------------------
# M11-2  the phone_change purpose has no public flow yet
# ---------------------------------------------------------------------------


def test_phone_change_purpose_cannot_be_requested_publicly(
    db_session: Session, auth_settings: AuthSettings, roles: dict[str, Role]
) -> None:
    """The schema accepts the purpose but no endpoint may issue codes for it.

    A half-open ``phone_change`` flow would let a caller request a code for a
    number they do not control; until the flow is designed (authenticated user
    + old and new phone verification) the service must refuse it.
    """
    user = _user(db_session, _unique_phone(), roles["customer"].id)

    with pytest.raises(ValueError, match="Unsupported OTP purpose"):
        request_otp(db_session, user.phone_e164, "phone_change", auth_settings)
    assert (
        db_session.scalar(
            select(PhoneVerificationCode.id).where(
                PhoneVerificationCode.phone_e164 == user.phone_e164,
                PhoneVerificationCode.purpose == "phone_change",
            )
        )
        is None
    )


# ---------------------------------------------------------------------------
# M11-3  duplicate membership must not become HTTP 500
# ---------------------------------------------------------------------------


def test_duplicate_membership_returns_409_instead_of_500(
    db_session: Session, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)
    user = _user(db_session, _unique_phone(), roles["customer"].id)
    store, role = _store_with_role(db_session)
    body = MembershipCreateRequest(user_id=user.id, store_role_id=role.id)

    first = create_membership(store.id, body, admin, db_session)
    assert first.status == "active"

    with pytest.raises(HTTPException) as error:
        create_membership(store.id, body, admin, db_session)
    assert error.value.status_code == 409
    assert db_session.scalars(
        select(StoreMembership.id).where(
            StoreMembership.store_id == store.id,
            StoreMembership.user_id == user.id,
        )
    ).all() == [first.id]


# ---------------------------------------------------------------------------
# M11-6  the last active administrator is protected
# ---------------------------------------------------------------------------


def test_last_active_admin_cannot_be_deactivated(
    db_session: Session, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)

    with pytest.raises(HTTPException) as error:
        change_user_status(
            admin.id, UserStatusRequest(status="disabled"), admin, db_session
        )
    assert error.value.status_code == 409
    db_session.refresh(admin)
    assert admin.status == "active"


def test_admin_can_be_deactivated_when_another_admin_remains(
    db_session: Session, roles: dict[str, Role]
) -> None:
    first = _user(db_session, _unique_phone(), roles["admin"].id)
    _user(db_session, _unique_phone(), roles["admin"].id)

    response = change_user_status(
        first.id, UserStatusRequest(status="suspended"), first, db_session
    )
    assert response["status"] == "suspended"


def test_last_admin_can_still_be_reactivated(
    db_session: Session, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)

    response = change_user_status(
        admin.id, UserStatusRequest(status="active"), admin, db_session
    )
    assert response["status"] == "active"


# ---------------------------------------------------------------------------
# M11-10  existing users accepting invitations
# ---------------------------------------------------------------------------


def test_role_conflict_is_rejected_before_the_otp_is_consumed(
    db_session: Session, auth_settings: AuthSettings, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)
    user = _user(db_session, _unique_phone(), roles["customer"].id)
    _, token = create_invitation(
        db_session,
        inviter_id=admin.id,
        phone=user.phone_e164,
        global_role_key="courier",
    )
    _, code = request_invitation_otp(
        db_session, token=token, phone=user.phone_e164, settings=auth_settings
    )

    with pytest.raises(InvitationRejected, match="different global role"):
        accept_invitation(
            db_session,
            token=token,
            phone=user.phone_e164,
            otp=code,
            password=None,
            settings=auth_settings,
        )

    # The code was not burned: the user can still verify it (and a re-invite
    # for the correct role would then succeed).
    pending = db_session.scalar(
        select(PhoneVerificationCode).where(
            PhoneVerificationCode.phone_e164 == user.phone_e164,
            PhoneVerificationCode.purpose == "invitation_acceptance",
            PhoneVerificationCode.consumed_at.is_(None),
        )
    )
    assert pending is not None
    assert (
        verify_otp(
            db_session,
            user.phone_e164,
            "invitation_acceptance",
            code,
            auth_settings,
        ).consumed_at
        is not None
    )


def test_existing_member_cannot_accept_a_second_membership(
    db_session: Session, auth_settings: AuthSettings, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, _unique_phone(), roles["admin"].id)
    user = _user(db_session, _unique_phone(), roles["customer"].id)
    store, role = _store_with_role(db_session)
    # Invitation issued first, membership granted afterwards (e.g. by an
    # administrator): acceptance must fail cleanly instead of violating
    # uq_store_memberships_store_user.
    _, token = create_invitation(
        db_session,
        inviter_id=admin.id,
        phone=user.phone_e164,
        store_id=store.id,
        store_role_id=role.id,
    )
    db_session.add(
        StoreMembership(store_id=store.id, user_id=user.id, store_role_id=role.id)
    )
    db_session.flush()
    _, code = request_invitation_otp(
        db_session, token=token, phone=user.phone_e164, settings=auth_settings
    )

    with pytest.raises(InvitationRejected, match="membership already exists"):
        accept_invitation(
            db_session,
            token=token,
            phone=user.phone_e164,
            otp=code,
            password=None,
            settings=auth_settings,
        )
