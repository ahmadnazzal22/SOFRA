"""CLI-only emergency admin password recovery (local execution only).

This script is NOT exposed via HTTP. It must be executed directly on the
application host. It only targets the 'sofra_test' database and requires
explicit environment opt-in flags.

Usage:
    SOFRA_ADMIN_RECOVERY=1 \
    TEST_DATABASE_URL="postgresql+psycopg://sofra:...@127.0.0.1:5432/sofra_test" \
    python scripts/recover_admin.py --username test.admin --password <new-password>

The password is not echoed in output or logs. MFA enrollment is preserved.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.config import get_database_url
from app.db.session import create_database_engine
from app.services.auth import (
    AuthenticationRejected,
    recover_single_admin_password,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Recover an administrator password on sofra_test (CLI only)."
    )
    parser.add_argument(
        "--username",
        required=True,
        help="Administrator username to recover (e.g. test.admin).",
    )
    parser.add_argument(
        "--password",
        required=True,
        help="New password for the administrator.",
    )
    args = parser.parse_args()

    if os.getenv("SOFRA_ADMIN_RECOVERY") != "1":
        print(
            "ERROR: Set SOFRA_ADMIN_RECOVERY=1 to enable this command.",
            file=sys.stderr,
        )
        return 2

    database_url = get_database_url()
    if database_url.database != "sofra_test":
        print(
            "ERROR: This command only targets 'sofra_test', not '"
            f"{database_url.database}'.",
            file=sys.stderr,
        )
        return 2

    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            try:
                user = recover_single_admin_password(
                    session,
                    username=args.username,
                    new_password=args.password,
                )
            except AuthenticationRejected as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1
            except ValueError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1
    finally:
        engine.dispose()

    print(
        f"Admin password recovered: username={user.username} "
        f"status={user.status} "
        f"database={database_url.database} "
        f"at={datetime.now(timezone.utc).isoformat()}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
