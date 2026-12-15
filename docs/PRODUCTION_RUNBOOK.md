# SOFRA Production Runbook

Operational procedure for deploying, verifying, backing up, restoring, and
rolling back SOFRA. Secrets are injected by the host environment only —
never commit them (see `backend/.env.example` for every variable).

## 1. Prerequisites (owner-provided)

- VPS/host with Docker + Compose v2 and a DNS name for the public origin.
- TLS-terminating reverse proxy (Caddy/Nginx/Traefik) in front of the app;
  the backend port stays loopback-only (see `docker-compose.prod.yml`).
- PostgreSQL 18 + PostGIS reachable from the backend (database service in
  `backend/docker-compose.db.yml` or a managed instance).
- Generated secrets (each independent, >= 32 bytes, never reused):
  `AUTH_JWT_SIGNING_SECRET`, `AUTH_OTP_HMAC_SECRET`,
  `AUTH_MFA_ENCRYPTION_KEY` (URL-safe base64 of 32 random bytes),
  `FINANCE_WEBHOOK_SECRET` / `FINANCE_WEBHOOK_SECRET_PAYTABS` when PayTabs
  IPN is enabled.
- Optional integrations only when approved: PayTabs sandbox/live profile,
  WAHA gateway + session, Firebase service account (`fcm` extra), geocoding
  provider, map tile provider/key for release builds
  (`--dart-define=SOFRA_TILE_PROVIDER=...`).

## 2. Deploy

```bash
# 1. Take a pre-deploy backup (Section 4) and verify its manifest.
# 2. Build images from the verified commit.
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  -f backend/docker-compose.db.yml build
# 3. Apply migrations (single head: check with `alembic heads` first).
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  -f backend/docker-compose.db.yml run --rm backend \
  alembic upgrade head
# 4. Start services (backend waits for the db healthcheck).
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  -f backend/docker-compose.db.yml up -d
# 5. Frontend (production build, port 3102 on the host mapping of your choice):
npm ci && npm run build
SOFRA_BACKEND_URL=http://127.0.0.1:8000 npm run start -- --port 3102
```

Set `SOFRA_ENABLE_HSTS=1` only after HTTPS is verified end-to-end.
Google sign-in is disabled by design unless its three variables are set;
it is not part of the launch configuration.

## 3. Verify after deploy

- `GET /health` on the backend returns `{"status":"ok"}` (image HEALTHCHECK).
- `GET /api/health` on the frontend returns `{"status":"ok"}`.
- CSP response header on `/signin` contains `sha256-` hashes and no
  `'unsafe-inline'` in `script-src` (postbuild injection proof).
- Admin login requires password + TOTP (password alone never creates a
  session); customer/staff/courier logins work with production accounts.
- No real payments/messages during smoke tests: use sandbox/test modes.

## 4. Backup

```bash
DATABASE_URL=postgresql+psycopg://... \
  python backend/scripts/backup_database.py --output-dir /backups --label pre-deploy
python backend/scripts/backup_retention.py --verify /backups/<file>.dump
```

The backup user needs SELECT/LOCK rights on every table (grant them to a
dedicated backup role; the app role may lack rights on audit tables).
Copy dumps off-host; retention is policy-driven (`BACKUP_RETENTION_DAYS`).

## 5. Restore

Restore only into a fresh, empty database (never over a live one without a
change window):

```bash
createdb <fresh-db>
pg_restore --no-owner --no-acl -d postgresql:///<fresh-db> <dump>
```

Then point `DATABASE_URL` at the restored database, run
`alembic current` to confirm the schema version matches the code head,
and restart the backend. The drill was verified against an isolated
ephemeral cluster (see `EVIDENCE/launch-readiness-evidence-2026-12-15.md`).

## 6. Rollback

1. Stop ingress at the proxy (maintenance page) to freeze writes.
2. Redeploy the previous image/commit:
   `git revert <bad-commit>` on a release branch (never force-push), or
   check out the previous verified tag and rebuild images.
3. Database: migrations are forward-only by policy. If the bad release
   changed schema, restore the pre-deploy backup (Section 5) instead of
   running downgrades; verify `alembic current` matches the rolled-back
   code before reopening traffic.
4. Frontend: rebuild from the rolled-back source (`npm ci && npm run build`)
   and restart; sessions survive because cookies/tokens are stateless
   enough (access 120s, refresh rotation) — users may need to sign in again.
5. Re-run Section 3 checks, then reopen the proxy.

## 7. Monitoring and logs

- Prometheus metrics: backend `/metrics` (see `infrastructure/monitoring/`);
  alert rules are validated by `infrastructure/monitoring/verify_alert_rules.py`.
- Backup success/failure is exported via `SOFRA_BACKUP_METRICS_DIR` textfiles.
- Logs: `SOFRA_LOG_LEVEL` (default INFO); secrets and PII are redacted by
  the logging filter (covered by `test_phase4_logging_redaction`).
