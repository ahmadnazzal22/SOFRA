# `sofra_test` verification report

**Date:** 2026-11-20  
**Result:** PASSED  
**Database:** `sofra_test`  
**Alembic revision:** `d20261120pyld`

## State verified

`sofra_test` is migrated to the single Alembic head and contains the approved non-production catalog seed data. It remains independently accessible from `sofra_dev`.

| Item | Count / value |
| --- | ---: |
| Public tables | 50 |
| Public constraints | 661 |
| Public indexes | 133 |
| Non-internal triggers | 9 |
| `public.spatial_ref_sys` rows | 8,500 |
| Brands / stores / branches | 22 / 22 / 22 |
| Items / branch items | 1,152 / 1,152 |
| Branch opening hours | 154 |
| Source restaurants / source catalog items | 22 / 1,152 |
| Source SHA256 | `e30c934904166812c6d96718885b24e0ecee3dcb60012bc5d8694050f007410b` |

## Verification evidence

| Gate | Artifact | Result |
| --- | --- | --- |
| Schema, privileges, seed data | `schema_verification_20261120T025357Z.txt` | PASSED, failures=0 |
| Extension functionality | `extension_verification_20261120T025357Z.txt` | PASSED |
| Application connectivity | `application_connectivity_20261120T025745Z.txt` | PASSED, failures=0 |
| Full database suite | `database_tests_20261120T025541Z.txt` | 80 passed |
| Restart persistence | `restart_persistence_20261120T025607Z.txt` | PASSED, failures=0 |
| Final backup/restore | `backup_restore_verification_sofra_test_20261120T025647Z.txt` | PASSED, failures=0 |

## Final backup and isolated restore

| Item | Value |
| --- | --- |
| Backup | `sofra_test_20261120T025651Z.dump` |
| Bytes | 636,347 |
| SHA256 | `766C7BE42221892B0C40C010B4C634D3755CBD5846040744696F43CF1663F5C5` |
| TOC entries | 429 |
| Fresh restore target | `sofra_restore_verify_sofra_test_20261120T025647Z` |
| Restored revision | `d20261120pyld` |
| Result | PASSED |

The verification confirmed the restored schema/data snapshot matched the source and that neither live database was overwritten. Earlier verification targets and backups were retained.

## Isolation

- `sofra_app_test` connects to `sofra_test` and cannot connect to `sofra_dev`.
- `sofra_app_dev` connects to `sofra_dev` and cannot connect to `sofra_test`.
- The test suite routed all writes to `sofra_test`; the `sofra_dev` snapshot was unchanged before and after the run.
- Both databases share the same schema revision and structural counts but have distinct data snapshots.
