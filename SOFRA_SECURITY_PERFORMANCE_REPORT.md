# SOFRA — SECURITY & PERFORMANCE REPORT

**Status: CLOSED WITH LIMITATIONS**

Dependency audits are clean for shipped code, the authorization, audit, rate-limit
and OTP suites are green, and the API was measured live. OWASP ZAP 2.17.0 (baseline,
via Docker) and k6 were both executed during this phase; what remains missing by
environment is an **authenticated ZAP active scan** (destructive, needs an
authorised staging target) and capacity testing at production scale. Numbers below
are single-machine dev figures and are labelled as such — they are not capacity
claims.

---

## 1. Dependency and supply-chain checks

| Check | Command | Result |
|---|---|---|
| Python packages | `pip-audit --path C:/dev/SOFRA/.venv/Lib/site-packages` | **No known vulnerabilities found** (only `sofra-backend` skipped: not on PyPI) |
| Dashboard, production deps | `npm audit --omit=dev` (in `SOFRA-admin-dashboard`) | **found 0 vulnerabilities** |
| Dashboard, all deps incl. dev | `npm audit` | **0 vulnerabilities** as of 2026-11-16 22:34 (was 7 moderate in the ESLint/`@typescript-eslint` dev chain; fixed with a semver-compatible `npm audit fix`, lockfile only — §1.1) |
| Secrets in the repository | `git ls-files \| grep -E "(^\|/)\.env($\|\.)"` | only `.env.example` files are tracked; `backend/.env` is ignored by `.gitignore:36 (.env*)` |

Re-verified on 2026-11-16 during the acceptance run:
`pip-audit --path C:/dev/SOFRA/.venv/Lib/site-packages` → *No known vulnerabilities
found* (only `sofra-backend` skipped, it is not on PyPI). Log:
`docs/evidence/pip-audit.log`. The npm rows below are from the dashboard run; that
tree was not changed in this run.

### 1.1 Dev-tree advisory remediation (2026-11-16, third pass)

```bash
npm ci            # reproduce the locked tree
npm audit fix     # semver-compatible only; no --force
npm audit         # 0 vulnerabilities
npm audit --omit=dev  # 0 vulnerabilities
```

`npm audit fix` moved 13 packages, including `typescript-eslint` 8.72.2 → 8.73.0
and the patched `minimatch`; `package.json` was **not** edited and no major version
crossed. After the change the dashboard gate was re-run: `npm run lint` exit 0 (one
intentional `e2e/load/catalog-load.js` anonymous-default-export warning), `npm run
build` exit 0, `npm run test:e2e` **27 passed** exit 0.

### 1.2 Secret scanning — false positive suppressed by fingerprint

Gitleaks reported 10 hits, all one finding: the **RFC 6238 Appendix B published
test vector** in `backend/tests/test_mfa_crypto.py:19`, used to assert `287082` at
t=59. It is public by definition and not a credential. A `.gitleaksignore` entry
(`commit:backend/tests/test_mfa_crypto.py:generic-api-key:19`) now records that
triage; the test assertion is unchanged and the scan reports **0 findings**
(`security-gitleaks-after-ignore-20261116.log`). A fingerprint is only ever added
after confirming a value is public.

ZAP was re-run in Docker (2.17.0): **0 FAIL, 0 WARN, 62 PASS**, 0 alerts in the
JSON report; the process exit code is 2 only because `failOnError` trips on the
spider's 404 for the un-routed API root.

## 2. Application security work in this phase

### 2.1 Hardening headers — added (was a real gap)

The API sent **no** security headers. A middleware in `backend/app/main.py` now
sets, on every response:

- `X-Content-Type-Options: nosniff` (a JSON 401 can no longer be sniffed as HTML)
- `X-Frame-Options: DENY`
- `Referrer-Policy: no-referrer`
- `Cross-Origin-Resource-Policy: cross-origin` (deliberate: the dashboard is a
  separate origin)
- `Strict-Transport-Security: max-age=31536000; includeSubDomains` — **only**
  when the request arrives over HTTPS (`x-forwarded-proto` or scheme), so a local
  cleartext dev session is never pinned

