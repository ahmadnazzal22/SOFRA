# SOFRA Database Infrastructure

This directory contains a self-contained, durable PostgreSQL stack for SOFRA. It
is deliberately isolated from the legacy `backend/docker-compose.db.yml` project,
its volume, and its port.

## Design goals

- **Stable versions only.** PostgreSQL 18.7 baseline with PostGIS 3.7.0,
  pgvector 0.8.7, pg_cron 1.6.8. PostgreSQL 19 is intentionally not adopted
  because pgvector has no verified stable PG19 Docker build yet.
- **Durable runtime.** Rancher Desktop 1.25.0 with the `dockerd` (Moby) engine,
  Docker CLI/Compose compatibility, WSL2 backend, and Kubernetes disabled.
- **Isolated state.** Named volume `sofra_infra_pgdata`, loopback-only port
  `127.0.0.1:55620`, Compose project `sofra-database-infra`. Port 55432 is
  inside a Windows/WSL excluded TCP range on this host, and 55600 is occupied by
  an unrelated temporary PostgreSQL instance, so 55620 is used instead.
- **Separate databases.** `sofra_dev` and `sofra_test` have independent app
  roles. Initial provisioning inserts no business data; `sofra_test` was later
  seeded with the approved non-production catalog, while `sofra_dev` retains
  schema seeds only.
- **Least privilege.** Application and migration roles are non-superusers. The
  superuser (`sofra_admin`) is used only for provisioning, backups, and restores.
- **No secrets in Git.** Passwords are generated into `secrets/*.txt`, which is
  ignored by `.gitignore`. Compose reads them through Docker secrets.

## Components

| File | Purpose |
| --- | --- |
| `Dockerfile` | Pins the PostGIS base image by digest and builds pgvector and pg_cron from official release tags. |
| `docker-compose.yml` | Defines the database service, secrets, volume, health check, and runtime settings. |
| `initdb/10-provision.sh` | One-time provisioning of databases, roles, extensions, and privileges. Runs only on an empty data volume. |
| `scripts/` | Start/stop/restart, health checks, migrations, tests, backups, restores, schema checks, and connectivity checks. |
| `tests/test_database_health.py` | pytest checks for extensions, database identity, roles, and business-data isolation. |
| `tests/check_connectivity.py` | Sanitized TCP connectivity and privilege probe used by `Invoke-ApplicationConnectivity.ps1`. |
| `docs/` | Operational documentation and version rationale. |

## Final database state

| Database | Alembic revision | State |
| --- | --- | --- |
| `sofra_dev` | `d20261120pyld` | Migrated; schema seeds only (`permissions=14`, `loyalty_tiers=4`, `loyalty_program_settings=1`); no business catalog rows. |
| `sofra_test` | `d20261120pyld` | Migrated and seeded with the approved non-production catalog. |
| `postgres` | n/a | Administrative database; `pg_cron` installed; no jobs scheduled. |

All isolated restore-verification databases created during backup testing were
retained. No database was dropped or overwritten.

## Extension layout

In both `sofra_dev` and `sofra_test`:

- `postgis` 3.7.x
- `vector` 0.8.7
- `pg_stat_statements`
- `pg_trgm`
- `unaccent`
- `btree_gin`
- `btree_gist`

`pg_cron` 1.6.x is installed only in the `postgres` database. It is preloaded for
future use, but **no jobs are scheduled** by this infrastructure.

## Roles

| Role | Database access | Purpose |
| --- | --- | --- |
| `sofra_admin` | `postgres` (superuser) | Provisioning, backup, restore. Never used by the backend. |
| `sofra_migrations` | Owner of both databases | Runs Alembic migrations. Non-superuser. |
| `sofra_app_dev` | `sofra_dev` | Backend development connections. Non-superuser. |
| `sofra_app_test` | `sofra_test` | Test connections. Non-superuser. |
| `sofra_monitor` | Both databases | Read-only statistics access. Non-superuser. |

Application roles have `DELETE,INSERT,SELECT,UPDATE` on public tables and no
`TRUNCATE`. `sofra_monitor` has `pg_read_all_stats`, `pg_stat_statements` SELECT,
and `public.spatial_ref_sys` SELECT; it has no business-table write privileges.

## Safety properties

- The legacy Docker Compose project, WSL distributions, volumes, git worktrees,
  and unrelated data are never modified by these scripts.
- No script runs `wsl --unregister`, `docker system prune`, `git clean`, or any
  equivalent destructive command.
- Migration guards require explicit confirmation for `sofra_dev`. Both live
  databases are now at head; reruns are no-ops.
- Restores only create a fresh target by default. Replacing an existing database
  requires an explicit `-Force` and is not part of the standard workflow.
- Migration data-safety guards are active online. Generated offline SQL is a
  review artifact and cannot inspect live data, so those guards are skipped in
  offline mode by design.

## Verification artifacts

The following non-destructive scripts write timestamped evidence to `artifacts\`:

- `Invoke-SchemaVerification.ps1` — validates **both** databases at head: object
  counts, constraints, triggers, indexes, geometry columns, seeds, roles,
  grants, and isolation.
- `Invoke-BackupRestoreVerification.ps1` — parameterized by `-Database
  sofra_dev|sofra_test`; verifies checksum, custom-format TOC, and a fresh
  retained restore target without `-Force`.
- `Invoke-RestartPersistenceCheck.ps1` — controlled `docker compose restart`
  with volume, port, revision, and table-count comparisons.
- `Invoke-ApplicationConnectivity.ps1` — positive role/database connections and
  negative cross-database access checks, with no credential output.

Authoritative final artifacts are listed in
`artifacts/final_validation_summary.txt`. The main reports are:

- `docs/database-infrastructure/FINAL_DATABASE_INFRASTRUCTURE_REPORT.md`
- `docs/database-infrastructure/SOFRA_DEV_MIGRATION_REPORT.md`
- `docs/database-infrastructure/SOFRA_TEST_VERIFICATION_REPORT.md`
- `docs/database-infrastructure/SAFETY_AUDIT_ARTIFACT.md`

## Quick reference

```powershell
cd C:\dev\SOFRA\infrastructure\database\scripts
.\New-DatabaseSecrets.ps1
.\Start-Database.ps1 -Build
.\Invoke-DatabaseHealthCheck.ps1
.\Invoke-AlembicValidation.ps1
.\Invoke-ExtensionVerification.ps1
.\Run-DatabaseTests.ps1
.\Invoke-SchemaVerification.ps1
.\Invoke-ApplicationConnectivity.ps1
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_dev
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_test
.\Invoke-RestartPersistenceCheck.ps1
```

Guarded dev migration (already completed; retained for future controlled use):

```powershell
.\Invoke-SofraDevMigration.ps1 -ConfirmDev -BackupVerificationArtifact <artifact>
.\Invoke-SofraDevMigration.ps1 -ConfirmDev -Apply -BackupVerificationArtifact <artifact>
```

See `DATABASE_SETUP.md`, `DATABASE_OPERATIONS.md`, and
`DATABASE_BACKUP_RESTORE.md` for the full procedures.
