# Database setup procedure

Run these steps from an elevated PowerShell session. They are non-destructive to
existing WSL distributions, Docker volumes, git worktrees, and unrelated files.

## 1. Verify prerequisites

```powershell
wsl --status
wsl --list --verbose
```

Expected: WSL2 is installed and the existing `rancher-desktop` and
`rancher-desktop-data` distributions are present. Do **not** unregister or reset
them.

Verify that the backend virtual environment exists:

```powershell
Test-Path C:\dev\SOFRA\backend\.venv\Scripts\python.exe
```

## 2. Upgrade Rancher Desktop in place

The installer used is the official stable MSI for Rancher Desktop 1.25.0. It was
downloaded to the operator temp directory and verified against the official
SHA512 checksum before installation.

Back up settings first (the app may be running):

```powershell
$rdctl = 'C:\Program Files\Rancher Desktop\resources\resources\win32\bin\rdctl.exe'
& $rdctl list-settings | Set-Content C:\Users\ahmad\.sofra\database\rancher-settings-before.json -Encoding UTF8
```

Install the MSI without factory reset and without restarting the machine:

```powershell
$msi = 'C:\Users\ahmad\AppData\Local\Temp\opencode\sofra-installers\Rancher.Desktop.Setup.1.25.0.msi'
Start-Process -FilePath msiexec.exe -ArgumentList '/i', "`"$msi`"", '/qn', '/norestart' -Verb RunAs -Wait
```

After it starts, explicitly apply the required runtime settings:

```powershell
& $rdctl set --container-engine.name moby --kubernetes.enabled=false
```

Confirm:

```powershell
& $rdctl list-settings | Select-String -Pattern 'containerEngine|name|kubernetes|enabled'
```

Expected: `containerEngine.name = moby`, `kubernetes.enabled = false`.
WSL2 remains the Windows backend; no distro is deleted or recreated.

## 3. Generate secrets and the local env file

```powershell
cd C:\dev\SOFRA\infrastructure\database\scripts
.\New-DatabaseSecrets.ps1
```

This creates five secret files under `..\secrets\` and copies `.env.example` to
`.env` if `.env` does not already exist. Never print or commit the generated
values. Existing secret files are preserved unless `-Force` is supplied.

## 4. Build and start the isolated database stack

```powershell
.\Start-Database.ps1 -Build
```

This builds the pinned image, creates the `sofra_infra_pgdata` named volume on
first run, and waits for the container health check. Later starts should omit
`-Build`:

```powershell
.\Start-Database.ps1
```

## 5. Verify infrastructure health

```powershell
.\Invoke-DatabaseHealthCheck.ps1
.\Invoke-AlembicValidation.ps1
.\Invoke-ExtensionVerification.ps1
```

The checks verify PostgreSQL 18.7, both mandatory databases, all required
extensions, one Alembic head, non-superuser roles, and `pg_cron` only in
`postgres` with no jobs.

## 6. Apply migrations safely

Both live databases are now migrated to `d20261120pyld`:

```powershell
.\Invoke-Migrations.ps1 -Target sofra_test
.\Invoke-Migrations.ps1 -Target sofra_dev -ConfirmDev
```

Each run first checks that Alembic has exactly one head, renders an offline SQL
artifact under `..\artifacts\` for review, then applies migrations online. The
backend's `backend/.env` is never modified; connection values are passed only
through the current process environment.

For a guarded, evidence-producing dev migration and recovery path, use
`Invoke-SofraDevMigration.ps1` with a verified backup artifact. The migration
completed on 2026-11-20; see
`docs/database-infrastructure/SOFRA_DEV_MIGRATION_REPORT.md`.

## 7. Install optional GUI clients

Stable installers may be obtained from official sites:

- pgAdmin 4 v9.19
- DBeaver Community 26.2.5

Connect to `127.0.0.1:55620` using credentials read from the generated secret
files. Do not save passwords in repository files, screenshots, or shared
reports. Port 55432 is inside a Windows/WSL excluded TCP range on this host and
cannot be bound by Rancher Desktop's host forwarder.

## 8. Run the database test suite

```powershell
.\Run-DatabaseTests.ps1
```

The script snapshots every non-system table in development before and after the
test run and fails if anything changes. `sofra_dev` is now migrated at head with
schema seeds only and no business catalog rows; the final run reported
`80 passed, 621 warnings` and `DEV_ISOLATION_OK`.

## 9. Record final verification evidence

```powershell
.\Invoke-SchemaVerification.ps1
.\Invoke-ApplicationConnectivity.ps1
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_dev
.\Invoke-BackupRestoreVerification.ps1 -Database sofra_test
.\Invoke-RestartPersistenceCheck.ps1
```

These scripts write timestamped artifacts under `..\artifacts\`. The
backup/restore workflow leaves its new isolated target database in place for
inspection; it does not drop databases.

The consolidated command/exit-code index is
`..\artifacts\final_validation_summary.txt`. The final GO/NO-GO report is
`docs/database-infrastructure/FINAL_DATABASE_INFRASTRUCTURE_REPORT.md`.
