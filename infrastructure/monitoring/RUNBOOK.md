# SOFRA operations runbook (Phase 4)

Every alert in `alerts/sofra.rules.yml` has a section below. The section anchor
is the value of the alert's `runbook` label, so `alertname: SOFRAApiDown`
resolves to `#sofraapidown`.

Nothing in this folder needs a paid account. Notification delivery is the only
part that requires an owner decision; see "Notification channel" at the end.

## How the signals are produced

| Metric | Source | Meaning |
| --- | --- | --- |
| `up{job="sofra-api"}` | Prometheus scrape | 1 when `GET /metrics` answered |
| `sofra_http_requests_total` | `backend/app/core/metrics.py` | requests by `method`, route template, `status_code` |
| `sofra_http_request_duration_seconds` | same | latency histogram by route |
| `sofra_ready` | `backend/app/main.py` `/ready` | 1 = database reachable, 0 = not |
| `sofra_backup_last_success_timestamp_seconds` | `backend/scripts/backup_database.py` | last verified backup completion |
| `sofra_backup_last_failure_timestamp_seconds` | same | last failed attempt |
| `sofra_backup_last_bytes`, `sofra_backup_last_duration_seconds` | same | archive size and wall time |

Backup metrics are written to the textfile collector directory configured by
`SOFRA_BACKUP_METRICS_DIR`. When that same directory is visible to the API, the
values appear on `/metrics` through `app/core/backup_metrics.py`; no separate
exporter is required.

## Test the rules without notifying anyone

```powershell
# Offline structural check: every alert has severity, for, expr, a runbook
# anchor and a promtool test case.
cd C:\dev\SOFRA
backend\.venv\Scripts\python.exe infrastructure\monitoring\verify_alert_rules.py

# Prometheus's own parser and unit-test runner (when promtool is installed).
promtool check rules infrastructure/monitoring/alerts/sofra.rules.yml
promtool test rules infrastructure/monitoring/tests/sofra.rules.test.yml
```

`verify_alert_rules.py` runs both `promtool` commands automatically when the
binary is on `PATH` and skips them (saying so) otherwise. Any Prometheus release
bundle provides `promtool`; version 3.1.0 was used for the Phase 4 evidence:

```powershell
curl -L -o prom.zip https://github.com/prometheus/prometheus/releases/download/v3.1.0/prometheus-3.1.0.windows-amd64.zip
```

No Prometheus server and no account are needed for the unit tests.

`tests/sofra.rules.test.yml` feeds synthetic series through the real expressions
and asserts both firing and silent cases. No Alertmanager is started, so no
message can leave the machine.

To see the rules live, run Prometheus locally with
`prometheus --config.file=infrastructure/monitoring/prometheus.yml`. Alerts then
appear on Prometheus's own `/alerts` page. Alertmanager
(`alertmanager.example.yml`) ships with a no-op receiver, so it records alerts
without delivering them until a receiver is added.

---

## SOFRAApiDown

**Severity:** critical · **Condition:** `up{job="sofra-api"} == 0` for 2m.

1. `curl http://localhost:8000/health` from the host. No answer means the
   process is gone; a slow answer means it is alive but overloaded.
2. Check the API log for a startup failure. Since Phase 4 the process validates
   its security configuration at startup and refuses to serve in production
   when a required secret is missing (`SecurityConfigurationError`, names only).
3. Check `docker ps` for the database and API containers; a stopped database
   does not stop the API, so `up == 0` points at the API process itself.
4. Restart the API with the normal service command. Do not delete volumes.

## SOFRAApiErrorRateHigh

**Severity:** critical · **Condition:** 5xx ratio above 5% for 10m.

1. Find the failing route:
   `topk(5, sum by (route, status_code) (rate(sofra_http_requests_total{status_code=~"5.."}[5m])))`.
2. If the failures are on `/ready`, follow **SOFRADatabaseNotReady** instead.
3. If they follow a deployment, roll back that deployment (owner-approved
   procedure); keep the previous image.
4. If they come from a single provider (PayTabs, OTP, maps), confirm the
   provider's status and disable the optional integration flag rather than
   editing code. Missing provider keys already surface as configuration
   warnings, not crashes.
5. Capture one failing request id (`X-Request-ID`) and the matching log line
   before restarting anything. Logs are redacted, so they are safe to share.

## SOFRAApiLatencyP95High

**Severity:** warning · **Condition:** p95 above 1.5s for 10m.

1. Break latency down by route:
   `histogram_quantile(0.95, sum by (route, le) (rate(sofra_http_request_duration_seconds_bucket[5m])))`.
2. Check database load and connection-pool saturation; a slow `SELECT` on orders
   is the usual cause.
3. Check whether a provider call (assistant model, OTP, payment) is inside the
   request path.
4. Do not raise the threshold without evidence; the 1.5s target matches the
   customer-facing budget in the Phase 4 report.

## SOFRADatabaseNotReady

