"""Secure first-admin bootstrap for the Neon test database (sofra_test).

This script provisions the very first administrative user using the project's
own password hashing and authentication mechanisms. It never invents a password:
the administrator runs the script and supplies the password through the
``ADMIN_BOOTSTRAP_PASSWORD`` environment variable.

Usage (from backend/):

    SOFRA_ADMIN_BOOTSTRAP=1 \
    TEST_DATABASE_URL=postgresql+psycopg://sofra@localhost:PORT/sofra_test \
    ADMIN_BOOTSTRAP_USERNAME=sofra.admin \
    ADMIN_BOOTSTRAP_PHONE=+962790000000 \
    ADMIN_BOOTSTRAP_PASSWORD="<supplied-by-operator>" \
    python bootstrap_admin.py

Requirements:
- SOFRA_ADMIN_BOOTSTRAP=1 (opt-in guard against accidental runs)
- TEST_DATABASE_URL targeting the sofra_test database
- AUTH_MFA_ENCRYPTION_KEY configured (32-byte url-safe base64)
- AUTH_JWT_SIGNING_SECRET, AUTH_OTP_HMAC_SECRET configured
- The admin role must already be seeded (migration f03866d88101)

The created admin account:
- Has global_role = admin
- Has status = active and phone_verified_at set
- Has MFA enrolled (AdminMfaCredential with encrypted TOTP secret)
- Must complete MFA verification before any session is usable
- Cannot log in without MFA; MFA is mandatory and cannot be bypassed
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.db.base import Base
from app.models.authentication import AdminMfaCredential
from app.models.identity import Role, User
from app.services.mfa import generate_totp_secret, encrypt_totp_secret
from app.services.password import hash_password


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"ERROR: {name} must be set.", file=sys.stderr)
        sys.exit(1)
    return value


def main() -> None:
    if os.getenv("SOFRA_ADMIN_BOOTSTRAP") != "1":
        print(
            "Refusing to run: set SOFRA_ADMIN_BOOTSTRAP=1 to opt in.",
            file=sys.stderr,
        )
        sys.exit(1)

    # The test database URL is required so we never accidentally touch another
    # database. AuthSettings.from_environment() validates that DATABASE_URL
    # targets sofra_test (via get_database_url), but we also check here for a
    # clear failure mode.
    test_url = _require_env("TEST_DATABASE_URL")
    if "sofra_test" not in test_url:
        print("ERROR: TEST_DATABASE_URL must target the sofra_test database.", file=sys.stderr)
        sys.exit(1)

    username = os.getenv("ADMIN_BOOTSTRAP_USERNAME", "sofra.admin")
    phone = os.getenv("ADMIN_BOOTSTRAP_PHONE", "+962790000000")
    password = _require_env("ADMIN_BOOTSTRAP_PASSWORD")
    if len(password) < 12:
        print("ERROR: ADMIN_BOOTSTRAP_PASSWORD must be at least 12 characters.", file=sys.stderr)
        sys.exit(1)

    settings = AuthSettings.from_environment()

    engine = create_engine(test_url, connect_args={"connect_timeout": 5})
    with Session(engine) as session:
        # The admin role must be seeded by migration f03866d88101.
        admin_role = session.scalar(select(Role).where(Role.key == "admin"))
        if admin_role is None:
            print(
                "ERROR: admin role not found. Run migration f03866d88101 first.",
                file=sys.stderr,
            )
            sys.exit(1)

        existing = session.scalar(
            select(User).where(
                (User.username == username) | (User.phone_e164 == phone)
            )
        )
        if existing is not None:
            print(
                f"Admin already exists: id={existing.id} username={existing.username}",
                file=sys.stderr,
            )
            sys.exit(1)

        user = User(
            id=uuid.uuid4(),
            phone_e164=phone,
            password_hash=hash_password(password),
            role_id=admin_role.id,
            status="active",
            phone_verified_at=datetime.now(timezone.utc),
            username=username,
            full_name="Bootstrapped Administrator",
        )
        session.add(user)
        session.flush()

        # MFA is mandatory: enroll a TOTP credential for the admin. The secret
        # is encrypted at rest with AUTH_MFA_ENCRYPTION_KEY and never exposed.
        totp_secret = generate_totp_secret()
        encrypted_secret = encrypt_totp_secret(totp_secret, settings.mfa_encryption_key)
        credential = AdminMfaCredential(
            user_id=user.id,
            encrypted_secret=encrypted_secret,
            enabled_at=datetime.now(timezone.utc),
        )
        session.add(credential)
        session.commit()

        print(
            f"Admin bootstrapped: id={user.id} username={username} "
            f"phone={phone} mfa_enrolled=True"
        )
        print(
            "The admin must complete MFA verification before any session is usable. "
            "MFA cannot be bypassed.",
        )

    engine.dispose()


if __name__ == "__main__":
    main()
