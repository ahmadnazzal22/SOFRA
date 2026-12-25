"""Diagnostic: table owners and counts in sofra_test (connect as postgres)."""

from __future__ import annotations

import psycopg

DSN = "postgresql://postgres:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_test"

with psycopg.connect(DSN) as conn:
    with conn.cursor() as cur:
        cur.execute("select current_user")
        print("user:", cur.fetchone())
        cur.execute(
            """
            select c.relname, pg_get_userbyid(c.relowner) as owner, c.relkind
            from pg_class c join pg_namespace n on n.oid = c.relnamespace
            where n.nspname = 'public' and c.relkind in ('r','p')
            order by 1
            """
        )
        for row in cur.fetchall():
            print(row)
        cur.execute("select version_num from alembic_version")
        print("alembic:", cur.fetchall())
        for table in ("brands", "branches", "menus", "categories", "items", "branch_items"):
            try:
                cur.execute(f"select count(*) from {table}")
                print(table, cur.fetchone())
            except Exception as exc:  # noqa: BLE001
                print(table, "ERR", exc)
                conn.rollback()
