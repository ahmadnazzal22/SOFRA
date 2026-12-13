"""Create one synthetic, phone-verified customer for HTTP login checks.

Registration over HTTP needs a phone-verification provider (WhatsApp or SMS).
When neither is configured, a developer still needs a working account to
exercise ``POST /auth/login`` end to end. This command provisions exactly one
such account, directly in the database, with the same end state as a completed
registration:

* ``status = 'active'`` and ``phone_verified_at`` set;
* the ``customer`` global role;
* an Argon2 password hash produced by the application's own hasher.

Guards (all must hold):

* ``SOFRA_TEST_ACCOUNT_CONFIRM`` repeats the target database name;
* ``sofra_test`` is refused outright;
* ``SOFRA_TESTING=1`` disables the command;
* the phone number must not already exist — the command never overwrites a user,
  except for its *own* synthetic account when ``SOFRA_TEST_ACCOUNT_ROTATE=1``
  asks for a fresh password (that path is refused unless the account carries the
  audit marker this command writes);
* the password is read from ``SOFRA_TEST_ACCOUNT_PASSWORD`` and is **never**
  printed, logged, or written to disk by this command.

Usage inside the backend container::

    SOFRA_TEST_ACCOUNT_CONFIRM=sofra_dev \
    SOFRA_TEST_ACCOUNT_PHONE=+962790000004 \
    SOFRA_TEST_ACCOUNT_PASSWORD=... \
    python -m app.scripts.create_test_customer
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.session import create_database_engine
from app.models.authentication import AuthAuditLog
from app.models.identity import Role, User
from app.services.audit import record_event
from app.services.password import hash_password
from app.services.phone import normalize_phone

CONFIRM_ENVIRONMENT_VARIABLE = "SOFRA_TEST_ACCOUNT_CONFIRM"
PHONE_ENVIRONMENT_VARIABLE = "SOFRA_TEST_ACCOUNT_PHONE"
PASSWORD_ENVIRONMENT_VARIABLE = "SOFRA_TEST_ACCOUNT_PASSWORD"
ROTATE_ENVIRONMENT_VARIABLE = "SOFRA_TEST_ACCOUNT_ROTATE"
MINIMUM_PASSWORD_LENGTH = 12

# Audit marker proving an account was created by this command. Rotation is
# limited to accounts that carry it, so a real user can never be touched.
SYNTHETIC_METHOD = "synthetic_test_account"


class SyntheticAccountError(RuntimeError):
    """Raised when the test account cannot or must not be created."""


def mask_phone(phone: str) -> str:
    """Return a log-safe rendering of a phone number."""

    visible = phone[-2:]
    return "*" * max(0, len(phone) - len(visible)) + visible


def validate_account_target(database_name: str, confirmation: str | None) -> None:
    """Refuse anything but an explicitly confirmed, non-test database."""

    if database_name == "sofra_test":
        raise SyntheticAccountError(
            "Synthetic accounts are not allowed on 'sofra_test'; use the test "
            "fixtures instead."
        )
    if not confirmation:
        raise SyntheticAccountError(
            f"{CONFIRM_ENVIRONMENT_VARIABLE} must be set to the target database name."
        )
    if confirmation != database_name:
        raise SyntheticAccountError(
            f"{CONFIRM_ENVIRONMENT_VARIABLE}={confirmation!r} does not match the "
            f"connected database {database_name!r}."
        )


def create_verified_customer(session: Session, phone: str, password: str) -> User:
    """Insert one active, phone-verified customer; never overwrite an existing one."""

    _validate_password(password)
    phone_e164 = normalize_phone(phone)
    existing = session.scalar(select(User.id).where(User.phone_e164 == phone_e164))
    if existing is not None:
        raise SyntheticAccountError("An account with this phone number already exists.")

    customer_role = session.scalar(select(Role).where(Role.key == "customer"))
    if customer_role is None:
        raise SyntheticAccountError(
            "The customer role is missing; run app.scripts.seed_global_roles first."
        )

    user = User(
        phone_e164=phone_e164,
        password_hash=hash_password(password),
        role_id=customer_role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    record_event(
        session,
        "auth.phone.verified",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"method": SYNTHETIC_METHOD},
    )
    return user


def is_synthetic_account(session: Session, user_id: uuid.UUID) -> bool:
    """True only when this command previously created the account."""

    events = session.scalars(
        select(AuthAuditLog).where(
            AuthAuditLog.subject_user_id == user_id,
            AuthAuditLog.event_type == "auth.phone.verified",
        )
    )
    return any(event.details.get("method") == SYNTHETIC_METHOD for event in events)


def rotate_synthetic_password(session: Session, user: User, password: str) -> None:
    """Give the synthetic account a fresh password; refuse any other account."""

    _validate_password(password)
    if not is_synthetic_account(session, user.id):
        raise SyntheticAccountError(
            "Refusing to rotate the password of an account this command did not create."
        )
    user.password_hash = hash_password(password)
    user.status = "active"
    if user.phone_verified_at is None:
        user.phone_verified_at = datetime.now(timezone.utc)
    session.flush()
    record_event(
        session,
        "auth.test_account.password_rotated",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"method": SYNTHETIC_METHOD},
    )


def _validate_password(password: str) -> None:
    if len(password) < MINIMUM_PASSWORD_LENGTH:
        raise SyntheticAccountError(
            f"The password must be at least {MINIMUM_PASSWORD_LENGTH} characters."
        )


def main() -> None:
    if os.getenv("SOFRA_TESTING") == "1":
        raise SystemExit(
            "Synthetic account creation is disabled while SOFRA_TESTING=1."
        )

    phone = os.getenv(PHONE_ENVIRONMENT_VARIABLE, "")
    password = os.getenv(PASSWORD_ENVIRONMENT_VARIABLE, "")
    if not phone or not password:
        raise SystemExit(
            f"{PHONE_ENVIRONMENT_VARIABLE} and {PASSWORD_ENVIRONMENT_VARIABLE} "
            "must both be set."
        )

    engine = create_database_engine()
    try:
        with engine.connect() as connection:
            database_name = connection.scalar(text("SELECT current_database()"))
        validate_account_target(database_name, os.getenv(CONFIRM_ENVIRONMENT_VARIABLE))

        rotate = os.getenv(ROTATE_ENVIRONMENT_VARIABLE) == "1"
        with Session(engine) as session, session.begin():
            phone_e164 = normalize_phone(phone)
            user = session.scalar(select(User).where(User.phone_e164 == phone_e164))
            if user is None:
                action = "created"
                user = create_verified_customer(session, phone, password)
            elif rotate:
                action = "password rotated"
                rotate_synthetic_password(session, user, password)
            else:
                raise SyntheticAccountError(
                    "An account with this phone number already exists; set "
                    f"{ROTATE_ENVIRONMENT_VARIABLE}=1 to rotate the password of "
                    "the synthetic account this command created."
                )
            masked = mask_phone(user.phone_e164)
            user_id = user.id
    finally:
        engine.dispose()

    # Only non-sensitive facts are reported: no password, hash, or full phone.
    print(f"Database: {database_name}")
    print(f"Account {action}: {masked}")
    print(f"User id: {user_id}")
    print("Status: active (phone verified)")


if __name__ == "__main__":
    main()
