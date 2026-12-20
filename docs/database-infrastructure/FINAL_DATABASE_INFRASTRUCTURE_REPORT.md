# Final Database Infrastructure Report

**Date:** 2026-11-20  
**Final decision:** **GO** — all authorized database infrastructure work is complete.  
**Canonical repository:** `C:\dev\SOFRA`  
**Branch / HEAD:** `master` / `2c893c071228bc9effe8c988757d7cab1f0e11d3`

---

## 1. Outcome

The isolated SOFRA PostgreSQL stack is healthy, persistent, migrated, backed up, restore-tested, and documented. Both live databases are at the single Alembic head `d20261120pyld`, remain isolated from each other, retain their existing data, and pass schema, extension, role, connectivity, restart, and test verification.

The previously pending `sofra_dev` migration was performed under explicit authorization after a fresh backup, isolated test restore, and additive-migration safety review. No data loss or destructive migration behavior was observed.

There are no failed, skipped, or blocked database infrastructure gates. The only nonzero static check is the pre-existing full-backend Ruff baseline, which is outside the database scope and documented in section 9.

---

## 2. Final container, volume, and database state

| Item | Final value |
| --- | --- |
| Runtime | Rancher Desktop 1.25.0, Moby/`dockerd`, Kubernetes disabled, WSL2 preserved |
| PostgreSQL | 18.7 (Debian 18.7-1.pgdg13+5), UTF8, UTC, data checksums enabled |
| Compose project | `sofra-database-infra` |
| Container | `sofra-infra-postgres` |
| Container ID | `1a1567e2f66ade501ea69ed62bbf98e89db4bf7a28a95d682b39db5283d4f31a` |
| Host binding | `127.0.0.1:55620 -> 5432/tcp` |
| Named volume | `sofra_infra_pgdata` (mounted at `/var/lib/postgresql`) |
| Image | `sofra/postgres:18-postgis3.7-pgvector0.8.7-pgcron1.6.8` |
| PostGIS base pin | `postgis/postgis:18-3.7@sha256:fe440a27c6567aefa932e988962e5827bb2c29e4b97dac2ca5268f5eafe10262` |

Live and retained databases:

| Database | Owner | Alembic revision | State |
| --- | --- | --- | --- |
| `sofra_dev` | `sofra_migrations` | `d20261120pyld` | Migrated. Schema seeds only; no catalog seed rows. |
| `sofra_test` | `sofra_migrations` | `d20261120pyld` | Migrated and seeded with approved non-production catalog. |
| `sofra_restore_verify_20261120T023628Z` | `sofra_migrations` | `d20261120pyld` | Earlier retained restore-verification copy. |
| `sofra_restore_verify_sofra_dev_20261120T024858Z` | `sofra_migrations` | `NONE` | Retained pre-migration `sofra_dev` restore. |
| `sofra_restore_verify_sofra_test_20261120T024914Z` | `sofra_migrations` | `d20261120pyld` | Retained pre-final `sofra_test` restore. |
| `sofra_restore_verify_sofra_dev_20261120T025627Z` | `sofra_migrations` | `d20261120pyld` | Retained final-state `sofra_dev` restore. |
| `sofra_restore_verify_sofra_test_20261120T025647Z` | `sofra_migrations` | `d20261120pyld` | Retained final-state `sofra_test` restore. |
| `postgres` | `postgres` | n/a | Administrative database; `pg_cron` installed; no jobs scheduled. |

No database was dropped. All verification targets were created fresh without `-Force` and retained for inspection.

---

## 3. `sofra_dev` migration

### 3.1 Pre-migration safeguards

- Canonical repository and target were confirmed before any migration action.
- Git status and HEAD were inspected; no Git history operation was performed.
- Current database container, volume, databases, roles, extensions, and Alembic state were inspected.
- AI Assistant and Freebuff connection configuration was inspected from actual files and processes. Both use separate PostgreSQL instances and roles, not the `55620` stack.
- All 12 Alembic upgrade files were reviewed. Upgrade paths are additive only: no `DELETE`, `TRUNCATE`, `UPDATE`, `DROP TABLE`, or `DROP COLUMN`; two guarded CHECK-constraint replacements are schema-only; `public.spatial_ref_sys` is not referenced by any migration.
- The migration target was guarded to exactly `sofra_dev` by `Invoke-SofraDevMigration.ps1 -ConfirmDev`.

### 3.2 Backup and test restore before migration

