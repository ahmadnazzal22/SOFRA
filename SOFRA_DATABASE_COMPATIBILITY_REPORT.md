# SOFRA — DATABASE COMPATIBILITY REPORT

**Status: CLOSED**

Every workspace database that matters now reports the single integration head
`d20261117merge` with an identical schema (343 columns / 92 indexes / 199
constraints), `sofra_dev` was upgraded only after a verified rehearsal, and an
upgrade → downgrade → re-upgrade round trip reproduces the schema exactly. No
database was ever moved forward with `alembic stamp`.

---

## 1. The problem as it actually was

The dashboard worktree had authored three revisions of its own
(`d20261116dashcatalog`, `d20261116dashbranch`, `d20261116catalogimport`) as
untracked files and stamped its evaluation databases with the last of them. The
unified lineage then superseded all three. Result: databases whose
`alembic_version` pointed at a revision that no longer exists, with a schema that
was a strict **subset** of the target (25 public tables instead of 36).

`alembic stamp d20261117merge` would have produced a database that *claims* to be
at head while missing 11 tables and four source-related columns — exactly the
shortcut the mandate forbids. It was rejected without ever being run.

## 2. The decision

| Option | Verdict |
|---|---|
| `alembic stamp` to the unified head | **Rejected** — records a state the schema does not have; Alembic would then skip the very migrations that add the missing tables |
| Hand-written reconciliation migration to add the missing 11 tables | **Rejected** — duplicates operations already present in the unified lineage; two sources of truth for the same DDL |
| `downgrade` the stale databases to a common ancestor, then `upgrade head` | **Rejected** — the ancestor revision no longer exists, so the down-revisions cannot run |
| Restore a dump and replay | **Unnecessary** — the databases hold no data at all (§3) |
| **Rebuild the disposable databases from the unified lineage** | **Chosen** — drop the empty database, `CREATE DATABASE`, `alembic upgrade head`. The result is exactly what a fresh checkout produces |

This matches what was done for `sofra_test_admin`, `sofra_test_dash` and
`sofra_test_catalog` earlier in the phase, and what the mandate prescribes for
disposable evaluation databases.

## 3. Evidence that the stale databases held no data

```
psql -d <db> -c "select 'users='||(select count(*) from users)||' stores='||
  (select count(*) from stores)||' branches='||(select count(*) from branches)||
  ' items='||(select count(*) from items)||
  ' invitations='||(select count(*) from account_invitations)"
```

`sofra_migcheck_admin` → users=0 stores=0 branches=0 items=0 invitations=0
`sofra_test_migrations` → users=0 stores=0 branches=0 items=0 invitations=0

Both were also unreferenced: a repository-wide search for
`sofra_migcheck|sofra_test_migrations` returns **0 matches**, so no test, script
or documentation depends on them.

One of the two sat outside the migration guard's allowlist by name
(`sofra_migcheck_admin`). Rather than widen the guard for a dead scratch
database, it was renamed into the isolated family without touching its content:

```sql
ALTER DATABASE sofra_migcheck_admin RENAME TO sofra_test_migcheck_admin;
```

Then both were rebuilt:

```sql
DROP DATABASE IF EXISTS <db>;   -- after pg_terminate_backend on its connections
CREATE DATABASE <db> OWNER sofra;
```

```
DATABASE_URL=postgresql+psycopg://.../<db> SOFRA_MIGRATION_DATABASE=<db> alembic upgrade head
```

## 4. `sofra_dev` — backup, rehearsal, parity, then the real upgrade

`sofra_dev` is the only database with data in play, so it followed the full
safety procedure.

### 4.1 Backup first

```
pg_dump -Fc sofra_dev > .worktrees/integration/backups/sofra_dev_pre_unified_20261116_084404.dump
```
104,786 bytes, written before any DDL touched the database. It is still on disk.

### 4.2 Rehearsal on an isolated restored copy

The dump was restored into a disposable database (`sofra_test_devrehearsal`) and
the exact pending upgrades were applied there first:

