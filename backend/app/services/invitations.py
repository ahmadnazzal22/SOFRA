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
from app.models.stores import StoreMembership
from app.services.audit import record_event
from app.services.otp import issue_otp, verify_otp
from app.services.password import hash_password
from app.services.phone import normalize_phone


class InvitationRejected(ValueError):
    pass


def hash_invitation_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
        role_id = None
    instant = now or datetime.now(timezone.utc)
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
        details={"invitation_id": str(invitation.id)},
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
        if existing_user.role_id not in {None, invitation.global_role_id}:
            raise InvitationRejected("The account already has a different global role.")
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
