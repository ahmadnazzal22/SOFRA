# Free-Tier Backend Hosting Plan (prepared, not deployed)

Status: **prepared locally only — no account created, nothing deployed,
no commit/push until owner approval.** Target database in every option
below is a disposable cloud copy named `sofra_test` (never production,
never the local shared instance's data beyond the one-time seed).

## Comparison (verified against vendor docs, Dec 2026)

| Option | Docker | PostgreSQL | HTTPS | Sleep / continuity | Card needed | Fit for SOFRA |
|---|---|---|---|---|---|---|
| **Render free web + Neon free PG (recommended)** | Yes (repo `backend/Dockerfile`) | Neon: PostGIS supported, 0.5 GB/project, 100 CU-hours/project/mo, scale-to-zero wake ~0.3s, **no expiry, no pause** | Automatic (`.onrender.com`) | Web spins down after 15 min idle, ~60s wake, 750 free instance-hours/mo (one always-on service fits); filesystem ephemeral | **No card** for either | **Best available free combo.** Caveats: cold first-hit can eat the 60s chat-turn budget (subsequent hits fine); proof files must not rely on local disk (SOFRA_PROOF_STORAGE_ROOT) |
| Google Cloud Run + Neon | Yes (container) | Neon as above | Automatic | Scale-to-zero, cold start ~1s; in-request CPU only by default (background schedulers starved between requests unless min-instances, which is paid) | **Yes** — billing account required even for free tier; free credits region-scoped (us-*) | Technically strong (fast wake, long request timeouts) but card + heavier account setup for no continuity gain over Render+Neon |
| Oracle Cloud Always Free (Ampere A1) | Host-level Docker | Self-run PG+PostGIS container on 2 OCPU / 12 GB | Manual (Caddy, already prepared in runbook) | **No expiry** if within free limits; instances can be reclaimed when idle (<20% util, 7 days) and A1 capacity is often unavailable at signup | **Yes** — card/phone verification (temporary hold) | Best raw resources and exact runbook fit, but signup card + capacity scarcity + idle-reclaim risk make it the slowest to obtain today |
| Fly.io / Railway | Yes | Add-ons | Automatic | No ongoing free tier (trial credits only) | Card | Rejected: not free beyond trials |
| Supabase free PG (with any host) | n/a | PostGIS yes; 500 MB; **projects pause after ~7 days inactivity** | n/a | Pauses = broken continuity for a shared test backend | No card | Rejected vs Neon: pausing breaks cold-start expectations and migrations need the direct (non-pooler) URL anyway |
| Render free PG (instead of Neon) | n/a | 1 GB but **expires in 30 days** (14-day grace, then deleted) | n/a | Hard expiry | No card | Rejected: a test backend that deletes its database monthly is not continuity |

**Choice: Render (free web service, Docker) + Neon (free PostgreSQL,
direct connection string, database named `sofra_test`, PostGIS
extension).** Both need no credit card; the only ongoing limits that
matter are Render's 15-minute spin-down (≈60s first-hit delay) and
Neon's 100 CU-hours/project (≈400 active hours at 0.25 CU — ample for
test traffic; compute auto-suspends within minutes when idle).

Critical connection detail: use Neon's **direct** (non-pooler)
connection string for `DATABASE_URL` (the `DATABASE_URL_UNPOOLED`
value). The pooled endpoint breaks session-level advisory locks
(finance scheduler) and some DDL during migrations. Verified
read-only against the target project (2026-12-15): both endpoints
reachable, PostgreSQL 18.7, empty `neondb` (0 tables, no PostGIS
extension yet — the migration chain creates it). Migrations and the
app must both use the direct URL until a separate pooled runtime URL
is deliberately introduced.

## Files prepared for this path

- `render.yaml` — Blueprint for the free Docker web service:
  health check `/health`, required secrets as `sync: false` prompts,
  `SOFRA_CORS_ORIGINS=https://ahmadnazzal22.github.io`, test-environment
  flags, all real integrations explicitly disabled.
- Existing, unchanged: `backend/Dockerfile` (non-root, locked deps,
  HEALTHCHECK), `backend/.env.example` (complete variable reference).

## Owner execution steps (when approved)

1. Create a Neon project; create database **`sofra_test`** (direct
   connection string) and enable the **PostGIS** extension.
2. From a trusted workstation (not the container): run
   `alembic upgrade head` against the direct Neon URL, then seed the
   test catalog (`SOFRA_ENABLE_TEST_CATALOG=1` import path used by the
   harnesses) — Render free has no one-off job console.
3. Create the Render web service from `render.yaml` (or manually with
   Dockerfile path `./backend/Dockerfile`, context `./backend`), set
   the prompted secrets in the dashboard, and confirm `/health`.
4. Smoke the public API: `GET /health`, phone sign-in with a test
   account, catalog search, one chat turn (expect up to ~60s cold wake
   on the very first hit after idle).
5. Point the Flutter web builds at it (rebuild with
   `--dart-define=SOFRA_API_BASE_URL=https://<service>.onrender.com`)
   and re-verify `/courier/` + `/app/` sign-in. Next.js surfaces stay
   same-origin-hosted per the runbook (Pages cannot proxy their BFF);
   connecting them cross-origin would need the custom-domain proxy
   plan in the runbook, not a Pages-only change.

## Explicitly not possible for free (any provider)

- Always-on, no-cold-start free backend with a persistent database
  that never expires: the free options above each trade away either
  wake latency (Render/Cloud Run), compute budget (Neon), signup
  friction (Oracle card/capacity), or expiry risk (Render PG/Supabase).
- Running the Next.js BFF/MFA server side on GitHub Pages itself.
- Real PayTabs/WAHA/FCM activation, real-device GPS, and production
  accounts — owner credentials/approvals/hardware as previously listed.

