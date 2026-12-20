from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.core.config import get_database_url
from app.db.session import create_database_engine
from app.services.auth import create_initial_admin


def main() -> None:
    if os.getenv("SOFRA_BOOTSTRAP_ADMIN") != "1":
        raise SystemExit("Set SOFRA_BOOTSTRAP_ADMIN=1 to enable this one-time command.")
    settings = AuthSettings.from_environment()
    del settings
    database_url = get_database_url()
    is_test = database_url.database == "sofra_test"
    if is_test and os.getenv("SOFRA_BOOTSTRAP_ALLOW_TEST") != "1":
        raise SystemExit(
            "Admin bootstrap on 'sofra_test' requires SOFRA_BOOTSTRAP_ALLOW_TEST=1."
        )
    if os.getenv("SOFRA_BOOTSTRAP_CONFIRM_DATABASE") != database_url.database:
        raise SystemExit("Database confirmation does not match the configured target.")
    username = os.getenv("SOFRA_BOOTSTRAP_ADMIN_USERNAME", "").strip().lower()
    password = os.getenv("SOFRA_BOOTSTRAP_ADMIN_PASSWORD", "")
    if not username or not password:
        raise SystemExit(
            "Admin username and password are required."
        )

    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            user = create_initial_admin(session, username, password)
    finally:
        engine.dispose()
    print(
        f"Initial administrator provisioned: id={user.id} username={user.username} "
        f"database={database_url.database} at {datetime.now(timezone.utc).isoformat()}"
    )


if __name__ == "__main__":
    main()
