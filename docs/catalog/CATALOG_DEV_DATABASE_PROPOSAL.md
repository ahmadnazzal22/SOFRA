# Proposal: persistent catalog development database

Status: **proposal only — nothing created, migrated or written.**
Requires the owner's explicit approval of this exact target and sequence.

## Why a new database

* `sofra_e2e` is a disposable end-to-end database. It currently holds 6 catalog
  artifacts with no `source_key` (test fixtures) mixed with imported rows, and
  its lifecycle allows reseeding. It must not become the permanent catalog.
* `sofra_dev` is the shared development database and existing instruction is
  that it must not be written, migrated, reset or seeded.
* The catalog needs a persistent home where a reviewed demo catalog survives
  test runs, and where "is this published?" means something.

## Exact target

| Item | Value |
|---|---|
| Server | existing PostgreSQL 16.4 container `backend-db-1` |
| Database name | `sofra_catalog_dev` |
| Owner / role | `sofra` (verified `CREATEDB`, already the owner of the other `sofra_*` databases) |
| Connection | same host/port/credentials already in the local `DATABASE_URL`, with the database path replaced by `/sofra_catalog_dev` |
| Encoding / locale | server defaults (UTF-8), no template change |
| Migration head | `d20261119confirm` |
| Confirmation guard | `SOFRA_MIGRATION_CONFIRM=sofra_catalog_dev` (already enforced by `backend/app/db/migration_target.py`) |

`sofra_catalog_dev` does not exist today (checked against `pg_database`, read
only).

## Sequence after approval

All commands are run from the repository root on the owner's machine. Nothing
below has been run.

### 1. Create the database

```bash
docker exec -i backend-db-1 psql -U sofra -d postgres -v ON_ERROR_STOP=1 \
  -c "CREATE DATABASE sofra_catalog_dev OWNER sofra;"
```

No existing database, role or Docker volume is touched.

### 2. Point the process at it and migrate

```bash
cd backend
export DATABASE_URL="postgresql+psycopg://sofra:<password-from-local-env>@<host>:<port>/sofra_catalog_dev"
export SOFRA_MIGRATION_CONFIRM=sofra_catalog_dev
python -m alembic upgrade head     # expected: d20261119confirm
python -m alembic current          # expected: d20261119confirm (head)
```

The migration module refuses any allowlisted-but-unconfirmed target and any
database outside `ALLOWED_MIGRATION_DATABASES`, so a typo cannot migrate
`sofra_dev`.

### 3. Back up before the import

```bash
docker exec backend-db-1 pg_dump -U sofra -Fc -d sofra_catalog_dev \
  > backups/sofra_catalog_dev_post_migration_<UTCSTAMP>.dump
```

Take a second dump immediately after the import
(`..._post_import_<UTCSTAMP>.dump`). Keep both. A schema-only dump
(`--schema-only`) is also useful as a fast structural reference.

### 4. Import the authoritative source

The target store must already exist in `sofra_catalog_dev` (an import never
creates a Store — it is an account and permission boundary).

```bash
cd backend
python scripts/import_restaurant_data.py plan  --store-id <store-uuid> --source ../DATA/source/menus_ar_2026.md
python scripts/import_restaurant_data.py apply --store-id <store-uuid> --source ../DATA/source/menus_ar_2026.md
python scripts/import_restaurant_data.py apply --store-id <store-uuid> --source ../DATA/source/menus_ar_2026.md
```

Expected: first plan/apply creates 2270 rows (22 brands, 22 branches, 22 menus,
160 categories, 1022 items, 1022 prices) and skips 10 rows blocked as
`conflicting_duplicate_price`; the second apply creates and updates nothing and
reports `already_applied: true`. Import runs inside one transaction, so a
failure writes nothing.

Do **not** seed this database by dumping `sofra_e2e` into it: that would copy
the 6 test artifacts. The source file is the authoritative input.

### 5. Diagnose before publishing

```bash
python scripts/import_restaurant_data.py readiness --store-id <store-uuid> \
  --json-out ../DATA/reports/catalog_dev_readiness.json
```

Expected for a fresh import: every branch blocked by `brand_not_approved`,
`brand_inactive`, `branch_not_approved`, `location_missing`,
`opening_hours_missing`, `no_active_menu`, `no_available_items`. That is the
correct state until real facts and approvals exist.

### 6. Publish — only after approvals

Publication is deliberately manual and per branch:

1. `PATCH /admin/brands/{id}/review` → approve the brand (licence decision).
2. `PUT /partner/branches/{id}/location` (or admin equivalent) with the verified
   address/city/district/coordinates and a recorded `location_source`.
3. Add confirmed opening hours per weekday (`POST/PATCH .../opening-hours`,
   `verification_status: confirmed`).
4. `PATCH /admin/branches/{id}/review` → approve; this returns 409 without a
   location and at least one confirmed active hours interval.
5. `PATCH /branches/{branch}/menus/{menu_id}` → activate the menu.
6. `PUT .../items/{item_id}/price` and `PATCH .../items/{item_id}` → set the
   availability the partner actually confirmed.

Then re-run `readiness` and verify a real
`GET /catalog/search?q=دجاج` / `?q=chicken` / `?q=dessert` /
`?browse=true&max_price=3` returns those branches before declaring the catalog
live.

## Backup and recovery plan

* **Backups:** `pg_dump -Fc` before migration work, after migration, and after
  import, stored under `backups/` with UTC timestamps; the existing
  `backups/sofra_dev_pre_unified_20261116_084404.dump` shows the convention.
* **Restore drill:** restore the post-import dump into a throwaway database
  (`sofra_catalog_dev_restore_<date>`), run
  `python scripts/import_restaurant_data.py readiness --store-id <uuid>` and
  compare row counts with the live catalog database; drop the throwaway
  database only after the comparison (separate explicit approval).
* **Recovery from a failed import:** the import is a single transaction; a
  failure leaves the database unchanged. If a successful import must be undone,
  restore the pre-import dump after dropping and recreating `sofra_catalog_dev`
  — an explicitly approved destructive operation, never automatic.
* **What this plan never does:** drop or alter `sofra_dev`, `sofra_e2e`, other
  `sofra_test*` databases, roles, or Docker volumes; copy test fixtures in; or
  publish anything.

## Cost / size

The whole dataset is ~1.4 MB of JSON and 1022 items per store. The database adds
one small schema plus that catalog; no additional service, container or volume
is required.
