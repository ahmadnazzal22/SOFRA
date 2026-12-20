"""Sanitized TCP connectivity probe for SOFRA database roles.

Reads a connection URL from SOFRA_CONNECT_URL and prints key=value lines only.
No credential value is printed or logged.
"""

from __future__ import annotations

import os
import re
import sys

import psycopg


def sanitize(value: object) -> str:
    text = str(value)
    text = re.sub(r"(postgresql(?:\+\w+)?://)[^\s@]+@", r"\1<redacted>@", text)
    text = re.sub(r"(?i)(password\s*[=:]\s*)\S+", r"\1<redacted>", text)
    return text.replace("\n", " ").replace("\r", " ")


def main() -> int:
    dsn = os.environ.get("SOFRA_CONNECT_URL", "")
    dsn = dsn.replace("postgresql+psycopg://", "postgresql://", 1)
    if not dsn:
        print("RESULT=FAIL")
        print("ERROR=missing SOFRA_CONNECT_URL")
        return 2

    try:
        with psycopg.connect(dsn, connect_timeout=5) as connection:
            database, role = connection.execute(
                "SELECT current_database(), current_user"
            ).fetchone()
            print(f"CURRENT_DATABASE={sanitize(database)}")
            print(f"CURRENT_USER={sanitize(role)}")

            if database == "postgres":
                print("TABLE_CHECK=NOT_APPLICABLE")
            else:
                privileges = connection.execute(
                    """
                    SELECT
                      has_table_privilege(
                          current_user, 'public.permissions', 'SELECT'
                      ),
                      has_table_privilege(
                          current_user, 'public.permissions', 'INSERT'
                      ),
                      has_table_privilege(
                          current_user, 'public.permissions', 'TRUNCATE'
                      ),
                      has_table_privilege(
                          current_user, 'public.spatial_ref_sys', 'SELECT'
                      ),
                      has_table_privilege(
                          current_user, 'pg_stat_statements', 'SELECT'
                      )
                    """
                ).fetchone()
                print(f"SELECT_PRIVILEGE={str(privileges[0]).lower()}")
                print(f"INSERT_PRIVILEGE={str(privileges[1]).lower()}")
                print(f"TRUNCATE_PRIVILEGE={str(privileges[2]).lower()}")
                print(f"SPATIAL_SELECT_PRIVILEGE={str(privileges[3]).lower()}")
                print(f"STATS_SELECT_PRIVILEGE={str(privileges[4]).lower()}")

            print("RESULT=PASS")
            return 0
    except Exception as exc:  # sanitized: exception text may contain connection details
        print("RESULT=FAIL")
        print(f"ERROR_TYPE={type(exc).__name__}")
        print(f"ERROR={sanitize(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