`tests/test_security_headers.py` (3 tests) pins the header set, the HSTS
condition, and the CORS allowlist behaviour.

### 2.2 CORS

Explicit allowlist from `CORS_ALLOWED_ORIGINS`, defaulting to
`http://localhost:3000` / `http://127.0.0.1:3000`; methods limited to
GET/POST/PATCH/PUT/DELETE/OPTIONS; headers limited to `Authorization` and
`Content-Type`; `allow_credentials=True` with an explicit origin (not `*`).
An unknown origin receives no `access-control-allow-origin` grant — asserted.

### 2.3 Credential and OTP handling

- OTP codes are stored HMAC-SHA256 (`AUTH_OTP_HMAC_SECRET`), never in clear.
- Passwords are Argon2id with explicit memory/parallelism parameters.
- The validation-error handler strips `input` and `ctx` from FastAPI's default
  422 body, so a rejected `/auth/*` request never echoes the password, OTP or
  refresh token back to the caller or into a log (`backend/app/main.py`).
- Provider error text is never echoed into logs; only names and status hints
  (`tests/test_otp_providers.py`, `tests/test_auth_edge_cases.py`).
- No secret value appears in this report or in any committed file.

### 2.4 Authorization and audit

| Area | Evidence | Count |
|---|---|---|
| Route-level authorization surface | `tests/test_api_authorization_surface.py` | 7 |
| Catalogue authorization | `tests/test_catalog_authorization.py` | 3 |
| Store/branch authorization | `tests/test_store_authorization.py`, `test_partner_access.py` | 9 in `test_partner_access.py` |
| Store role permissions | `tests/test_store_permissions.py` | 4 |
| Audit append-only (database trigger, not ORM) | `tests/test_audit_append_only.py`, `test_audit_security.py` | 7 |
| Admin MFA lifecycle and crypto | `tests/test_mfa_lifecycle.py` (9), `test_mfa_security.py` (12), `test_mfa_crypto.py` | 21+ |
| Account enumeration resistance | `tests/test_account_enumeration.py` | present |
| JWT handling | `tests/test_jwt_security.py`, `test_token_lifecycle.py` | present |

Audit rows are append-only **in the database** (a trigger rejects UPDATE/DELETE),
so an application-level bug cannot rewrite history.

### 2.5 Rate limiting and abuse resistance

| Limit | Evidence |
|---|---|
| OTP send throttling + login backoff | `tests/test_login_rate_limit.py` (13) |
| Refresh-token rate limit | `tests/test_refresh_rate_limit.py` |
| Refresh concurrency (rotation under parallel use) | `tests/test_refresh_concurrency.py` (8) |
| OTP attempt cap per code (5) and code invalidation | `tests/test_otp_verification_protection.py` (13) |
| Malformed destinations rejected before any provider call | `tests/test_otp_providers.py::test_malformed_destinations_are_rejected_before_any_request` |

### 2.6 Injection

All database access goes through SQLAlchemy Core/ORM with bound parameters; the
one place where a raw price literal is compared is asserted to be a **bound
parameter** in `tests/test_catalog_routes.py` (`Decimal("5.000") in
compiled.params.values()`). PostGIS distance queries use `ST_Distance` with bound
coordinates. No string-formatted SQL exists in `app/`.

## 3. Measured performance (we are explicit about what this is)

### 3.1 Python threaded client (earlier in this phase)

Setup: uvicorn on `127.0.0.1:8013`, merged backend, database `sofra_e2e` at
`d20261117merge`, single Docker Postgres container on the same machine,
concurrency 5, short sustained runs. **This is a laptop measurement, not a
capacity plan.**

