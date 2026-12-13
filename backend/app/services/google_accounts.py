"""Link verified Google identities to existing or new SOFRA customers."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.identity import GoogleIdentity, Role, User
from app.services.audit import record_event
from app.services.auth import TokenPair
from app.services.google_auth import GoogleIdentityClaims
from app.services.password import hash_password
from app.services.sessions import create_session_and_refresh
from app.services.tokens import create_access_token


class GoogleLinkRejected(ValueError):
    pass


# Kept for API compatibility with older callers. Verified Google emails that do
# not exist yet are now registered as customers instead of being rejected.
class GoogleEmailNotLinked(GoogleLinkRejected):
    pass


class GoogleIdentityConflict(GoogleLinkRejected):
    pass


class GoogleAccountUnavailable(GoogleLinkRejected):
    pass


def _require_customer(user: User | None) -> None:
    if (
        user is None
        or user.status != "active"
        or user.global_role is None
        or user.global_role.key != "customer"
    ):
        # Google sign-in never bypasses the customer-only policy or admin MFA.
        # Phone verification is not required here: Google's verified email is
        # the proof of control for this independent authentication channel.
        raise GoogleAccountUnavailable("Account is unavailable.")


def _issue_tokens(
    session: Session, user: User, settings: AuthSettings
) -> TokenPair:
    refresh_session, refresh_token = create_session_and_refresh(
        session, user, reason="google_login"
    )
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    return TokenPair(access_token, refresh_token, expires_at, refresh_session.id)


def _find_or_register_customer(
    session: Session, claims: GoogleIdentityClaims, now: datetime
) -> tuple[User, bool]:
    """Return the customer for a verified email, creating it when absent.

    ``ON CONFLICT DO NOTHING`` plus a locked re-select makes concurrent
    first-time logins converge on one user. The generated password is random
    and is never exposed, so the account can only be entered through a Google
    identity until the customer chooses to add a phone credential.
    """
    role_id = session.scalar(select(Role.id).where(Role.key == "customer"))
    if role_id is None:
        raise GoogleAccountUnavailable("Customer accounts are unavailable.")

    try:
        result = session.execute(
            pg_insert(User)
            .values(
                phone_e164=None,
                password_hash=hash_password(secrets.token_urlsafe(32)),
                role_id=role_id,
                status="active",
                email=claims.email,
                email_verified_at=now,
            )
            .on_conflict_do_nothing(index_elements=["email"])
        )
        session.flush()
    except IntegrityError as exc:
        raise GoogleAccountUnavailable("Account could not be created.") from exc

    user = session.scalar(
        select(User)
        .where(func.lower(User.email) == claims.email)
        .options(selectinload(User.global_role))
        .with_for_update()
    )
    if user is None:
        raise GoogleAccountUnavailable("Account is unavailable.")
    return user, (result.rowcount == 1)


def authenticate_google_identity(
    session: Session, claims: GoogleIdentityClaims, settings: AuthSettings
) -> TokenPair:
    """Return SOFRA tokens for a verified Google subject.

    A verified subject is linked to an existing customer by email, or registers
    a new customer when the email is unknown. Re-linking is idempotent for the
    same subject; conflicting subjects, emails, or privileged accounts are
    rejected instead of creating a second account or escalating privileges.
    """
    now = datetime.now(timezone.utc)
    identity = session.scalar(
        select(GoogleIdentity)
        .where(GoogleIdentity.subject == claims.subject)
        .with_for_update()
    )
    registered = False
    linked = False

    if identity is not None:
        user = session.scalar(
            select(User)
            .where(User.id == identity.user_id)
            .options(selectinload(User.global_role))
            .with_for_update()
        )
        _require_customer(user)
        assert user is not None
        if user.email != claims.email:
            taken = session.scalar(
                select(User.id).where(
                    func.lower(User.email) == claims.email, User.id != user.id
                )
            )
            if taken is not None:
                raise GoogleIdentityConflict("Google identity is already linked.")
            user.email = claims.email
        identity.email = claims.email
        identity.last_authenticated_at = now
        user.email_verified_at = now
    else:
        user, registered = _find_or_register_customer(session, claims, now)
        _require_customer(user)
        existing = session.scalar(
            select(GoogleIdentity)
            .where(GoogleIdentity.user_id == user.id)
            .with_for_update()
        )
        if existing is not None and existing.subject == claims.subject:
            # A concurrent request for the same subject won the insert race.
            # Treat it as the same identity instead of creating a duplicate.
            identity = existing
            identity.email = claims.email
            identity.last_authenticated_at = now
            user.email_verified_at = now
        else:
            if existing is not None:
                # One user may own only one Google identity. A different
                # subject claiming the same email must not create a second.
                raise GoogleIdentityConflict("Google identity is already linked.")
            try:
                session.execute(
                    pg_insert(GoogleIdentity)
                    .values(
                        user_id=user.id,
                        subject=claims.subject,
                        email=claims.email,
                        linked_at=now,
                        last_authenticated_at=now,
                    )
                    .on_conflict_do_nothing(index_elements=["subject"])
                )
                session.flush()
            except IntegrityError as exc:
                raise GoogleIdentityConflict(
                    "Google identity is already linked."
                ) from exc
            identity = session.scalar(
                select(GoogleIdentity)
                .where(GoogleIdentity.subject == claims.subject)
                .with_for_update()
            )
            if identity is None or identity.user_id != user.id:
                raise GoogleIdentityConflict("Google identity is already linked.")
            user.email_verified_at = now
            linked = True

    try:
        session.flush()
    except IntegrityError as exc:
        raise GoogleIdentityConflict("Google identity is already linked.") from exc

    if registered:
        record_event(
            session,
            "auth.google.customer.registered",
            actor_user_id=user.id,
            subject_user_id=user.id,
            details={"provider": "google", "method": "verified_email"},
        )
    if linked:
        record_event(
            session,
            "auth.google.identity.linked",
            actor_user_id=user.id,
            subject_user_id=user.id,
            details={"provider": "google", "method": "verified_email"},
        )
    record_event(
        session,
        "auth.google.login.succeeded",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"provider": "google", "method": "id_token"},
    )
    return _issue_tokens(session, user, settings)
