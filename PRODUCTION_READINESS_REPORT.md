# SOFRA — Production Readiness, Security & Performance Report (Workstream 6)

**Scope:** Integration backend/web `C:\dev\SOFRA\.worktrees\integration`, OTP service `C:\dev\SOFRA\.worktrees\sms-otp`, Flutter client `C:\dev\SOFRA-flutter-app`.  
**Protected main checkout:** `C:\dev\SOFRA` — **not modified**. **No production DB access; no migrations applied.**  
**Date:** 2026-11-18

## 1. Research log

| Problem | Queries / sources | Candidates | Selected & why | Result |
|---|---|---|---|---|
| Readiness vs liveness for DB-backed API | Kubernetes/container health probe best practices (liveness != readiness) | (1) `/health` only (2) **Add `/readyz` performing real dependency check** | **Added `/readyz`** with `SELECT 1` via engine; returns 503 when unreachable, never leaks DSN/errors. `/health` remains liveness. | Implemented + 4 tests. |
| FastAPI route reuse in tests (correctness) | FastAPI docs/discussions on `Query`/`Annotated` and direct invocation | Annotated-only refactor vs normalization | **`_query_default` normalization** (safe, local) | Fixed and covered. |

## 2. Security audit (findings)

| Area | Status / evidence | Notes |
|---|---|---|
| Authentication & authorization | **Strong (tested)** — auth, token lifecycle, refresh concurrency/rate limits, MFA, permission/role/store/branch scope and IDOR-style tests **pass** (integration 969, OTP 710). | Continue periodic review. |
| OTP/MFA | **Hardened** — template/payload validation, enumeration resistance, rate limits, expiry/replay, conservative delivery accounting, no OTP in responses/logs. | Live delivery/webhooks external. |
| Session/refresh tokens | Rotation/reuse/concurrency protections covered by tests. Flutter stores tokens in secure storage. | Server-side revocation/device UX gaps on client. |
| Secrets & env | `.env` ignored patterns; placeholders in examples; compose explicit env_file/overrides; no secrets committed. | Inject via secret manager in prod; rotate regularly. |
| CORS/headers | CORS from config; security headers middleware; validation errors stripped of submitted values; **`/readyz` added**. | Enforce strict prod origins/TLS/HSTS at edge; review CSRF per auth model. |
| Input validation & injection | Pydantic schemas, parameterized SQLAlchemy usage, validation-error sanitization tests. | Continue SAST/fuzzing in CI. |
| Rate limits / abuse | Auth/OTP/login/refresh and assistant-related limits tested. | Tune and add edge/WAF limits in prod. |
| Audit logs & sensitive data exposure | Audit/security tests pass; OTP/provider details masked/not leaked. | Ensure prod log sinks redact PII. |
| Dependencies/containers | **`docker compose config` valid**. **Not run:** `pip-audit`, `npm audit` (prod-depth), Trivy/Grype, SBOM. | **Action:** run vuln scans and remediate before release. |
| DB permissions & migration safety | Migration target guard enforced; **no migrations applied**. | Apply only to authorized targets with backups. |
| Assistant/tool/quote/order tampering | Quote/confirm/idempotency/permission/assistant restriction tests pass; server-authoritative quotes/snapshots. | Maintain regression coverage. |

## 3. Reliability

| Area | Status / evidence |
|---|---|
| Health/readiness | `/health` (liveness) and **`/readyz` (DB readiness, 503 on failure, no leak)** — tested. |
| DB connections/timeouts | Failure-handling tests exist; probe added. Pool sizing deployment-specific. |
| Provider outages/timeouts/retries | OTP conservative uncertainty/refund + categorized retries; assistant/provider abstractions tested. |
| Transactions/rollback/duplicates | Transactional flows and idempotency covered by suites. |
| Backups/restore/DR | **Not executed/verified** (no prod infra access). Must document and drill backups/PITR/restore. |
| Logging/metrics/traces/alerts | No centralized observability stack validated. **Action:** add metrics/tracing/alerts in deployment. |

## 4. Performance

| Area | Status / evidence |
|---|---|
| API/search/catalog | Real-dataset catalog journey and search tests pass. **No load benchmark (k6/Locust) executed.** |
| DB queries/indexes | Schema/migrations include constraints/indexes; **no EXPLAIN/slow-query capture** under representative load. |
| Pools/concurrency | Defaults in use; not tuned/benchmarked. |
| Flutter/Web | Analyze/tests pass; web build succeeds. **No startup/render/bundle profiling** performed. |

**Action:** run targeted benchmarks (p95 latency for search/quote/confirm, concurrent confirmations) and profile hot paths before production.

## 5. Deployment

| Area | Status |
|---|---|
| Docker/compose | `docker compose config` **valid** for OTP and integration worktrees. App readiness endpoint available. |
| Build reproducibility | Web build reproducible (`npm run build` pass). |
| Migrations/release sequencing | Guards tested; **no migrations applied**. Sequence: backup → migrate authorized DB → deploy → verify `/readyz` and smoke flows → monitor/rollback. |
| Production settings | Must set non-dev `SOFRA_ENVIRONMENT`, strict CORS, TLS, secret manager, managed DB/Redis, disable dev-only providers. |

## 6. Tests & checks executed

| Check | Result |
|---|---|
| Integration backend `pytest tests` on `sofra_test` | **969 passed, 4 skipped, 0 failed** |
| OTP backend `pytest tests` on `sofra_test` | **710 passed, 4 skipped, 0 failed** |
| Flutter `analyze` / `test` | **No issues / 28 passed** |
| Web `lint` / `build` | **Pass / Pass** |
| Compose config (both) | **Pass** |

## 7. External blockers / required actions (production)

1. Provision & approve live OTP providers and webhooks; run live-delivery verification.
2. Configure production secrets, TLS, CORS, managed Postgres/Redis, backups/PITR, observability/alerts, runbooks.
3. Run dependency/container vulnerability scans and remediate; perform load/perf testing and security fuzzing in CI/staging.
4. Apply migrations only to authorized environments with approvals; complete mobile signing/distribution and full browser/device E2E.
5. Complete data provenance/licensing and branch verification for commercial catalog publication.

## 8. GO / NO-GO

| Area | Decision |
|---|---|
| Code-level security/reliability fixes & automated verification in repo | **GO (scoped)** — readiness probe added, suites green, configs valid. |
| Production deployment/live operations | **NO-GO** — external credentials/approvals, infra hardening, vuln scans, perf/load/fuzz, backups/observability, and data/legal readiness not completed here. |

**Workstream 6 overall: NO-GO for production release** (conditional engineering GO).