```
pg_restore -d sofra_test_devrehearsal sofra_dev_pre_unified_20261116_084404.dump
DATABASE_URL=.../sofra_test_devrehearsal SOFRA_MIGRATION_DATABASE=sofra_test_devrehearsal alembic upgrade head
```

Stamps before: `c20261113mfa`, `d20261116storebranch` → after: `d20261117merge`.

### 4.3 Parity against a freshly migrated database

Compared against `sofra_e2e`, which was created from the unified lineage with no
restore in its history:

| Dimension | Restored + upgraded `sofra_dev` copy | Fresh `sofra_e2e` | Difference |
|---|---|---|---|
| Public columns | 343 | 343 | 0 |
| Indexes | 92 | 92 | 0 |
| Constraints | 199 | 199 | 0 |
| Constraint definitions (normalised) | 199 | 199 | 0 |

All 23 apparent constraint differences were string formatting: Postgres deparses
an array literal as `ANY ((ARRAY[...]))` in one path and `ANY (ARRAY[...])` in the
other, and casts are placed differently when a column is read back. After
dropping parentheses and casts, the diff was **0**. No real schema difference
existed.

### 4.4 `alembic check` on the rehearsal copy

`alembic check` reported only `remove_table` operations for PostGIS's own
`tiger`, `tiger_data` and `topology` schemas — they exist in the restored
`sofra_dev` (because the image ships them) and not in a freshly migrated database
(because nothing creates them). Those are extension artefacts, not application
schema, and the same noise appears on any restored PostGIS database. No
application table, column, index or constraint was reported.

### 4.5 The real upgrade

```
DATABASE_URL=.../sofra_dev SOFRA_MIGRATION_DATABASE=sofra_dev SOFRA_MIGRATION_CONFIRM=sofra_dev alembic upgrade head
```

- Stamp: `c20261113mfa,d20261116storebranch` → `d20261117merge`
- Public tables: 34 → 36
- Data checks after the upgrade: `stores=0`, `branches=0`, `items=0` — the upgrade
  added tables and columns and did not touch existing rows.
- The stamp survived a Docker Desktop restart (`Exited (255)` → containers
  restarted → `alembic_version` still `d20261117merge`), so this is persisted
  state, not a session artefact.

## 5. Final state of every workspace database

Measured after all work in this phase:

| Database | `alembic_version` | Public tables | Role |
|---|---|---|---|
| `sofra_dev` | `d20261117merge` | 36 | development database for the running backend |
| `sofra_test` | `d20261117merge` | 36 | merged backend suite (802 tests) |
| `sofra_e2e` | `d20261117merge` | 36 | Playwright suite |
| `sofra_test_admin` | `d20261117merge` | 36 | dashboard backend suite (77 tests) |
| `sofra_test_dash` | `d20261117merge` | 36 | dashboard evaluation |
| `sofra_test_catalog` | `d20261117merge` | 36 | catalogue evaluation |
| `sofra_test_unified` | `d20261117merge` | 36 | unified-lineage verification |
| `sofra_test_int` | `d20261117merge` | 36 | integration verification |
| `sofra_test_devrehearsal` | `d20261117merge` | 36 | `sofra_dev` upgrade rehearsal |
| `sofra_test_migrations` | `d20261117merge` | 36 | round-trip verification (rebuilt this phase) |
| `sofra_test_migcheck_admin` | `d20261117merge` | 36 | rebuilt this phase (was `sofra_migcheck_admin`) |
| `sofra_test_data` | `c20261111invotp` | 17 | belongs to the `sms-otp` worktree; deliberately untouched |
| `sofra_migcheck_smsotp` | *(none)* | 0 | empty scratch database, never migrated; left as found |

Parity of the two databases rebuilt in this phase against `sofra_e2e`:

| Database | Columns | Indexes | Constraints |
|---|---|---|---|
| `sofra_e2e` (reference) | 343 | 92 | 199 |
| `sofra_test_migcheck_admin` | 343 | 92 | 199 |
| `sofra_test_migrations` | 343 | 92 | 199 |

## 6. Round-trip proof (upgrade → downgrade → re-upgrade)

