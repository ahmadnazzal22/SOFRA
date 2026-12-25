"""Create the isolated test database used by this repository's catalog work.

Refuses anything whose name is not ``sofra_test_*`` so a production database can
never be created or touched by this helper.
"""

from __future__ import annotations

import sys

import psycopg

DATABASE = "sofra_test_kilo"
ADMIN_DSN = "postgresql://postgres:local-dev-only-not-a-secret@127.0.0.1:5432/postgres"

if not DATABASE.startswith("sofra_test_"):
    raise SystemExit("Refusing to create a non-test database.")


def main() -> int:
    with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("select 1 from pg_database where datname = %s", (DATABASE,))
            if cur.fetchone() is None:
                cur.execute(
                    f'CREATE DATABASE "{DATABASE}" OWNER sofra TEMPLATE template0'
                )
                print(f"created {DATABASE}")
            else:
                print(f"{DATABASE} already exists")
            cur.execute(f'ALTER DATABASE "{DATABASE}" OWNER TO sofra')
        conn.execute("commit")
    dsn = f"postgresql://postgres:local-dev-only-not-a-secret@127.0.0.1:5432/{DATABASE}"
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        print("postgis ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
