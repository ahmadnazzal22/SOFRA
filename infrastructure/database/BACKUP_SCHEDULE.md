# Backup schedule, retention and verification

Phase 4 completes the operational side of backups: a schedule you can install,
a retention policy that is enforced by a script, verification against the
manifest, and monitoring that alerts before anyone notices a missing backup.

Nothing on this page has been installed on a production host. Creating the
schedule is an owner action (see the end of the document); the commands and the
retention tool are ready and tested.

## Components

| Piece | Path | What it does |
| --- | --- | --- |
| Backup | `backend/scripts/backup_database.py` | `pg_dump --format=custom` into `<dir>/sofra-<UTC>.dump` plus `.manifest.json` with size and SHA256 |
| Verify + retention | `backend/scripts/backup_retention.py` | `--verify` checks every archive; a dry-run retention plan unless `--apply` |
| Restore | `backend/scripts/restore_database.py`, `infrastructure/database/scripts/Restore-Database.ps1` | restores into a *new* database |
| Restore history | `infrastructure/database/DATABASE_BACKUP_RESTORE.md` | proven restore drill and evidence |
| Alerting | `infrastructure/monitoring/alerts/sofra.rules.yml` | `SOFRABackupStale`, `SOFRABackupFailed`, `SOFRABackupNeverReported`, `SOFRABackupArchiveTooSmall` |

## Schedule

### Linux / cron (daily 02:30, then retention)

```cron
# /etc/cron.d/sofra-backup
SHELL=/bin/bash
DATABASE_URL=postgresql://...            # from the host secret store
SOFRA_BACKUP_METRICS_DIR=/var/lib/sofra/backup-metrics
BACKUP_RETENTION_DAYS=14
BACKUP_MIN_KEEP=7

30 2 * * *  cd /opt/sofra && /opt/sofra/backend/.venv/bin/python backend/scripts/backup_database.py --output-dir /var/backups/sofra --metrics-dir "$SOFRA_BACKUP_METRICS_DIR" >> /var/log/sofra/backup.log 2>&1
15 3 * * *  cd /opt/sofra && /opt/sofra/backend/.venv/bin/python backend/scripts/backup_retention.py --dir /var/backups/sofra --apply >> /var/log/sofra/retention.log 2>&1
```

### Windows Task Scheduler (daily 02:30)

```powershell
$action  = New-ScheduledTaskAction -Execute 'C:\dev\SOFRA\backend\.venv\Scripts\python.exe' `
  -Argument 'backend\scripts\backup_database.py --output-dir C:\backups\sofra --metrics-dir C:\backups\sofra\metrics' `
  -WorkingDirectory 'C:\dev\SOFRA'
$trigger = New-ScheduledTaskTrigger -Daily -At 2:30am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd
Register-ScheduledTask -TaskName 'SOFRA Backup' -Action $action -Trigger $trigger -Settings $settings
```

Add a second task at 03:15 running
`backend\scripts\backup_retention.py --dir C:\backups\sofra --apply`.

`DATABASE_URL` must be available to the scheduled process (machine-level
environment variable or a wrapper that loads the deployment env file). Never put
the value in the task argument: task definitions are world-readable.

## Retention policy

| Setting | Default | Meaning |
| --- | --- | --- |
| `BACKUP_RETENTION_DAYS` / `--retention-days` | `14` | Archives older than this are candidates for deletion |
| `BACKUP_MIN_KEEP` / `--min-keep` | `7` | The newest N archives are never deleted, whatever the date |
| `--apply` | off | Without it the script prints the plan and deletes nothing |

Safety rules enforced by `backup_retention.py`:

- only files matching `sofra-*.dump` directly inside the directory are considered;
- symlinks and directories are ignored;
- an archive whose manifest is missing, or whose size/SHA256 does not match, is
  **kept** and reported as skipped;
- the manifest is deleted together with its archive;
- `min_keep` always wins, so a zero-day window still keeps the newest N.

## Verify a set of backups

```powershell
backend\.venv\Scripts\python.exe backend\scripts\backup_retention.py --dir C:\backups\sofra --verify
backend\.venv\Scripts\python.exe backend\scripts\backup_retention.py --dir C:\backups\sofra --verify --json
```

Exit code is `1` if any archive fails verification, which makes it usable as a
scheduled check. A failed archive must not be restored; re-run the backup.

## Monitoring wiring

`backup_database.py` writes two Prometheus text files into `--metrics-dir`:

- `sofra-backup-success.prom` → `sofra_backup_last_success_timestamp_seconds`,
  `sofra_backup_last_bytes`, `sofra_backup_last_duration_seconds`
- `sofra-backup-failure.prom` → `sofra_backup_last_failure_timestamp_seconds`

Point the API at that directory with `SOFRA_BACKUP_METRICS_DIR`; it exposes the
values on `/metrics` through `backend/app/core/backup_metrics.py`, so the four
backup alerts work without any extra exporter or account. A failure never
overwrites the last success file, so "stale" and "failed" stay distinguishable.

## Local drill (safe, isolated)

The retention logic is covered by tests that never touch PostgreSQL:

```powershell
cd C:\dev\SOFRA\backend
$env:SOFRA_TESTING=1
.\.venv\Scripts\python.exe -m pytest tests\test_phase4_backup_retention.py tests\test_phase4_backup_metrics.py -q
```

They create synthetic archives and manifests in a temporary directory, verify
tampering detection, prove the dry run deletes nothing, and prove an expired but
unverifiable archive is kept.

For a manual drill on a scratch directory that contains **no** real database
files, run the CLI against any folder of copies: `--verify` first, then the
default dry run, then `--apply` only on that scratch folder.

## Restore

Restores are unchanged from Phase 3 and were already proven: a custom-format
dump was restored into a fresh `sofra_restore` database and the branch count
matched (22/22). The procedure and the evidence table live in
`infrastructure/database/DATABASE_BACKUP_RESTORE.md`. This phase did not repeat
the restore drill, because the previous one is valid and re-running it against
live databases is exactly the risk the task excludes.

Emergency order of operations:

1. Stop writes (put the API in maintenance / stop the service, not the volume).
2. Identify the newest archive that passes `--verify`.
3. Restore **into a new database**, never over the live one.
4. Point `DATABASE_URL` at the restored database, start the API, check `/ready`.
5. Keep the old database untouched until the owner confirms the data.

## Owner action required

Installing a schedule on a production or shared host, choosing off-site storage
and its credentials, and running a restore drill against production data are
owner decisions. Everything above is prepared and locally tested; no scheduler
entry, cron file or environment variable was created on any host.