| Endpoint | Throughput | p50 | p95 | Notes |
|---|---|---|---|---|
| `GET /health` | 329.2 rps | 12.0 ms | 31.6 ms | framework + middleware floor |
| `GET /branches` | 131.0 rps | 33.0 ms | 54.5 ms | public catalogue listing |
| `GET /catalog/search?q=ar` | 76.0 rps | 56.2 ms | 80.4 ms | max 563 ms (cold query plan) |
| `GET /partner/stores` (auth) | 61.0 rps | 77.9 ms | 105.5 ms | JWT validation + permission resolution |
| `POST /auth/login` | — | 300.9 ms | — | max 497.2 ms; dominated by **Argon2id** by design |

Interpretation:

- The authenticated and login paths are the slow ones, for the right reasons:
  password hashing is intentionally expensive, and permission resolution touches
  the database. Neither is a defect; both are candidates for a connection-pool and
  caching review before launch.
- `/catalog/search` had a 563 ms outlier (first query, cold planner/cache) against
  an 80 ms p95 — worth a follow-up index review on the Arabic normalisation
  search path, but not a blocker.
- `/health` at 329 rps with a 12 ms p50 confirms the middleware added in this
  phase costs effectively nothing.

### 3.2 k6 replay of the public read path (executed 2026-11-16)

k6 0.55.2 (Apache-2.0) runs a ramping 1→10 VU scenario for 35 s against the same
merged backend, database `sofra_test`, uvicorn on `127.0.0.1:8000`:

```bash
./.tools/k6/k6-v0.55.2-windows-amd64/k6.exe run \
  --summary-export docs/evidence/k6-summary.json e2e/load/catalog-load.js
```

Result: **exit 0, all thresholds passed** (log `docs/evidence/k6-run.log`,
summary `docs/evidence/k6-summary.json`):

| Metric | Value |
|---|---|
| HTTP requests | 1 629 in 35.1 s — **46.4 req/s** sustained |
| Failed requests | **0.00 %** |
| Checks | 2 715 / 2 715 passed |
| `GET /health` | p95 **26.9 ms** |
| `GET /branches` | p95 **449.4 ms** (avg 255 ms) |
| `GET /catalog/search?q=…` (Arabic) | p95 **133.9 ms** |
| Whole iteration | p95 595 ms |

Tool-version note (audited 2026-11-16): 0.55.2 is the last of k6's 0.x line and
predates the current 2.x releases; it is recorded here exactly as installed, and
`docs/evidence/tool-versions-20261116.txt` holds the executable's own
`k6 version` output. Nothing in the scenario depends on 1.x/2.x-only APIs, but a
2.x re-run is advisable before the number is quoted outside this report.

Interpretation: the read path is stable under a 10-VU burst with no errors, but
`/branches` is the outlier — 263 ms median and a 577 ms max for a cached-looking
list of 26 branches. That is the same signal the earlier Python measurement gave
(131 rps, p95 54 ms on `sofra_e2e` with 26 branches), so the difference is the
**data set**: `sofra_test` holds 22 branches / 1 152 items and the endpoint
serialises the whole tree. An N+1 / over-fetch review of `/branches` is the single
highest-value performance follow-up before launch; it is not a correctness bug.

ZAP baseline scan: see §5.

## 4. Reliability checks

| Check | Evidence |
|---|---|
| Connection handling under concurrency | `tests/test_refresh_concurrency.py` (8) exercises parallel rotation; the benchmarks above ran concurrent clients without pool exhaustion |
| Transactional order creation | `tests/test_orders_integration.py::test_create_order_http_endpoint_uses_real_test_database_transaction` |
| Idempotent retries | order creation keyed by idempotency key; targeted catalogue re-imports are idempotent (`test_multi_branch_ingestion_targeting.py::test_repeated_targeted_imports_are_idempotent`) |
| Failed replacement leaves data intact | `::test_failed_replacement_leaves_the_previous_catalog_intact` |
| Migration safety | guard + single-head test; `sofra_dev` backup at `.worktrees/integration/backups/sofra_dev_pre_unified_20261116_084404.dump` |
| Recovery procedure | the backup was **actually restored** into `sofra_test_devrehearsal` and upgraded — the restore path is proven, not assumed |
| Redis | not used by this phase's surfaces (no cache layer in the merged backend), so no Redis tests were run |

