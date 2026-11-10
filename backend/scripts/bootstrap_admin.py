from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.core.config import get_database_url
from app.db.session import create_database_engine
from app.models.identity import Role, User
from app.services.password import hash_password
from app.services.phone import normalize_phone


def main() -> None:
    if os.getenv("SOFRA_BOOTSTRAP_ADMIN") != "1":
        raise SystemExit("Set SOFRA_BOOTSTRAP_ADMIN=1 to enable this one-time command.")
    settings = AuthSettings.from_environment()
    del settings
    database_url = get_database_url()
    if database_url.database == "sofra_test":
        raise SystemExit("Admin bootstrap is not allowed on the test database.")
    if os.getenv("SOFRA_BOOTSTRAP_CONFIRM_DATABASE") != database_url.database:
        raise SystemExit("Database confirmation does not match the configured target.")
    phone = normalize_phone(os.getenv("SOFRA_BOOTSTRAP_ADMIN_PHONE", ""))
    password = os.getenv("SOFRA_BOOTSTRAP_ADMIN_PASSWORD", "")
    password_hash = hash_password(password)

    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            roles = {}
            for key, name in (
                ("customer", "Customer"),
                ("courier", "Courier"),
                ("admin", "Admin"),
            ):
                role = session.scalar(select(Role).where(Role.key == key))
                if role is None:
                    role = Role(key=key, name=name)
                    session.add(role)
                    session.flush()
                roles[key] = role
            admin_role = roles["admin"]
            existing_admins = session.scalar(
                select(func.count(User.id)).where(User.role_id == admin_role.id)
            )
            if existing_admins:
                raise SystemExit("An administrator already exists; bootstrap refused.")
            if session.scalar(select(User.id).where(User.phone_e164 == phone)):
                raise SystemExit("The supplied phone number is already registered.")
            session.add(
                User(
                    phone_e164=phone,
                    password_hash=password_hash,
                    role_id=admin_role.id,
                    status="active",
                    phone_verified_at=datetime.now(timezone.utc),
                )
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
