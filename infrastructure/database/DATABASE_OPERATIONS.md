# Database operations

All commands are run from `C:\dev\SOFRA\infrastructure\database\scripts`.

## Runtime lifecycle

```powershell
# Restart without rebuilding the image or removing data
.\Restart-Database.ps1

# Stop without removing containers, volumes, or data
.\Stop-Database.ps1

# Start again (the named volume is reused)
.\Start-Database.ps1
```

`Stop-Database.ps1` does not delete the container or `sofra_infra_pgdata`. A
restart is therefore safe and preserves all databases.

Use `-Build` with `Start-Database.ps1` only when the Dockerfile or build inputs
change. Rebuilding the image does not delete the data volume.

## Health, Alembic, and extensions

```powershell
.\Invoke-DatabaseHealthCheck.ps1
.\Invoke-AlembicValidation.ps1
.\Invoke-ExtensionVerification.ps1
```

Expected: PostgreSQL 18.7, one Alembic head `d20261120pyld`, seven mandatory
extensions in each live database, and `pg_cron` only in `postgres` with no jobs.

## Migrations

Both live databases are now at `d20261120pyld`. Standard migration commands:

```powershell
.\Invoke-Migrations.ps1 -Target sofra_test
.\Invoke-Migrations.ps1 -Target sofra_dev -ConfirmDev
```

Important behavior:

- Exactly one Alembic head is required.
- Offline SQL is rendered to `..\artifacts\offline_<target>_head.sql` before the
  online upgrade.
- Online data-safety guards refuse destructive downgrades when business data
  exists. Offline SQL cannot perform those checks.
- `delivery_fuel_prices` and `loyalty_ledger_entries` are append-only, including
  TRUNCATE protection.
- Shared permission rows are intentionally left in place on downgrade because
  ownership cannot be inferred safely.

For a guarded, evidence-producing dev migration, use:

```powershell
.\Invoke-SofraDevMigration.ps1 -ConfirmDev -BackupVerificationArtifact <backup-artifact>
.\Invoke-SofraDevMigration.ps1 -ConfirmDev -Apply -BackupVerificationArtifact <backup-artifact>
```

Do not paste real connection strings into shared terminals or documents.

## Application and test connections

`DatabaseCommon.ps1` sets `DATABASE_URL`, `TEST_DATABASE_URL`,
`MIGRATION_DATABASE_URL`, and administrative URLs in the current PowerShell
process only. It does not edit `backend/.env`.

| Role | Database | Purpose |
| --- | --- | --- |
| `sofra_app_dev` | `sofra_dev` | Development backend connections. |
| `sofra_app_test` | `sofra_test` | Test connections. |
| `sofra_migrations` | both live databases | Alembic migrations. |
| `sofra_monitor` | both live databases | Read-only statistics. |
| `sofra_admin` | `postgres` | Provisioning, backup, restore only. |

Verify all intended connections and cross-database denial with:

```powershell
.\Invoke-ApplicationConnectivity.ps1
```

Evidence is written to `..\artifacts\application_connectivity_*.txt` with no
credential values.

## Tests

```powershell
.\Run-DatabaseTests.ps1
```

The script includes migration, schema, permission, integration, and
infrastructure-health tests. It snapshots every non-system table in `sofra_dev`
before and after the run and fails if anything changes. It also tolerates pytest
dependency warnings on stderr without aborting.

## Verification artifacts

```powershell
.\Invoke-SchemaVerification.ps1
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_dev
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_test
.\Invoke-RestartPersistenceCheck.ps1
```

- Schema verification now validates both `sofra_dev` and `sofra_test` at head.
- Backup/restore verification creates a retained `sofra_restore_verify_*`
  database from a checksummed backup. It never passes `-Force` and never targets
  the live databases for restore.
- Restart persistence uses `docker compose restart` only and compares container
  identity, volume, port, server version, revisions, and all table counts.

The complete command/exit-code index is in
`..\artifacts\final_validation_summary.txt`.

## Static checks

```powershell
python -m ruff check tests/test_dev_provisioning.py tests/test_audit_append_only.py tests/test_orders_integration.py ..\infrastructure\database\tests\check_connectivity.py
```

Result: `All checks passed!`

A full backend `python -m ruff check .` still reports 40 pre-existing findings
outside the database scope. The original 43 included three `E501` issues in
`tests/test_dev_provisioning.py`; those database-related findings were fixed.
Remaining locations and counts are in
`docs/database-infrastructure/FINAL_DATABASE_INFRASTRUCTURE_REPORT.md`.

## Privilege review

Run inside the container:

```sql
SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolcanlogin
FROM pg_roles
WHERE rolname LIKE 'sofra_%'
ORDER BY rolname;
```

Expected: only `sofra_admin` is a superuser. Application, migration, and monitor
roles are not. `sofra_monitor` intentionally has no business-table SELECT grant;
its read-only scope is `pg_stat_statements` and `public.spatial_ref_sys`.

## Port and volume

- Host port: `127.0.0.1:55620` (55432 is inside a Windows/WSL excluded range;
  55600 is occupied by an unrelated temporary PostgreSQL instance)
- Volume: `sofra_infra_pgdata`
- Compose project: `sofra-database-infra`

Do not repurpose this port or volume for the legacy `backend/docker-compose.db.yml`
stack.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `docker CLI not found` | Start Rancher Desktop and wait for the Moby engine to finish starting. |
| Health check times out | Inspect `docker compose --file ..\docker-compose.yml logs db`. |
| Port already in use | Check `netsh interface ipv4 show excludedportrange protocol=tcp` and `netstat -ano | findstr 55620`. Do not silently repurpose the volume or another project's port. |
| Migration refuses target | Confirm `SOFRA_MIGRATION_DATABASE` matches `DATABASE_URL`; dev also requires explicit confirmation. |
| Offline SQL contains `NULL` seeds | Re-run the offline render after confirming the migration fix is present. |
| Cross-database connection refused | Expected for app roles; each app role only has CONNECT on its own database. |
| Monitor cannot read business tables | Expected; monitoring is limited to statistics and `spatial_ref_sys`. |
