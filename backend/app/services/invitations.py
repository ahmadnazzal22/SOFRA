from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import AccountInvitation, PhoneVerificationCode
from app.models.identity import Role, User
from app.models.stores import Store, StoreMembership, StoreRole
from app.services.audit import record_event
from app.services.otp import issue_otp, verify_otp
from app.services.password import hash_password
from app.services.phone import normalize_phone


class InvitationRejected(ValueError):
    pass


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _available_store_role(
    session: Session, store_id: uuid.UUID, store_role_id: uuid.UUID
) -> uuid.UUID | None:
    """Return the role id only when role and store are both active.

    M11-7: a membership must never be granted through a deactivated store
    role (or into a deactivated store), so both invitation issuance and
    acceptance re-check the role's ``is_active`` state instead of trusting the
    value read when the invitation was created.
    """
    return session.scalar(
        select(StoreRole.id)
        .join(Store, Store.id == StoreRole.store_id)
        .where(
            StoreRole.id == store_role_id,
            StoreRole.store_id == store_id,
            StoreRole.is_active.is_(True),
            Store.is_active.is_(True),
        )
    )


def request_invitation_otp(
    session: Session,
    *,
    token: str,
    phone: str,
    settings: AuthSettings,
    now: datetime | None = None,
) -> tuple[PhoneVerificationCode, str]:
    instant = now or datetime.now(timezone.utc)
    phone_e164 = normalize_phone(phone)
    invitation = session.scalar(
        select(AccountInvitation)
        .where(AccountInvitation.token_hash == hash_invitation_token(token))
        .with_for_update()
    )
    if (
        invitation is None
        or invitation.phone_e164 != phone_e164
        or invitation.expires_at <= instant
        or invitation.accepted_at is not None
        or invitation.cancelled_at is not None
    ):
        raise InvitationRejected("Invitation is invalid or unavailable.")

    user = session.scalar(
        select(User).where(User.phone_e164 == phone_e164).with_for_update()
    )
    if invitation.store_id is not None and (
        _available_store_role(session, invitation.store_id, invitation.store_role_id)
        is None
    ):
        raise InvitationRejected("The store role for this invitation is unavailable.")
    if user is not None and user.status not in {"active", "pending"}:
        raise InvitationRejected("Account is unavailable.")
    if user is not None and user.status == "active" and user.phone_verified_at is None:
        raise InvitationRejected("Account is unavailable.")
    purpose = (
        "invitation_acceptance"
        if user is not None and user.status == "active"
        else "registration"
    )
    record, code = issue_otp(
        session,
        phone_e164,
        purpose,
        settings,
        user_id=user.id if user is not None else None,
        now=instant,
    )
    record_event(
        session,
        "auth.invitation.otp_requested",
        subject_user_id=user.id if user is not None else None,
        details={"invitation_id": str(invitation.id)},
    )
    return record, code