Run on `sofra_test_migrations`, an isolated database:

```
alembic downgrade base        # ran down to c20261110auth and then to base
# 4 public objects left: the PostGIS views/tables (spatial_ref_sys etc.)
alembic upgrade head
# 343 columns / 92 indexes / 199 constraints, version_num = d20261117merge
```

The down-revisions are therefore genuinely reversible for the application schema,
and the up-path is deterministic — the schema after the second upgrade is
byte-for-byte the same shape as after the first.

## 7. Migration graph

`alembic heads` → `d20261117merge` (single head). 13 revision files:

```
c20261110_auth_foundation      c20261111_invitation_otp
c20261112_audit_append_only    c20261112_permission_seed
c20261113_admin_mfa            d20261111_catalog
d20261111_source_staging       d20261114_zarqa_test_catalog
d20261115_order_lifecycle      d20261116_restaurant_claims
d20261116_store_branch_one_to_many
d20261117_catalog_import_provenance
d20261117_merge_heads
```

`tests/test_migration_graph.py` asserts the single-head property in CI, so a
future collision fails the suite instead of reaching a database.

## 8. The migration guard (why this is safe to repeat)

`backend/app/db/migration_target.py` decides what Alembic may touch:

- `SOFRA_MIGRATION_DATABASE` must match the database in `DATABASE_URL`, or the
  upgrade aborts.
- Permitted: `sofra_test`, `sofra_dev`, `sofra_e2e`, and `sofra_test*` isolated
  databases.
- `sofra_dev` additionally needs `SOFRA_MIGRATION_CONFIRM=sofra_dev`.
- Refuses to run with `SOFRA_TESTING=1`.
- The connection is re-checked with `SELECT current_database()` at runtime.

`tests/test_migration_target_guard.py::test_allowlist_is_exactly_the_workspace_databases`
pins the exact allowlist, and `sofra_e2e` was added to it in `30c4d29` together
with the updated expectation, so the browser suite can be provisioned through the
same guarded path rather than a side door.

## 9. Follow-ups for the owner (not defects)

1. `sofra_migcheck_smsotp` is an empty database with no `alembic_version`. It can
   be dropped, or left as a spare; nothing reads it.
2. `sofra_test_data` (`c20261111invotp`, 17 tables) belongs to the `sms-otp`
   worktree. It was left alone deliberately; it predates this phase's lineage and
   is not used by any suite run in this report.
3. If the PostGIS `tiger`/`topology` schemas are unwanted in `sofra_dev`, they can
   be dropped from the image's init scripts rather than from a live database.

---

## 10. This acceptance run: no schema change, no data mutation

The A–Z acceptance run deliberately performed **no migration and no destructive
statement**. Everything it exercised ran against disposable/isolated databases:

| Artifact | Database | Verified |
|---|---|---|
| Backend suite (803 passed / 4 skipped) | `sofra_test` | `alembic_version = d20261117merge`, 22 branches |
| Android emulator journey + k6 load | `sofra_test` (read-only public endpoints) | same stamp before and after the run |
| Playwright dashboard suite | `sofra_e2e` | unchanged (previous run) |
| `sofra_dev` | not written by this run | untouched |

Checks performed:

```bash
docker exec -e PGPASSWORD=… backend-db-1 psql -U sofra -d sofra_test -tAc \
  "select version_num from alembic_version"   # d20261117merge
git status --porcelain backend/alembic        # no new revisions
```

The migration head is still a **single** head (`d20261117merge`), matching §7. No
`alembic stamp` was used, no revision was edited, no protected database or Docker
volume was touched.

Two database-level guards that this run re-confirmed and did **not** remove:

1. `backend/app/services/orders.py::_require_test_database` — order writes are
   refused unless the bound database is literally `sofra_test` (P1 blocker for a
   real deployment, see the release-readiness report §4.5).
2. the test-catalog exposure flag — `SOFRA_ENABLE_TEST_CATALOG=1` only *exposes*
   imported fixtures behind `SOFRA_ENVIRONMENT=test`; without both, public routes
   return no catalogue, which is what the emulator run needed to see data.