**Severity:** critical · **Condition:** `sofra_ready == 0` for 3m.

1. `curl http://localhost:8000/ready` returns `{"status":"not_ready"}` with a
   503. The response deliberately omits the driver message; read the API log
   for the warning that accompanies it.
2. Confirm PostgreSQL is running and accepting connections:
   `docker exec <db-container> pg_isready`.
3. Verify `DATABASE_URL` still points at the intended host and database. A
   rotated password without a restart produces exactly this alert.
4. Confirm disk space on the database volume; a full disk rejects new
   connections.
5. Do not restore a backup to fix connectivity. Restores always target a new
   database (see `infrastructure/database/DATABASE_BACKUP_RESTORE.md`).

## SOFRADatabaseReadinessFlapping

**Severity:** warning · **Condition:** readiness changed at least 4 times in 15m.

1. Look for restarts (`docker ps` uptime, process start time in the log).
2. Look for pool exhaustion: repeated connection timeouts usually mean leaked
   sessions.
3. Check for a database failover or a network path that drops idle connections.
4. Treat as a precursor to **SOFRADatabaseNotReady**; fix the cause before it
   becomes an outage.

## SOFRADatabaseReadinessErrors

**Severity:** warning · **Condition:** any 503 from `/ready` in 10m.

1. A single 503 is often a transient connection reset; confirm with the
   `/ready` log line.
2. Repeated 503s: follow **SOFRADatabaseNotReady**.
3. Load balancers remove the instance on 503, so a persistent single-instance
   failure reduces capacity even while the API still answers `/health`.

## SOFRABackupNeverReported

**Severity:** critical · **Condition:** `absent(sofra_backup_last_success_timestamp_seconds)` for 1h.

1. Has the backup ever run? Check the scheduler entry
   (`infrastructure/database/BACKUP_SCHEDULE.md`).
2. Is `SOFRA_BACKUP_METRICS_DIR` set for the backup process and readable by the
   API? The backup writes `sofra-backup-success.prom`; if the file exists but
   the metric is absent, the API is pointed at the wrong directory.
3. Run the backup manually once and confirm the metric appears on
   `/metrics` before closing the alert.

## SOFRABackupStale

**Severity:** critical · **Condition:** last success older than 26h for 30m.

1. Read the scheduler log/history for the last run.
2. Run `python backend/scripts/backup_database.py --output-dir <dir>` manually
   and watch for `pg_dump failed` or a missing `pg_dump` binary.
3. Confirm `DATABASE_URL` credentials still work; a rotated password is the most
   common cause of silent nightly failures.
4. Verify the new archive:
   `python backend/scripts/backup_retention.py --dir <dir> --verify`.
5. A stale backup is an availability risk, not an outage: keep serving, fix the
   job, and record the gap in the incident notes.

## SOFRABackupFailed

**Severity:** critical · **Condition:** last failure timestamp newer than last success.

1. Read the failure from the job log; the script exits non-zero and deletes its
   partial `.dump`, so an incomplete archive is never left behind.
2. Common causes: `pg_dump` not on PATH, database unreachable, disk full,
   permission denied on the output directory.
3. Fix the cause, re-run the backup, then
   `python backend/scripts/backup_retention.py --dir <dir> --verify`.
4. Only close after a success timestamp newer than the failure timestamp is
   visible in Prometheus.

## SOFRABackupArchiveTooSmall

**Severity:** warning · **Condition:** last archive below 1 MiB.

1. `python backend/scripts/backup_retention.py --dir <dir> --verify` — a
   checksum mismatch means the file must be discarded, not restored.
2. An unexpectedly small but valid dump usually means the wrong database or an
   empty schema was backed up.
3. Confirm with `pg_restore -l <file> | wc -l` (a healthy SOFRA schema has
   hundreds of TOC entries).

---

## Backup schedule and retention

- Schedule examples (Windows Task Scheduler and cron) live in
  `infrastructure/database/BACKUP_SCHEDULE.md`.
- Retention is enforced by `backend/scripts/backup_retention.py`:
  `--retention-days` (default `BACKUP_RETENTION_DAYS` or 14) and `--min-keep`
  (default `BACKUP_MIN_KEEP` or 7). It is a dry run unless `--apply` is passed,
  and it never deletes an archive that fails verification or that belongs to the
  newest `min_keep` backups.
- Restore procedure: `infrastructure/database/DATABASE_BACKUP_RESTORE.md`.
  Restores always create or target a separate database; never restore over a
  live one.

## Notification channel (owner action)

The rules and the local evaluation path are complete. Delivering alerts to a
human needs a channel chosen by the owner (Slack workspace, email relay, SMS
gateway) and, for hosted services, an account and API key. Until then:

- alerts are visible in Prometheus `/alerts` and in Alertmanager's UI;
- `alertmanager.example.yml` keeps a no-op receiver so nothing is sent;
- add the receiver URL through an environment variable or secret file, never in
  the repository.