def create_invitation(
    session: Session,
    *,
    inviter_id: uuid.UUID,
    phone: str,
    global_role_key: str | None = None,
    store_id: uuid.UUID | None = None,
    store_role_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> tuple[AccountInvitation, str]:
    phone_e164 = normalize_phone(phone)
    if store_id is None:
        if store_role_id is not None or global_role_key not in {"courier", "admin"}:
            raise ValueError(
                "An invitation must target an allowed global or store role."
            )
        role = session.scalar(select(Role).where(Role.key == global_role_key))
        if role is None:
            raise ValueError("Invitation role is not configured.")
        role_id = role.id
    else:
        if store_role_id is None or global_role_key is not None:
            raise ValueError("Store invitations require a store role only.")
        if _available_store_role(session, store_id, store_role_id) is None:
            raise ValueError("Store role is unavailable.")
        existing_user_id = session.scalar(
            select(User.id).where(User.phone_e164 == phone_e164)
        )
        if (
            existing_user_id is not None
            and session.scalar(
                select(StoreMembership.id).where(
                    StoreMembership.store_id == store_id,
                    StoreMembership.user_id == existing_user_id,
                )
            )
            is not None
        ):
            # M11-3: inviting an existing member would violate the
            # (store_id, user_id) uniqueness rule at acceptance time (HTTP
            # 500). Reject it up front with a client error instead.
            raise ValueError("The phone number already has this store membership.")
        role_id = None
    instant = now or datetime.now(timezone.utc)
    # M11-1: one active invitation per phone number. Any earlier pending
    # invitation is cancelled (not deleted) so the audit trail and the
    # terminal-state trigger semantics are preserved.
    superseded = session.scalars(
        select(AccountInvitation)
        .where(
            AccountInvitation.phone_e164 == phone_e164,
            AccountInvitation.accepted_at.is_(None),
            AccountInvitation.cancelled_at.is_(None),
        )
        .with_for_update()
    )
    superseded_count = 0
    for previous in superseded:
        previous.cancelled_at = instant
        superseded_count += 1
    raw_token = secrets.token_urlsafe(32)
    invitation = AccountInvitation(
        phone_e164=phone_e164,
        token_hash=hash_invitation_token(raw_token),
        invited_by_user_id=inviter_id,
        global_role_id=role_id,
        store_id=store_id,
        store_role_id=store_role_id,
        created_at=instant,
        expires_at=instant + timedelta(hours=72),
    )
    session.add(invitation)
    session.flush()
    record_event(
        session,
        "auth.invitation.created",
        actor_user_id=inviter_id,
        details={
            "invitation_id": str(invitation.id),
            "superseded_invitations": superseded_count,
        },
    )
    return invitation, raw_token


def accept_invitation(
    session: Session,
    *,
    token: str,
    phone: str,
    otp: str,
    password: str | None,
    settings: AuthSettings,
    now: datetime | None = None,
) -> User:
    instant = now or datetime.now(timezone.utc)
    phone_e164 = normalize_phone(phone)
    invitation = session.scalar(
        select(AccountInvitation)
        .where(AccountInvitation.token_hash == hash_invitation_token(token))
        .with_for_update()
    )
    if (
        invitation is None
        or invitation.phone_e164 != phone_e164
        or invitation.expires_at <= instant
        or invitation.accepted_at is not None
        or invitation.cancelled_at is not None
    ):
        raise InvitationRejected("Invitation is invalid or unavailable.")

    if invitation.store_id is not None and (
        _available_store_role(session, invitation.store_id, invitation.store_role_id)
        is None
    ):
        raise InvitationRejected("Invitation target is no longer available.")

    existing_user = session.scalar(
        select(User).where(User.phone_e164 == phone_e164).with_for_update()
    )
    if invitation.store_id is not None and existing_user is not None:
        existing_membership = session.scalar(
            select(StoreMembership.id).where(
                StoreMembership.store_id == invitation.store_id,
                StoreMembership.user_id == existing_user.id,
            )
        )
        if existing_membership is not None:
            raise InvitationRejected("A membership already exists for this invitation.")

    if existing_user is not None and existing_user.status not in {"active", "pending"}:
        raise InvitationRejected("Account is unavailable.")
    if (
        existing_user is not None
        and existing_user.status == "active"
        and existing_user.phone_verified_at is None
    ):
        raise InvitationRejected("Account is unavailable.")
    if existing_user is None and not password:
        raise InvitationRejected("A password is required for a new account.")
    # Validated before the OTP is consumed: a conflicting global role would
    # otherwise burn the code and force the user to request a new one.
    if (
        invitation.global_role_id is not None
        and existing_user is not None
        and existing_user.status == "active"
        and existing_user.role_id not in {None, invitation.global_role_id}
    ):
        raise InvitationRejected("The account already has a different global role.")

    otp_purpose = (
        "invitation_acceptance"
        if existing_user is not None and existing_user.status == "active"
        else "registration"
    )
    verify_otp(
        session,
        phone_e164,
        otp_purpose,
        otp,
        settings,
        user_id=existing_user.id if existing_user else None,
        now=instant,
    )
    if existing_user is None:
        role = (
            session.get(Role, invitation.global_role_id)
            if invitation.global_role_id is not None
            else None
        )
        existing_user = User(
            phone_e164=phone_e164,
            password_hash=hash_password(password),
            role_id=role.id if role else None,
            status="active",
            phone_verified_at=instant,
        )
        session.add(existing_user)
        session.flush()
    elif existing_user.status == "pending":
        existing_user.status = "active"
        existing_user.phone_verified_at = instant
        if invitation.global_role_id is not None:
            existing_user.role_id = invitation.global_role_id
    elif invitation.global_role_id is not None:
        # A conflicting global role was rejected before OTP verification.
        existing_user.role_id = invitation.global_role_id

    if invitation.store_id is not None:
        session.add(
            StoreMembership(
                store_id=invitation.store_id,
                user_id=existing_user.id,
                store_role_id=invitation.store_role_id,
                status="active",
            )
        )
    invitation.accepted_at = instant
    invitation.accepted_by_user_id = existing_user.id
    record_event(
        session,
        "auth.invitation.accepted",
        actor_user_id=existing_user.id,
        subject_user_id=existing_user.id,
        details={"invitation_id": str(invitation.id)},
    )
    session.flush()
    return existing_user


def cancel_invitation(
    session: Session, invitation_id: uuid.UUID, actor_id: uuid.UUID
) -> bool:
    invitation = session.scalar(
        select(AccountInvitation)
        .where(AccountInvitation.id == invitation_id)
        .with_for_update()
    )
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.cancelled_at is not None
        or invitation.expires_at <= datetime.now(timezone.utc)
    ):
        return False
    invitation.cancelled_at = datetime.now(timezone.utc)
    record_event(
        session,
        "auth.invitation.cancelled",
        actor_user_id=actor_id,
        details={"invitation_id": str(invitation.id)},
    )
    return True