| Item | Value |
| --- | --- |
| Backup/restore artifact | `backup_restore_verification_sofra_dev_20261120T024858Z.txt` |
| Backup file | `sofra_dev_20261120T024900Z.dump` |
| Backup size | 6,336 bytes |
| SHA256 | `02662F2B8835E41E9BF8F9BCE332EDC1EF9B111A78F281031DA7F9022220B78A` |
| Format | Custom-format `pg_dump`; `pg_restore -l` succeeded |
| TOC entries | 36 |
| Fresh restore target | `sofra_restore_verify_sofra_dev_20261120T024858Z` |
| Result | PASSED, failures=0 |

### 3.3 Pre/post data verification

| Check | Before | After |
| --- | --- | --- |
| Alembic revision | `NONE` (no `alembic_version`) | `d20261120pyld` |
| Public tables | 1 (`public.spatial_ref_sys`) | 50 |
| `public.spatial_ref_sys` rows | 8,500 | 8,500 |
| Constraints | n/a | 661 |
| Indexes | n/a | 133 |
| Non-internal triggers | n/a | 9 |
| Mandatory extensions in `sofra_dev` | 7 | 7 |
| Business catalog seed rows | 0 | 0 |
| `sofra_test` snapshot during dev migration | seeded | unchanged |

Post-migration schema seeds in `sofra_dev`: `permissions=14`, `loyalty_tiers=4`, `loyalty_program_settings=1`. Business tables such as `brands`, `stores`, `branches`, `items`, `orders`, and source-import tables remain empty.

Evidence: `sofra_dev_migration_20261120T025107Z.txt` (preflight) and `sofra_dev_migration_20261120T025115Z.txt` (apply) in `infrastructure/database/artifacts/`.

---

## 4. Final backup and restore evidence

Both final-state live databases were backed up again after the full test suite and restart check. Each backup was checksum-verified, validated with `pg_restore -l`, restored into a newly named isolated database, and compared against the source and both live databases.

| Database | Backup file | Bytes | SHA256 | TOC entries | Fresh restore target | Result |
| --- | --- | ---: | --- | ---: | --- | --- |
| `sofra_dev` | `sofra_dev_20261120T025630Z.dump` | 197,925 | `D4F280528A28B3A618A59793E598761525B3542F8D8FE8FA7D23CE096B2A4569` | 429 | `sofra_restore_verify_sofra_dev_20261120T025627Z` | PASSED |
| `sofra_test` | `sofra_test_20261120T025651Z.dump` | 636,347 | `766C7BE42221892B0C40C010B4C634D3755CBD5846040744696F43CF1663F5C5` | 429 | `sofra_restore_verify_sofra_test_20261120T025647Z` | PASSED |

Both restored targets report revision `d20261120pyld`. The workflow confirmed that neither `sofra_dev` nor `sofra_test` was overwritten during either restore verification.

Authoritative artifacts:

- `backup_restore_verification_sofra_dev_20261120T025627Z.txt`
- `backup_restore_verification_sofra_test_20261120T025647Z.txt`

Procedures, retention guidance, and recovery limitations are in `infrastructure/database/DATABASE_BACKUP_RESTORE.md`.

---

## 5. Extension verification

Evidence: `extension_verification_20261120T025357Z.txt` and `schema_verification_20261120T025357Z.txt`.

| Extension | `sofra_dev` | `sofra_test` | `postgres` | Notes |
| --- | --- | --- | --- | --- |
| PostGIS 3.7.0 | Installed and functional | Installed and functional | n/a | `spatial_ref_sys=8500`; SRID 4326 geometry probes passed. |
| pgvector 0.8.7 | Installed and functional | Installed and functional | n/a | Distance query and HNSW index probe passed. |
| pg_stat_statements | Installed | Installed | Installed | Visibility probe passed; SELECT grant limited to `sofra_monitor`. |
| pg_trgm / unaccent | Installed | Installed | n/a | Similarity and unaccent probe passed. |
| btree_gin / btree_gist | Installed | Installed | n/a | GiST/GIN probe passed. |
| pg_cron 1.6.8 | Not installed | Not installed | Installed only here | Launcher active; `cron.job` count 0; schedule/unschedule probe passed and left no job. |

PostgreSQL 19 remains deferred until pgvector and other critical extensions publish verified stable support.

---

## 6. Roles, privileges, and isolation

Evidence: `schema_verification_20261120T025357Z.txt` and `application_connectivity_20261120T025745Z.txt`.

