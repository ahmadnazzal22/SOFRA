# `sofra_dev` migration report

**Date:** 2026-11-20  
**Result:** PASSED  
**Target:** exactly `sofra_dev`  
**From:** no Alembic version (unmigrated; only `public.spatial_ref_sys`)  
**To:** `d20261120pyld`

## Authorization and guards

The migration was performed after explicit user authorization. `Invoke-SofraDevMigration.ps1` required `-ConfirmDev`, validated a successful pre-migration backup/restore artifact, re-hashed the backup file, asserted the target database was `sofra_dev`, and recorded Git branch/HEAD for evidence.

## Pre-migration backup and test restore

| Item | Value |
| --- | --- |
| Artifact | `infrastructure/database/artifacts/backup_restore_verification_sofra_dev_20261120T024858Z.txt` |
| Backup | `sofra_dev_20261120T024900Z.dump` |
| Bytes | 6,336 |
| SHA256 | `02662F2B8835E41E9BF8F9BCE332EDC1EF9B111A78F281031DA7F9022220B78A` |
| TOC entries | 36 |
| Format | Custom `pg_dump`; `pg_restore -l` succeeded |
| Fresh restore target | `sofra_restore_verify_sofra_dev_20261120T024858Z` |
| Result | PASSED, failures=0 |

The restored copy reproduced the pre-migration state: `public.spatial_ref_sys=8500`, revision `NONE`. No existing database was overwritten.

## Migration safety review

All 12 Alembic upgrade files were reviewed before apply:

- Additive-only upgrade paths.
- No `DELETE`, `TRUNCATE`, `UPDATE`, `DROP TABLE`, or `DROP COLUMN`.
- Two constraint replacements are schema-only and guarded.
- `public.spatial_ref_sys` is not referenced by any migration.
- Online data-safety guards remain active; offline SQL is a review artifact only.

## Evidence

| Phase | Artifact | Result |
| --- | --- | --- |
| Preflight | `sofra_dev_migration_20261120T025107Z.txt` | PASSED, failures=0 |
| Apply | `sofra_dev_migration_20261120T025115Z.txt` | PASSED, failures=0 |

## Data verification

| Check | Before | After |
| --- | --- | --- |
| Alembic revision | `NONE` | `d20261120pyld` |
| `public.spatial_ref_sys` | 8,500 rows | 8,500 rows |
| Public tables | 1 | 50 |
| Public constraints | n/a | 661 |
| Public indexes | n/a | 133 |
| Non-internal triggers | n/a | 9 |
| Mandatory extensions | 7 | 7 |
| Business catalog rows | 0 | 0 |
| `sofra_test` during migration | seeded | unchanged |

Schema seeds after migration: `permissions=14`, `loyalty_tiers=4`, `loyalty_program_settings=1`. All business tables remain empty.

## Post-migration verification

- `alembic current` / revision table: `d20261120pyld`, one row.
- Both databases at `d20261120pyld`.
- `sofra_dev` and `sofra_test` snapshots are distinct.
- Final `sofra_dev` backup/restore PASSED: `backup_restore_verification_sofra_dev_20261120T025627Z.txt`.
- Full relevant database suite PASSED: `database_tests_20261120T025541Z.txt`.
- Restart persistence PASSED: `restart_persistence_20261120T025607Z.txt`.

## Rollback position

No downgrade was applied. A downgrade is not recommended because the upgrade chain is additive and seeded rows may have been added by later application activity. The retained pre-migration restore target and backup provide the recovery path if a rollback were ever explicitly approved. No database was dropped or overwritten during verification.
