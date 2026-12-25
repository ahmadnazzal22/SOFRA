"""Create idempotent test accounts (admin, courier, restaurant) in sofra_test.

Only ever writes to a ``sofra_test*`` database with schema ``sofra_core``.
Credentials are read exclusively from environment variables — never committed.
"""

from __future__ import annotations

import base64
import os
import sys
import uuid
from datetime import UTC, datetime

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.core.config import get_test_database_url
from app.models.authentication import AdminMfaCredential
from app.models.courier import CourierProfile
from app.models.identity import Role, User
from app.models.stores import Store, StoreMembership, StoreRole
from app.services.mfa import encrypt_totp_secret
from app.services.password import hash_password

# Required environment variables (never hardcoded here).
REQUIRED_ENVS = [
    "SOFRA_ADMIN_PHONE",
    "SOFRA_ADMIN_PASSWORD",
    "SOFRA_ADMIN_TOTP_SECRET",
    "SOFRA_COURIER_PHONE",
    "SOFRA_COURIER_PASSWORD",
    "SOFRA_RESTAURANT_PHONE",
    "SOFRA_RESTAURANT_PASSWORD",
    "AUTH_MFA_ENCRYPTION_KEY",
]


def _require_env() -> dict[str, str]:
    missing = [k for k in REQUIRED_ENVS if not os.getenv(k)]
    if missing:
        print(f"Missing env vars: {', '.join(missing)}", file=sys.stderr)
        sys.exit(2)
    return {k: os.getenv(k, "") for k in REQUIRED_ENVS}


def _validate_target(url) -> None:
    db_name = url.database or ""
    if not db_name.startswith("sofra_test"):
        print(f"Refusing to seed non-test database: {db_name}", file=sys.stderr)
        sys.exit(2)


def _validate_schema(engine) -> None:
    with engine.connect() as conn:
        schema = conn.scalar(text("SELECT current_schema()"))
        if schema != "sofra_core":
            print(
                f"Refusing: expected schema 'sofra_core', got '{schema}'",
                file=sys.stderr,
            )
            sys.exit(2)


def main() -> int:
    env = _require_env()
    url = make_url(get_test_database_url())
    _validate_target(url)

    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        _validate_schema(engine)

        settings = AuthSettings.from_environment()
        mfa_key = settings.mfa_encryption_key

        with Session(engine) as session, session.begin():
            # ---- Roles ----
            admin_role = session.scalar(select(Role).where(Role.key == "admin"))
            courier_role = session.scalar(select(Role).where(Role.key == "courier"))
            customer_role = session.scalar(select(Role).where(Role.key == "customer"))
            if not all([admin_role, courier_role, customer_role]):
                print("Missing global roles; run seed_global_roles first.", file=sys.stderr)
                sys.exit(3)

            # ---- Store + store role for restaurant ----
            store = session.scalar(select(Store).limit(1))
            if store is None:
                store = Store(name="فرع اختبار", test_data_key="test-store-001")
                session.add(store)
                session.flush()
            owner_role = session.scalar(
                select(StoreRole).where(
                    StoreRole.store_id == store.id, StoreRole.key == "owner"
                )
            )
            if owner_role is None:
                owner_role = StoreRole(
                    store_id=store.id, key="owner", name="مالك الفرع"
                )
                session.add(owner_role)
                session.flush()

            def _upsert_user(
                phone: str,
                password: str,
                role: Role,
                full_name: str,
                username: str | None = None,
            ) -> User:
                user = session.scalar(
                    select(User).where(User.phone_e164 == phone)
                )
                pw_hash = hash_password(password)
                if user is None:
                    user = User(
                        phone_e164=phone,
                        password_hash=pw_hash,
                        role_id=role.id,
                        status="active",
                        phone_verified_at=datetime.now(UTC),
                        full_name=full_name,
                        profile_completed=True,
                        username=username,
                    )
                    session.add(user)
                    session.flush()
                else:
                    user.password_hash = pw_hash
                    user.status = "active"
                    user.phone_verified_at = (
                        user.phone_verified_at or datetime.now(UTC)
                    )
                    user.role_id = role.id
                    user.full_name = full_name
                    user.profile_completed = True
                    if username is not None:
                        user.username = username
                return user

            # ---- Admin user + MFA credential ----
            admin_user = _upsert_user(
                env["SOFRA_ADMIN_PHONE"],
                env["SOFRA_ADMIN_PASSWORD"],
                admin_role,
                "مدير اختبار",
                env["SOFRA_ADMIN_PHONE"].replace("+", ""),
            )
            totp_secret = env["SOFRA_ADMIN_TOTP_SECRET"]
            encrypted = encrypt_totp_secret(totp_secret, mfa_key)
            cred = session.scalar(
                select(AdminMfaCredential).where(
                    AdminMfaCredential.user_id == admin_user.id
                )
            )
            if cred is None:
                cred = AdminMfaCredential(
                    user_id=admin_user.id,
                    encrypted_secret=encrypted,
                )
                session.add(cred)
            else:
                cred.encrypted_secret = encrypted
                cred.failed_attempts = 0
                cred.blocked_until = None

            # ---- Courier user + profile ----
            courier_user = _upsert_user(
                env["SOFRA_COURIER_PHONE"],
                env["SOFRA_COURIER_PASSWORD"],
                courier_role,
                "مندوب اختبار",
                env["SOFRA_COURIER_PHONE"].replace("+", ""),
            )
            profile = session.scalar(
                select(CourierProfile).where(
                    CourierProfile.user_id == courier_user.id
                )
            )
            if profile is None:
                profile = CourierProfile(
                    user_id=courier_user.id,
                    availability="offline",
                )
                session.add(profile)

            # ---- Restaurant user + store membership ----
            rest_user = _upsert_user(
                env["SOFRA_RESTAURANT_PHONE"],
                env["SOFRA_RESTAURANT_PASSWORD"],
                customer_role,
                "مطعم اختبار",
                env["SOFRA_RESTAURANT_PHONE"].replace("+", ""),
            )
            membership = session.scalar(
                select(StoreMembership).where(
                    StoreMembership.store_id == store.id,
                    StoreMembership.user_id == rest_user.id,
                )
            )
            if membership is None:
                membership = StoreMembership(
                    store_id=store.id,
                    user_id=rest_user.id,
                    store_role_id=owner_role.id,
                    status="active",
                )
                session.add(membership)
            else:
                membership.status = "active"
                membership.store_role_id = owner_role.id

        print("Test accounts provisioned in sofra_test (schema: sofra_core).")
        print("Phones masked: admin=***, courier=***, restaurant=***")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