- `sofra_admin` is the only `sofra_*` superuser.
- `sofra_app_dev`, `sofra_app_test`, `sofra_migrations`, and `sofra_monitor` are non-superusers and can log in.
- Application roles have `DELETE,INSERT,SELECT,UPDATE` on public tables and no `TRUNCATE`.
- `sofra_monitor` has read-only statistics access (`pg_read_all_stats`, `pg_stat_statements` SELECT) and SELECT on `public.spatial_ref_sys`; it has no business-table write privileges.
- `sofra_migrations` has the privileges required for schema changes and is not a superuser.
- Cross-database access boundaries were verified: `sofra_app_dev` cannot connect to `sofra_test`, and `sofra_app_test` cannot connect to `sofra_dev`.
- Both databases have identical structural counts: 50 public tables, 661 public constraints, 133 public indexes, 9 non-internal triggers.
- Snapshots are distinct: `sofra_dev` has no catalog rows; `sofra_test` retains the seeded catalog.
- No duplicate table names or duplicate table grants were found.

---

## 7. Test commands and results

Concise evidence index: `infrastructure/database/artifacts/final_validation_summary.txt`.

| Gate | Command | Status | Exit | Result / artifact |
| --- | --- | --- | ---: | --- |
| Health | `.\Invoke-DatabaseHealthCheck.ps1` | Passed | 0 | PostgreSQL 18.7, both DBs, 7 mandatory extensions each. |
| Alembic | `.\Invoke-AlembicValidation.ps1` | Passed | 0 | 1 head, `d20261120pyld`, 151 history lines; `alembic_validation_summary.txt`. |
| Extensions | `.\Invoke-ExtensionVerification.ps1` | Passed | 0 | `extension_verification_20261120T025357Z.txt`. |
| Schema/privileges/data | `.\Invoke-SchemaVerification.ps1` | Passed | 0 | `schema_verification_20261120T025357Z.txt`, failures=0. |
| Connectivity | `.\Invoke-ApplicationConnectivity.ps1` | Passed | 0 | 7 positive connections, 2 denied cross-connections; `application_connectivity_20261120T025745Z.txt`. |
| Database suite | `.\Run-DatabaseTests.ps1` | Passed | 0 | `80 passed, 621 warnings in 10.93s`; `database_tests_20261120T025541Z.txt`. |
| Restart persistence | `.\Invoke-RestartPersistenceCheck.ps1` | Passed | 0 | `restart_persistence_20261120T025607Z.txt`, failures=0. |
| Dev backup/restore | `.\Invoke-BackupRestoreVerification.ps1 -Database sofra_dev` | Passed | 0 | `backup_restore_verification_sofra_dev_20261120T025627Z.txt`. |
| Test backup/restore | `.\Invoke-BackupRestoreVerification.ps1 -Database sofra_test` | Passed | 0 | `backup_restore_verification_sofra_test_20261120T025647Z.txt`. |
| Dev migration preflight | `.\Invoke-SofraDevMigration.ps1 -ConfirmDev ...` | Passed | 0 | `sofra_dev_migration_20261120T025107Z.txt`. |
| Dev migration apply | `.\Invoke-SofraDevMigration.ps1 -ConfirmDev -Apply ...` | Passed | 0 | `sofra_dev_migration_20261120T025115Z.txt`. |

Status distinctions:

- **Passed:** every database infrastructure gate above.
- **Failed:** none.
- **Skipped:** none.
- **Blocked:** none.
- **Not applicable:** GUI clients were version-verified only; no saved connection profiles or screenshots were created. Full PG19 validation is intentionally out of scope while pgvector lacks stable PG19 support.

The 621 pytest warnings are dependency deprecation warnings from `deepeval`/`langsmith`/`pytest-asyncio`; they did not cause failures or skips.

---

## 8. Restart persistence

`Restart-Database.ps1` used `docker compose restart` only — no `down`, no `-v`, no prune, no volume deletion. Before and after were identical for:

- Container ID `1a1567e2f66ade501ea69ed62bbf98e89db4bf7a28a95d682b39db5283d4f31a`
- Volume `sofra_infra_pgdata`
- Host port `127.0.0.1:55620`
- Server version `18.7 (Debian 18.7-1.pgdg13+5)`
- All non-system table counts in both databases
- Both Alembic revisions `d20261120pyld`
- Host TCP check `True`, health `healthy`

Evidence: `restart_persistence_20261120T025607Z.txt`.

---

## 9. Ruff and code quality

Full backend command:

```powershell
python -m ruff check . --output-format concise
```

Result: 40 findings remain, exit code 1. Evidence: `ruff_final_20261120T025522Z.txt`.

Of the original 43 findings:

