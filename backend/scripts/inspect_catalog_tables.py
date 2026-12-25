"""List tables, owners, grants for sofra_test (diagnostic)."""

from __future__ import annotations

import os

import psycopg

DSN = os.environ.get(
    "SOFRA_INSPECT_DSN",
    "postgresql://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test",
)

with psycopg.connect(DSN) as conn:
    with conn.cursor() as cur:
        cur.execute("select current_database(), current_user, version()")
        print(cur.fetchone())
        cur.execute(
            """
            select table_schema, table_name, table_type
            from information_schema.tables
            where table_schema not in ('pg_catalog', 'information_schema')
            order by 1, 2
            """
        )
        for row in cur.fetchall():
            print(row)
        cur.execute(
            """
            select grantee, table_schema, table_name, string_agg(privilege_type, ',')
            from information_schema.role_table_grants
            where table_schema = 'public'
            group by 1,2,3
            order by 1,3
            """
        )
        print("== grants")
        for row in cur.fetchall():
            print(row)