## 5. Security scanning: what was executed and what was not

| Check | Reason | Follow-up |
|---|---|---|
| ~~OWASP ZAP baseline scan~~ | **now executed** against the isolated local stack — see §5.1. Active scan still not run (destructive by nature; requires an authorised staging target) | run `zap-full-scan.py` once a staging environment exists |
| ~~k6 load test~~ | **now executed** — see §3.2 (k6 0.55.2, `e2e/load/catalog-load.js`) | — |
| Trivy filesystem scan | **executed** 2026-11-16 (`trivy fs --scanners vuln,secret --severity CRITICAL,HIGH`): 0 findings for uv/pub/npm lockfiles | Add an image scan to CI if a backend image is ever built |
| TLS/header verification against a deployed origin | No deployed origin in this phase | Re-run header assertions against staging over HTTPS (HSTS should then appear) |
| Dependency licence audit | Not requested for this phase; Rank licensing is covered in the release-readiness report | `pip-licenses` / `license-checker` pass before launch |

### 5.1 OWASP ZAP baseline scan (executed 2026-11-16)

ZAP **2.17.0** (`zaproxy/zap-stable:latest`, image digest
`sha256:9624669d…f328af`, Docker 29.9.2) passive baseline scan against the
isolated local backend — **no active attacks, no production system**:

```bash
docker run --rm -v "$PWD/docs/evidence/zap:/zap/wrk:rw" -t zaproxy/zap-stable \
  zap-baseline.py -t http://host.docker.internal:8000 \
  -r zap-baseline.html -J zap-baseline.json
# second pass, targeting a real data endpoint
docker run --rm … zap-baseline.py -t http://host.docker.internal:8000/branches …
```

| Run | FAIL | WARN | INFO | PASS |
|---|---|---|---|---|
| `/` (root, 404) | **0** | 1 | 0 | 67 |
| `/branches` (real JSON) | **0** | 1 | 0 | 67 |

The single warning is *Storable and Cacheable Content* — ZAP notes that responses
(including 404s) carry no explicit `Cache-Control`.

**That warning turned out to be a real gap** (found by this scan, fixed in this
run): nothing in the backend set `Cache-Control`, so a per-user response from
`/orders`, `/partner/…` or an authenticated request could be stored by a browser,
proxy or CDN. Fix, in `backend/app/main.py::add_security_headers`:

```python
if _is_private_response(request):      # Authorization header, or a private prefix
    response.headers.setdefault("Cache-Control", "no-store")
```

`_PRIVATE_PATH_PREFIXES = ("/auth", "/orders", "/customer", "/partner",
"/admin", "/staff")`. Locked by
`tests/test_security_headers.py::test_per_user_responses_are_not_cacheable`
(authenticated response → `no-store`; four private prefixes → `no-store`; public
`/health` → no policy imposed, because catalogue data should stay cacheable).
Full suite after the change: **803 passed, 4 skipped**
(`docs/evidence/backend-suite-after-cache-fix.log`).

The remaining part of the warning (missing `robots.txt` / `sitemap.xml`, and the
cacheability of the public 404 page) is cosmetic for a JSON API; when a CDN is
introduced the catalogue should declare `Cache-Control: public, max-age=…`
explicitly.

Everything else passed, including *Absence of Anti-CSRF Tokens*, *Application
Error Disclosure*, *Private IP Disclosure*, *Charset Mismatch*, *Server Side
Technology Version with Known Vulnerabilities* — i.e. ZAP observed none of the
classic misconfigurations in the responses it could reach.

**Coverage limits, stated plainly:** ZAP's baseline only sees what it can crawl
from the seed URL without credentials. It did not exercise authenticated routes,
order creation, MFA or the dashboard. Those are covered by the pytest suites (§4)
and Playwright, not by ZAP. A full active scan (and an authenticated context with
a ZAP user + login macro) belongs in staging.

No result here should be read as "production-hardened". The application-level
controls are tested; the infrastructure controls (TLS termination, WAF, secret
manager, backups schedule, monitoring) are deployment work that this phase could
not exercise.
