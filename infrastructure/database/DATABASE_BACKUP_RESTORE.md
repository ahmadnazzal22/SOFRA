# Backup and restore

Backups are written to `C:\Users\ahmad\.sofra\database\backups` by default,
outside the live PostgreSQL data directory. The host directory is mounted into
the container at `/backups`.

## Backup

```powershell
cd C:\dev\SOFRA\infrastructure\database\scripts

# Both databases (recommended)
.\Backup-Database.ps1

# One database
.\Backup-Database.ps1 -Database sofra_dev
.\Backup-Database.ps1 -Database sofra_test
```

Each backup produces:

- `<database>_<UTC timestamp>.dump` — custom-format `pg_dump`
- `<same name>.sha256` — SHA256 checksum file

The script verifies that the host file exists and is non-empty before reporting
success. No password appears in the command line; `pg_dump` runs inside the
container with local socket authentication.

## Verify a backup

```powershell
$file = 'C:\Users\ahmad\.sofra\database\backups\sofra_test_<timestamp>.dump'
Get-FileHash -LiteralPath $file -Algorithm SHA256
Get-Content -LiteralPath "$file.sha256"
```

The two hashes must match. `pg_restore -l` is also used by the automated
verifier to prove the archive is a readable custom-format dump.

## Restore to a fresh database (standard workflow)

Restoring over a live database is destructive. The standard workflow creates a
new database instead:

```powershell
.\Restore-Database.ps1 -BackupFile $file -TargetDatabase sofra_test_restore_check
```

The script:

1. validates the target name;
2. verifies the checksum file when present;
3. refuses to replace an existing database unless `-Force` is supplied;
4. creates a fresh database owned by `sofra_migrations`;
5. runs `pg_restore --no-owner --no-privileges`;
6. reports the number of public tables restored.

After validation, inspect the restored database and then use normal operational
procedures to retire it. The script itself never drops databases.

## Automated verification

```powershell
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_dev
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_test
```

Each wrapper:

- backs up the selected live database;
- verifies the SHA256 sidecar;
- validates the custom-format archive with `pg_restore -l`;
- creates a uniquely named `sofra_restore_verify_<database>_<timestamp>` target
  **without** `-Force`;
- compares the full non-system table-count snapshot and Alembic revision of the
  source, target, and both live databases before and after;
- writes an artifact to `..\artifacts\` and retains the verification target.

A silent overwrite of `sofra_dev` or `sofra_test` fails the check. No database is
dropped by this workflow.

## Final-state evidence

| Database | Backup | Bytes | TOC entries | Fresh restore target | Artifact |
| --- | --- | ---: | ---: | --- | --- |
| `sofra_dev` | `sofra_dev_20261120T025630Z.dump` | 197,925 | 429 | `sofra_restore_verify_sofra_dev_20261120T025627Z` | `backup_restore_verification_sofra_dev_20261120T025627Z.txt` |
| `sofra_test` | `sofra_test_20261120T025651Z.dump` | 636,347 | 429 | `sofra_restore_verify_sofra_test_20261120T025647Z` | `backup_restore_verification_sofra_test_20261120T025647Z.txt` |

Pre-migration/pre-final backups and restore targets were also retained:

- `sofra_dev_20261120T024900Z.dump` → `sofra_restore_verify_sofra_dev_20261120T024858Z`
- `sofra_test_20261120T024916Z.dump` → `sofra_restore_verify_sofra_test_20261120T024914Z`
- Earlier retention copy: `sofra_restore_verify_20261120T023628Z`

## Replace an existing database (requires explicit approval)

```powershell
.\Restore-Database.ps1 -BackupFile $file -TargetDatabase <name> -Force
```

`-Force` uses `pg_restore --clean --if-exists` and can replace existing objects.
Use it only with separate, explicit approval and only after a current backup of
the target has been verified. No such replacement was performed in this work.

## Retention

`BACKUP_RETENTION_DAYS=30` is recorded in `.env.example` as an operational
policy. No script in this repository deletes old backups automatically;
retention is an operator decision. Restore-verification databases are also
retained until an operator explicitly authorizes their removal.

## Recovery notes

- `pg_dump -Fc` is a logical backup. It does not include roles, tablespaces, or
  server-level configuration. Those are defined by `initdb/10-provision.sh` and
  `docker-compose.yml`.
- Restore tests should always be performed against a separate target database,
  never a live database.
- After a full volume loss, recreate secrets (if lost), run
  `Start-Database.ps1 -Build` on an empty volume, verify health, then restore
  both logical backups and re-run migrations only if required.
- Retained restore targets can be inspected with the same read-only SQL used by
  `Invoke-SchemaVerification.ps1`, substituting the target database name.
