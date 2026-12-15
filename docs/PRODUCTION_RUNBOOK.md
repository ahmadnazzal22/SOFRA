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
python backend/scripts/backup_retention.py --dir /backups --verify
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

## 8. Hosting, DNS, and reverse proxy

1. Point the production DNS name at the host and run the TLS proxy from
   `deploy/production/Caddyfile.example` (any Caddy/Nginx/Traefik works:
   terminate TLS publicly, forward everything to the Next.js frontend;
   never publish the backend port).
2. Copy `deploy/production/.env.production.example` to the host env file
   and fill it (Section 9). Only then enable HSTS.
3. New-runner smoke: `curl -fsS https://<domain>/api/health` and the
   backend `GET /health` via loopback must both return `{"status":"ok"}`.

Exact DNS/provider steps (owner-executed):

| Record | Type | Value | Purpose |
|---|---|---|---|
| `<domain>` (apex or app subdomain) | `A` | VPS public IPv4 | Public origin for Caddy automatic HTTPS |
| `<domain>` (same) | `AAAA` | VPS public IPv6 (if allocated) | IPv6 clients; remove if the host has none |
| `www.<domain>` | `CNAME` | `<domain>` | Optional alias; add a matching Caddy site block or redirect |

Provider checklist: open only 80/443 inbound (3000/8000 stay loopback),
allow the proxy to obtain/renew certificates (DNS-01 if HTTP-01 is
blocked), size the host for the database + app containers, and sync NTP.
Verify with `dig +short <domain>` from an external network before the
smoke test in step 3.

## 9. Secret generation

Generate every secret independently with a CSPRNG, never reuse one:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
# MFA key must be URL-safe base64 of exactly 32 random bytes:
python -c "import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('='))"
```

Store them only in the host env file / secret manager. Rotation: set the
new value, restart the backend (JWT/OTP secrets invalidate existing
tokens/sessions by design; MFA key rotation requires re-enrollment).

## 10. Account provisioning

- **First administrator (one-time):** with the production database
  selected, run `python backend/scripts/bootstrap_admin.py` with
  `SOFRA_BOOTSTRAP_ADMIN=1`,
  `SOFRA_BOOTSTRAP_CONFIRM_DATABASE=<exact production db name>`, and the
  admin phone/password in env (refuses on `sofra_test`, refuses if any
  admin exists). The admin must then complete MFA enrollment with a
  distinct approver workflow before operational use.
- **Staff/couriers/customers:** provisioned by an authenticated admin
  through the admin console (user management) or the admin APIs — never
  by editing credential rows directly. Test accounts on `sofra_test`
  are seeded by the test harnesses, not by production scripts.

## 11. Integration activation checklists (owner approvals required)

- **PayTabs:** create/confirm the profile (sandbox first), set
  `PAYTABS_ENABLED=true` with profile id/server key/region and the two
  webhook secrets, expose public HTTPS callback/return URLs, verify an
  IPN round-trip in sandbox, then flip mode/live profile deliberately.
- **WAHA WhatsApp:** deploy the gateway (`deploy/waha-external/` or
  `sofra-whatsapp-server/`), link the session by QR with the intended
  number, set `AUTH_WAHA_*`, run its preflight checks, and only then
  enable OTP/order notifications (separate approval for real sends).
- **FCM push:** install the `fcm` extra (`pip install -e backend[fcm]`),
  place the service-account JSON outside Git, set `FCM_ENABLED=true` and
  the path, add `google-services.json` + the Firebase plugin to the
  mobile app, and verify with a test device token (mock remains the
  default until then).
- **Maps:** release builds need a tile provider define
  (`--dart-define=SOFRA_TILE_PROVIDER=stadia` etc.) with its key supplied
  at build time; without it the release UI intentionally shows the
  not-configured panel.

## 12. Real-device GPS validation (pending owner hardware)

Emulator evidence exists (full courier journey with injected fixes).
On a physical Android device (step-by-step sheet:
`docs/REAL_DEVICE_GPS_CHECKLIST.md`): enable USB debugging, install the
signed release APK, sign in as a courier, grant foreground location, run one
offer→pickup→deliver cycle on a real route, and confirm server-side
tracking payloads plus stationary-evidence gating. Background/locked
tracking additionally needs a product decision, the
`ACCESS_BACKGROUND_LOCATION` permission, a foreground service, and a
Play declaration — none of that is implemented today.

## 13. Backup permissions and schedule

- Grant the backup role `SELECT` (and lock rights) on all schemas it must
  dump — notably `otp_delivery_receipts` — or run backups as a dedicated
  read-only superuser-equivalent maintenance role. Never widen the
  application's runtime role for backups.
- Schedule nightly (plus pre-deploy) runs off the app host, e.g. cron:

```cron
0 3 * * *  cd /srv/sofra && DATABASE_URL=... \
  backend/.venv/bin/python backend/scripts/backup_database.py \
  --output-dir /backups --label nightly >> /var/log/sofra-backup.log 2>&1
0 5 * * *  cd /srv/sofra && DATABASE_URL=... \
  backend/.venv/bin/python backend/scripts/backup_retention.py \
  --dir /backups --apply >> /var/log/sofra-backup.log 2>&1
```

- Alert on the `SOFRA_BACKUP_METRICS_DIR` textfile timestamps and verify
  one restore per quarter into a fresh database (Section 5).