Nothing in this plan was deployed, committed, or activated by the
preparation step; applying it requires the owner's account creation
and explicit go-ahead.

## Background schedulers on free hosting (audit)

All periodic work runs as in-process threads started from the FastAPI
lifespan (`backend/app/main.py`): OTP reconciliation (10s interval,
DB-backed, transaction-scoped lock), notification outbox (2s DB polling),
WhatsApp outbox (2s, **SQLite file**), and the finance reconciliation
scheduler (DB control row + **session-level** `pg_try_advisory_lock`).

On Render free sleep/restart:

- Threads pause while spun down and resume on wake; DB-backed queues
  (notifications, OTP reconciliation, finance) survive because Neon is
  external. Processing is delayed, never lost, for those three.
- The WhatsApp outbox is the exception: its SQLite file lives on the
  ephemeral filesystem and is lost on redeploy/restart. It is disabled
  by default; do not enable it on free hosting until its queue moves to
  PostgreSQL (future code change, listed in the closeout report).
- A keep-warm pinger is **not** recommended: two always-awake free
  services would burn ~1,440 instance-hours/month against the shared
  750-hour workspace quota and get suspended. Accept cold starts
  instead; if a demo window needs warmth, ping only during that window.

## File storage on free hosting (audit)

Filesystem-persistent writes in the backend are exactly two:

1. **Delivery proofs** (`proof_storage.py`, `SOFRA_PROOF_STORAGE_ROOT`,
   default `./data/proofs`): proof bytes + JSON metadata per file.
   Lost on Render restart/redeploy. Permanent home must be object
   storage (free tiers exist, e.g. Cloudflare R2 10 GB) — requires a
   storage-backend change in `proof_storage.py` (future work, not done
   here); until then treat proof upload as runtime-only on free hosting.
2. **WhatsApp outbox SQLite** (`SOFRA_WHATSAPP_OUTBOX_DB_PATH`): see
   schedulers above; move to Neon PostgreSQL before enabling.

Everything else (catalog images referenced by URL, PDFs rendered on
demand, logs) is either external or regenerable.

## Neon compatibility verdict (extensions audit, not a live test)

The migration chain creates exactly one extension:
`CREATE EXTENSION IF NOT EXISTS postgis`
(`backend/migrations/versions/d20261111_catalog.py`). No `pg_trgm`,
`pgvector`, or other extension is created by migrations or required by
application code. Neon documents **PostGIS 3.5.7 (PG17) / 3.6.4 (PG18)**
as supported (Neon extensions matrix), which covers the geography
columns Search/GeoAlchemy2 use. This is a documentation-level
compatibility verdict — a live Neon verification remains **BLOCKED**
until the owner creates the project (account creation was out of scope
for the preparation step).

## Direct vs pooled connections (verified against code paths)

Use Neon's **direct (non-pooler)** connection string everywhere:

- Finance scheduler mutual exclusion uses a **session-level**
  `pg_try_advisory_lock` (`reconciliation_scheduler.py`): transaction-mode
  pooling would release/move it between transactions and silently break
  single-runner guarantees.
- Migrations run transactional DDL through Alembic: direct connection
  required (pooler additionally breaks prepared statements used by
  psycopg3 extended protocol in transaction pooling mode).
- The OTP reconciliation worker uses a transaction-scoped lock and the
  outbox workers poll with `FOR UPDATE SKIP LOCKED`-style claims; those
  alone would survive pooling, but one direct URL for the whole app is
  the safe, simple rule on the free tier (Neon compute is per-project,
  not per-connection, so pooling buys nothing here).

## Reference architecture (single coherent deployment)

```text
Browser ──► GitHub Pages (static, free)
│             ├─ /SOFRA/ landing
│             ├─ /SOFRA/app/ + /SOFRA/courier/  Flutter web (Bearer API, CORS exact-origin)
│             └─ (Next.js exports are NOT the live path; see below)
│
Browser ──► Render free web service #2: sofra-frontend (original Next.js app)
│             Next server + BFF sessions/cookies (same-origin, unchanged)
│             └─ server-side calls ─► https://sofra-backend.onrender.com
└──► Render free web service #1: sofra-backend (existing Dockerfile, /health)
       └─► Neon PostgreSQL (direct URL, database sofra_test, PostGIS)
```

Why two Render services instead of private networking: Render free web
services **cannot receive** private-network requests (they can only send
them), so the frontend reaches the backend over its public HTTPS URL —
server-to-server, which needs no CORS and preserves the original
cookie/BFF session model exactly. Both services share the 750
instance-hour monthly workspace quota while awake; with normal
spin-down usage this is ample for a test deployment, and cold chains
(frontend wake → backend wake) are the accepted free-tier trade-off.

### Pages + proxy vs Next.js as a web service

| | GitHub Pages + proxy for `/api/*` | Next.js as its own web service (chosen) |
|---|---|---|
| Customer/Admin/Restaurant live auth | Impossible without rewriting auth plumbing: static pages have no BFF, no cookie-setting routes, and API responses differ from BFF shapes | **Works unchanged**: original BFF, cookies, MFA, and relative calls all function as locally |
| Courier/Flutter | Works (direct Bearer + CORS) | Works (same direct API) |
| Cost | Free (Pages) + free proxy tier (e.g. Cloudflare) + backend host still needed | Free (Render free ×2, quota-shared) |
| Changes required | Proxy path rewriting **plus** client auth changes in the original app | None to app code; only deployment config (`deploy/frontend/Dockerfile`, `render.yaml`) |

Conclusion: keep Pages for the landing + Flutter builds; run the
original Next.js application as the second free web service. A Pages-only
proxy setup cannot honestly operate the Next.js interfaces' sessions.
