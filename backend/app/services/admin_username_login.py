from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import AdminMfaCredential
from app.models.identity import User
from app.services.audit import record_event
from app.services.auth import LoginResult, _dummy_password_hash
from app.services.login_rate_limit import (
    enforce_login_rate_limit,
    login_audit_details,
)
from app.services.mfa_auth import (
    MfaLoginChallenge,
    MfaLoginRateLimited,
    MfaLoginRejected,
    create_admin_login_challenge,
)
from app.services.password import (
    hash_password,
    password_needs_rehash,
    verify_password,
)


class AdminUsernameLoginRejected(ValueError):
    pass


@dataclass(frozen=True)
class AdminUsernameChallenge:
    """Returned when the admin has MFA enrolled. The BFF must complete MFA
    before the session becomes usable."""
    challenge: MfaLoginChallenge


def login_admin_by_username(
    session: Session,
    username: str,
    password: str,
    settings: AuthSettings,
    *,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> LoginResult:
    """SOFRA administrative username login.

    This is the supported administrative username path. It reuses the same
    password hashing, session, and token machinery as the rest of the platform.
    It does not weaken password security, does not disable MFA, and does not
    change the database schema. Administrative MFA remains required for the
    administrative phone login path.

    The admin MUST have MFA enrolled to use this path. If MFA is not enrolled,
    the login is rejected and the admin must enroll MFA first through the
    enrollment flow. This ensures no admin can bypass MFA by using the username
    login path.
    """
    name = (username or "").strip().lower()
    throttle_key = f"admin-username:{name}"
    enforce_login_rate_limit(
        session, phone_e164=throttle_key, settings=settings, client_ip=client_ip
    )
    audit_context = login_audit_details(
        throttle_key, settings, client_ip=client_ip, user_agent=user_agent
    )

    user = session.scalar(
        select(User).where(func.lower(User.username) == name).with_for_update()
    )
    if user is None:
        verify_password(_dummy_password_hash(), password)
        record_event(
            session,
            "auth.admin_username_login.failed",
            details={"reason": "invalid_credentials", **audit_context},
        )
        session.commit()
        raise AdminUsernameLoginRejected("Invalid username or password.")

    if user.global_role is None or user.global_role.key != "admin":
        record_event(
            session,
            "auth.admin_username_login.failed",
            subject_user_id=user.id,
            details={"reason": "not_an_admin", **audit_context},
        )
        session.commit()
        raise AdminUsernameLoginRejected("Invalid username or password.")

    if not user.status == "active":
        record_event(
            session,
            "auth.admin_username_login.failed",
            subject_user_id=user.id,
            details={"reason": "account_not_active", **audit_context},
        )
        session.commit()
        raise AdminUsernameLoginRejected("Invalid username or password.")

    valid = verify_password(user.password_hash, password)
    if not valid or user.phone_verified_at is None:
        record_event(
            session,
            "auth.admin_username_login.failed",
            subject_user_id=user.id,
            details={"reason": "invalid_credentials", **audit_context},
        )
        session.commit()
        raise AdminUsernameLoginRejected("Invalid username or password.")

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    # Check if MFA is enrolled for this admin
    mfa_credential = session.scalar(
        select(AdminMfaCredential).where(
            AdminMfaCredential.user_id == user.id
        )
    )

    if mfa_credential is None:
        # MFA is not enrolled: reject and require enrollment
        record_event(
            session,
            "auth.admin_username_login.mfa_not_enrolled",
            subject_user_id=user.id,
            details={"reason": "mfa_not_enrolled", **audit_context},
        )
        session.commit()
        raise AdminUsernameLoginRejected(
            "Administrative MFA is not enrolled. Please enroll MFA first."
        )

    # MFA is enrolled: return a challenge that must be verified
    try:
        challenge = create_admin_login_challenge(session, user.id)
    except MfaLoginRateLimited:
        raise
    except MfaLoginRejected:
        record_event(
            session,
            "auth.admin_username_login.mfa_unavailable",
            subject_user_id=user.id,
            details={"reason": "mfa_challenge_unavailable", **audit_context},
        )
        session.commit()
        raise AdminUsernameLoginRejected(
            "Administrative MFA is temporarily unavailable."
        )

    record_event(
        session,
        "auth.admin_username_login.challenge_issued",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"session_id": None, **audit_context},
    )
    session.flush()
    return LoginResult(
        challenge=challenge,
        requires_password_change=user.password_change_required,
    )