- **Fixed (3, database-related):** `backend/tests/test_dev_provisioning.py` lines 64, 79, and 205, all `E501` line-length issues. These were wrapped without behavior changes.
- **Remaining (40, out of scope):** pre-existing findings in files not part of the database infrastructure implementation:
  - `backend/app/api/routes/admin.py` — 2
  - `backend/app/scripts/create_test_customer.py` — 1
  - `backend/evals/customer_simulation/` (`customer.py`, `evaluation.py`, `judge.py`, `reference_model.py`, `scenarios.py`) — 31
  - `backend/scripts/simulate_customers.py` — 6

Scoped database check:

```powershell
python -m ruff check <database test files> <connectivity helper>
```

Result: `All checks passed!`, exit code 0. Evidence: `ruff_scoped_20261120T025802Z.txt`.

No unrelated backend refactoring was performed.

---

## 10. Application readiness and connectivity

Verified:

- SQLAlchemy-compatible `postgresql+psycopg` URLs are constructed in-process only.
- `backend/.env` was not modified.
- Development backend role `sofra_app_dev` connects to `sofra_dev`.
- Test role `sofra_app_test` connects to `sofra_test`.
- Migration role `sofra_migrations` connects to both live databases.
- Monitor role `sofra_monitor` connects to both live databases with read-only statistics access.
- Administrator role `sofra_admin` connects to `postgres` for administrative operations only.
- Cross-database application connections are refused.
- PostGIS geometry columns, pgvector integration, search extensions, append-only triggers, and required indexes are present.
- Test writes route exclusively to `sofra_test`; `sofra_dev` counts were unchanged by the test suite.

Evidence: `application_connectivity_20261120T025745Z.txt`, `database_tests_20261120T025541Z.txt`, `schema_verification_20261120T025357Z.txt`.

---

## 11. Security and ownership record

- All generated credentials remain in ignored `secrets/*.txt` files or the current process environment. No secret value appears in logs, artifacts, reports, screenshots, or Git.
- One admin credential that was transiently echoed during earlier diagnostics was rotated; all role secrets were regenerated. No value is recorded anywhere.
- No `wsl --unregister`, WSL reset, Docker/volume prune, `docker compose down -v`, volume deletion/overwrite, database overwrite, or destructive cleanup was performed.
- No `git add`, `commit`, `push`, `reset`, `clean`, `stash`, `merge`, or `cherry-pick` was performed. All work remains uncommitted/untracked.
- The AI Assistant worktree at `C:\dev\SOFRA-ai-assistant` was read-only for this task; no file there was edited, created, deleted, staged, or committed.
- Freebuff processes and workspace were not modified. Its visible `psql` process targets a separate default-port PostgreSQL instance, not `55620`.
- AI Assistant PostgreSQL processes use ports `55600` and `55601`; no connection to the isolated `55620` stack was found.

Full audit: `docs/database-infrastructure/SAFETY_AUDIT_ARTIFACT.md`.

---

## 12. Unresolved issues and known limitations

- Full backend Ruff still reports 40 pre-existing findings outside the database scope; locations are listed in section 9.
- PostgreSQL 19 is deferred pending verified stable pgvector and other critical extension support.
- `pgaudit`, `hypopg`, and `pg_partman` remain deferred because no current application requirement exists.
- Logical backups do not include roles, tablespaces, or server-level configuration; those are defined by `initdb/10-provision.sh` and `docker-compose.yml`.
- GUI clients were installed and version-verified only; no saved connection profiles or screenshots were created.
- No database cleanup was performed. All restore-verification databases are retained by design.

None of these blocks database infrastructure acceptance.

---

## 13. Final GO/NO-GO

**GO.** Both `sofra_dev` and `sofra_test` are migrated to `d20261120pyld`, data and isolation are preserved, extensions and privileges pass, final-state backup/restore passed for both databases, all database tests passed, application connectivity passed, restart persistence passed, and Freebuff/AI Assistant work was not modified.

### Documentation index

- `infrastructure/database/DATABASE_INFRASTRUCTURE.md`
- `infrastructure/database/DATABASE_SETUP.md`
- `infrastructure/database/DATABASE_OPERATIONS.md`
- `infrastructure/database/DATABASE_BACKUP_RESTORE.md`
- `infrastructure/database/docs/VERSION_INVENTORY.md`
- `docs/database-infrastructure/SOFRA_DEV_MIGRATION_REPORT.md`
- `docs/database-infrastructure/SOFRA_TEST_VERIFICATION_REPORT.md`
- `docs/database-infrastructure/SAFETY_AUDIT_ARTIFACT.md`
- `infrastructure/database/artifacts/` — authoritative verification evidence
