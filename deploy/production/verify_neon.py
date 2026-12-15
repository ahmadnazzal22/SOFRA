#!/usr/bin/env python3
"""Pre-deployment Neon (direct connection) verification.

Usage (owner-run, after creating the Neon project):
    DATABASE_URL=<neon DIRECT connection string, database sofra_test> \
      python deploy/production/verify_neon.py [expected_alembic_head]

Checks, in order:
1. Connectivity + server version.
2. PostGIS extension present with version (CREATE EXTENSION is only
   attempted when missing, as the connecting role permits).
3. Alembic version table equals the expected head.
4. Session-level advisory lock semantics across two connections
   (the finance scheduler contract — this is why the direct,
   non-pooled endpoint is mandatory).
5. SKIP LOCKED claim behaviour on a temp table.

Prints PASS/FAIL per check; never prints the connection URL or secrets.
Run it locally first against sofra_test to validate the script itself.
"""

import os
import sys

EXPECTED_HEAD_DEFAULT = "v20261211_staff_role"


def main() -> int:
    from sqlalchemy import create_engine, text

    url = os.getenv("DATABASE_URL", "")
    if not url:
        print("FAIL missing DATABASE_URL", flush=True)
        return 2
    expected_head = sys.argv[1] if len(sys.argv) > 1 else EXPECTED_HEAD_DEFAULT
    failures = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        print(f"{'PASS' if ok else 'FAIL'} {name} {detail}".rstrip(), flush=True)
        if not ok:
            failures += 1

    engine = create_engine(url, poolclass=None)
    try:
        with engine.connect() as c:
            version = c.execute(text("select version()")).scalar()
            check("connectivity", bool(version), str(version)[:60])
            dbname = c.execute(text("select current_database()")).scalar()
            expected_db = os.getenv("EXPECTED_DB_NAME", "sofra_test")
            check("database_name", dbname == expected_db, f"db={dbname}")
            try:
                c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
                c.commit()
            except Exception as exc:  # noqa: BLE001 - reported as check detail
                print(f"NOTE postgis create skipped: {type(exc).__name__}", flush=True)
            try:
                pv = c.execute(text("select extversion from pg_extension where extname='postgis'")).scalar()
            except Exception:  # noqa: BLE001 - absence reported as check
                pv = None
            check("postgis_extension", pv is not None, f"version={pv}")
            schema = os.getenv("SOFRA_DB_SCHEMA", "public").strip()
            if not (schema.isidentifier()):
                schema = "public"
            try:
                head_db = c.execute(
                    text(f'SELECT version_num FROM "{schema}".alembic_version')
                ).scalar()
            except Exception:  # noqa: BLE001 - absence reported as check
                head_db = None
            check("alembic_head", head_db == expected_head, f"db={head_db} expected={expected_head}")
    finally:
        engine.dispose()

    # Session advisory lock across two independent connections.

    e1 = create_engine(url)
    e2 = create_engine(url)
    try:
        with e1.connect() as c1, e2.connect() as c2:
            got1 = c1.execute(text("select pg_try_advisory_lock(987654321)")).scalar()
            got2 = c2.execute(text("select pg_try_advisory_lock(987654321)")).scalar()
            check("advisory_lock_exclusive", got1 is True and got2 is False, f"a={got1} b={got2}")
            c1.execute(text("select pg_advisory_unlock(987654321)"))
            c1.commit()
            got2b = c2.execute(text("select pg_try_advisory_lock(987654321)")).scalar()
            check("advisory_lock_reacquire", got2b is True)
            c2.execute(text("select pg_advisory_unlock(987654321)"))
            c2.commit()
            # SKIP LOCKED claim on a disposable probe table (dropped after).
            # Temp tables are session-local, so a regular table is used.
            with e1.begin() as tx:
                tx.execute(text("drop table if exists public._neon_probe"))
                tx.execute(text("create table public._neon_probe (id int primary key, claimed boolean default false)"))
                tx.execute(text("insert into public._neon_probe values (1,false),(2,false)"))
            try:
                with e1.begin() as tx1, e2.begin() as tx2:
                    claim_sql = (
                        "select id from public._neon_probe where not claimed"
                        " order by id for update skip locked"
                    )
                    tx1.execute(text(claim_sql + " limit 1"))
                    rows2 = tx2.execute(text(claim_sql)).fetchall()
                    check("skip_locked_claim", {r[0] for r in rows2} == {2}, f"rows={rows2}")
            finally:
                with e1.begin() as tx:
                    tx.execute(text("drop table if exists public._neon_probe"))
    finally:
        e1.dispose()
        e2.dispose()

    print("NEON_VERIFY_PASS" if failures == 0 else f"NEON_VERIFY_FAIL failures={failures}", flush=True)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
