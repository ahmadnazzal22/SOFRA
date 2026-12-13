"""Create (idempotently) a verified test customer for local browser testing.

Only ever writes to a ``sofra_test*`` database.
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import get_database_url
from app.models.identity import Role, User
from app.services.password import hash_password

PHONE = "+962790000001"
# Never ship a password in the repository; supply it for the run instead.
PASSWORD = os.environ.get("SOFRA_TEST_PASSWORD", "")
if len(PASSWORD) < 12:
    raise SystemExit("Set SOFRA_TEST_PASSWORD to a value of at least 12 characters.")


def main() -> int:
    url = get_database_url()
    if not str(url.database).startswith("sofra_test"):
        print("Refusing to seed a non-test database.", file=sys.stderr)
        return 2
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with Session(engine) as session, session.begin():
            role = session.scalar(select(Role).where(Role.key == "customer"))
            if role is None:
                role = Role(key="customer", name="Customer")
                session.add(role)
                session.flush()
            user = session.scalar(select(User).where(User.phone_e164 == PHONE))
            if user is None:
                user = User(
                    phone_e164=PHONE,
                    password_hash=hash_password(PASSWORD),
                    role_id=role.id,
                    status="active",
                    phone_verified_at=datetime.now(UTC),
                    full_name="Test Customer",
                    profile_completed=True,
                )
                session.add(user)
                print("created", PHONE)
            else:
                user.password_hash = hash_password(PASSWORD)
                user.status = "active"
                user.phone_verified_at = user.phone_verified_at or datetime.now(UTC)
                user.role_id = user.role_id or role.id
                print("updated", PHONE)
    finally:
        engine.dispose()
    print("password source: SOFRA_TEST_PASSWORD environment variable")
    return 0


if __name__ == "__main__":
    os.environ.setdefault("SOFRA_ENVIRONMENT", "test")
    sys.exit(main())
