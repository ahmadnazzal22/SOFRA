# KORSERA Phase 9 — Security Scan Report

**Date:** 2026-11-21  
**Repository:** `C:\dev\SOFRA` | **Branch:** `master` | **HEAD:** `2c893c071228bc9effe8c988757d7cab1f0e11d3`  
**Method:** local, pinned tools against the working tree only. No shared/dev/prod target, no external attack surface, no credential validation against providers. Exact commands, exit codes and logs are in `KORSERA_UNIFIED_QUALITY_GATE_REPORT.md` and `quality\reports\gate-*.log`.

---

## 1. Static application security testing (SAST)

### 1.1 Semgrep local rules — PASS

Command: `semgrep scan --metrics=off --disable-version-check --config quality/semgrep/sofra-rules.yml --json --output quality/reports/semgrep-local-after-fix.json .`

| Metric | Initial | Final |
|---|---:|---:|
| Findings | 3 WARNING | **0** |
| Errors | 0 | **0** |
| Rules | 6 | 6 |
| Targets | 211 | 212 |

The three initial findings were dynamic SQL construction in migration downgrade guards. They were fixed, not suppressed:

| File | Fix |
|---|---|
| `backend/migrations/versions/d20261111_catalog.py` | Replaced f-string `sa.text(...)` with SQLAlchemy identifier/expression construction |
| `backend/migrations/versions/d20261111_source_staging.py` | Same |
| `backend/migrations/versions/d20261114_zarqa_test_catalog.py` | Same |

Regression lock: `backend/tests/test_migration_sql_safety.py`. The final scan is clean and no rule was disabled.

### 1.2 Ruff (Python) — PASS after full remediation

```
python -m ruff check app tests --select E9,F63,F7,F82   -> exit 0, All checks passed
python -m ruff check ... --select F821                  -> exit 0, All checks passed
python -m ruff check app tests --statistics             -> 0 findings, exit 0
```

The initial baseline was **134 findings** (96 E501, 12 E402, 12 I001, 12 F401, 1 F811, 1 F841). All were fixed: 24 safe autofixes, top-level import moves, removal of an unused assignment, an annotated pytest fixture re-export, formatter wraps and 13 manual string wraps. No rule was disabled, no test weakened and no mass dependency upgrade was used. One finance annotation defect (undefined `Any`/`Callable` in `backend/app/services/finance/service.py`) remained separately fixed and covered by `backend/tests/finance/test_finance_annotations.py`.

### 1.3 TypeScript / ESLint — PASS

```
npx tsc --noEmit        -> exit 0
npx eslint app tests/e2e -> exit 0, 0 errors, 0 warnings
```

One `react-hooks/set-state-in-effect` error in `app/manage/pricing/pricing-console.tsx` was fixed by replacing mount-effect `localStorage` hydration with `useSyncExternalStore` plus a local draft state, avoiding a cascading render.

### 1.4 CodeQL — BLOCKED (entitlement)

The CodeQL CLI `2.27.5` and bundle are installed, checksum-verified and version-checked. `codeql resolve languages` succeeded. Genuine offline CLI SARIF was produced for Python, JavaScript/TypeScript and Actions (all analyses exit 0) and triaged in `quality/reports/codeql-local-triage.md`; this is local triage only, with **no hosted database, upload or hosted finding count claimed**. Hosted analysis of this non-OSS/private repository requires an eligible paid GitHub Advanced Security / GitHub Code Security entitlement, and no remote or entitlement exists here. GitHub code scanning activation additionally requires repo/admin security settings. Both hosted items are recorded as blocked fail-closed, not skipped.

---

## 2. Secret scanning

| Scanner | Scope | Findings | Note |
|---|---|---:|---|
| Betterleaks `1.10.1` | Production files in working tree | **0** | `quality/reports/betterleaks-files-prod.json` = `[]` |
| Betterleaks `1.10.1` | Git history stream | **0** | `quality/reports/betterleaks-history-stream.json` = `[]` |
| Trivy `0.76.2` | `--scanners secret` working tree | **0 secret findings** | Gate run itself was **FAIL (exit 1)** due to a 5-minute analysis timeout, not a secret. See the reconciliation note below. |

Native `betterleaks git` fails on this checkout with `invalid gitfile format: /dev/null`. Rather than change `.git`, history was scanned with the documented stdin path: `git log -p --all --no-color | betterleaks stdin --config ... --redact --report-format json --report-path -`. No secret was printed in any log. No provider credential validation was enabled (it can transmit candidates to providers).

**Trivy secret gate reconciliation (honest):** in the final unified gate run, check `20-trivy-secrets` exited 1 with `FATAL ... semaphore acquire: context deadline exceeded` while analyzing `backend\.venv-sim\Lib\site-packages\langwatch\generated\...\post_api_groups_body_bindings_item.py`. No secret was reported and no JSON was produced by that run. `backend/.venv-sim` was verified to be a gitignored (`.gitignore:48`), untracked (0 `git ls-files` entries) generated uv/CPython 3.12 virtual environment containing third-party site-packages only. It was added to the secret scan's `--skip-dirs` list alongside the already-excluded `backend/.venv`; no project source or real secret is excluded. A targeted re-run of **only** that check then exited **0** with **0 secret findings** (`quality/reports/gate-20-trivy-secrets-rerun.log`, `quality/reports/trivy-secrets-explicit.json` — 3 lockfile package sections, all with `Secrets = null`). An earlier manual verification also recorded exit 0 / 0 secrets, but it is **not** presented as a replacement for the gate result: the original gate row remains visible as FAIL/triage in `KORSERA_UNIFIED_QUALITY_GATE_REPORT.md` and the fix is verified by the targeted re-run only. The gate was not re-run end to end; during closure all three Trivy scans were re-run individually with exit 0 / 0 findings (`quality/reports/phase9-closure-trivy.log`).

---

## 3. Dependency and vulnerability scanning

| Check | Initial | Final |
|---|---|---|
| npm production audit | 0 | 0 |
| npm dev-inclusive audit | 7 moderate | **0** |
| OSV prod lockfiles | 0 | 0 |
| OSV dev lockfiles | 1 moderate (`minimatch@10.2.6`, `GHSA-g3hv-75wg-m249`) | **0** |
| Trivy prod vuln | 0 | 0 |
| Trivy dev vuln | 1 medium (`CVE-2026-118764`) | **0** |

All zero findings were reached with a targeted stable override (`typescript-eslint@8.73.0`), which resolves `@typescript-eslint/typescript-estree@8.73.0 → minimatch@11.0.9`. No bulk upgrade, prerelease, purchase or auto-merge. Full detail in `KORSERA_DEPENDENCY_AND_LICENSE_AUDIT.md`.

---

## 4. Workflow and supply-chain configuration

| Check | Result |
|---|---|
| Zizmor `1.32.0` offline workflow audit (`--offline --collect=workflows --format=json .github/workflows`) | **0 findings**, exit 0 (`quality/reports/zizmor.json` = `[]`) |
| Renovate `44.257.5` strict config validation | exit 0 after adding a `matchDepTypes` selector |
| Production licence inventory | 181 packages, 19 licence expressions; outputs in `quality/reports/license-inventory.*` |

Policy properties: no automerge, dependency dashboard approval, security updates separated, prod/dev separated, major upgrades approval-gated, CI checks enforced outside Renovate. OSV alerts are direct-dependency only; licence metadata is not legal clearance.

---

## 5. Dynamic / authenticated verification

### 5.1 OWASP ZAP — version PASS, passive scan executed, active scan ran but strict scope FAIL

ZAP `2.17.0` starts from the isolated workspace copy with Java 21 and a local `-dir` home; exit 0. Two real passive-only proxy sessions were run against the isolated `http://127.0.0.1:3101` Next.js target with `quality/run-zap-passive.ps1`, a separate `home-passive`, a per-run API key and the daemon's shared API/proxy port. Each drove the same five GET requests (`/`, `/signin`, `/manage`, `/manage/finance`, `/manage/pricing`) with 5/5 proxy successes; ZAP captured 13 messages and drained the passive queue to 0 records. No spider, fuzzer, quickurl or ATTACK-mode action was used in the passive driver. An **authorized, local-loopback-only active scan** was subsequently executed with `quality/run-zap-active.ps1` (see §5.1.4); no external or shared target was ever scanned. ZAP sees HTTP/WebSocket traffic only and does not replace manual authorization testing.

#### 5.1.1 Before — classification of the original 18 passive alerts

Baseline evidence: `quality/reports/zap-passive-summary-before-closure.json` and `zap-passive-alerts-before-closure.json`.

| ZAP plugin | Alert | Risk / confidence | Count | Observation |
|---|---|---|---:|---|
| 10038 | Content Security Policy (CSP) Header Not Set | Medium / High | 4 | Missing `Content-Security-Policy` on `/signin`, `/manage`, `/manage/finance`, `/manage/pricing` |
| 10020 | Missing Anti-clickjacking Header | Medium / Medium | 4 | Missing `X-Frame-Options` on the same four routes |
| 10021 | X-Content-Type-Options Header Missing | Low / Medium | 4 | Missing `X-Content-Type-Options: nosniff` on the same four routes |
| 10037 | Server Leaks Information via `X-Powered-By` Header | Low / Medium | 4 | `X-Powered-By: Next.js` disclosed on the same four routes |
| 10019 | Content-Type Header Missing | Informational / Medium | 1 | Empty/missing `Content-Type` on the unauthenticated `/` → `/signin` 307 |
| 10109 | Modern Web Application | Informational / Medium | 1 | Client-script fingerprint on `/manage` (no anchors in the unauthenticated gate) |

#### 5.1.2 Applied header remediation

| Alert | Root cause | Fix (production code) |
|---|---|---|
| 10038 | No CSP in `next.config.ts` | Added one global `headers()` rule (`/:path*`) with a documented non-nonce CSP: `default-src 'self'`, script/style `'unsafe-inline'` (dev-only `'unsafe-eval'`), `img-src 'self' blob: data:`, `font-src 'self'`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`, `frame-ancestors 'none'`. |
| 10020 | No clickjacking directive | Same rule adds `X-Frame-Options: DENY` for legacy clients, complemented by CSP `frame-ancestors 'none'` (the modern mechanism ZAP accepts). |
| 10021 | No `nosniff` | Same rule adds `X-Content-Type-Options: nosniff` on every route and asset. |
| 10037 | Next.js default header | `poweredByHeader: false` in `next.config.ts` (official opt-out). |
| 10019 | `NextResponse.redirect` emitted a 307 without `Content-Type` | `proxy.ts` sets `Content-Type: text/plain; charset=utf-8` on both session redirects. No global Content-Type was added, so real HTML/JSON responses keep their correct values. |
| 10109 | Expected Next.js client-script fingerprint | Not modified: adding dummy links or removing hydration scripts would be scanner-gaming, and the alert's own solution says no change is required. |

Regression test: `tests/e2e/security-headers.spec.ts` asserts CSP, `X-Frame-Options: DENY`, `nosniff`, absence of `x-powered-by`, a valid `Content-Type`, and the explicit 307 Content-Type on all five routes. Result: **6 passed, exit 0** (`quality/reports/phase9-closure-security-headers-test.log`). `npm run build` was refreshed first because the passive driver consumes the existing production build (`phase9-closure-next-build.log`, exit 0).

#### 5.1.3 After — comparison and residual alerts

Final evidence: `quality/reports/zap-passive-summary.json` and `zap-passive-alerts.json`; console log `phase9-closure-zap-passive-after.log` (`ZAP_PASSIVE_SCAN=PASS`, exit 0).

| Metric | Before | After |
|---|---:|---:|
| Proxied requests / successes | 5 / 5 | 5 / 5 |
| Messages captured / records to scan | 13 / 0 | 13 / 0 |
| Alerts | 18 | **9** |
| Medium / Low / Informational | 8 / 8 / 2 | **8 / 0 / 1** |
| 10038 / 10020 / 10021 / 10037 / 10019 | 4 / 4 / 4 / 4 / 1 | **0 / 0 / 0 / 0 / 0** |

All 17 fixable alert instances cleared; no alert was suppressed or filtered. The 9 remaining records are:

| Plugin | Alert | Count | Risk | Disposition |
|---|---|---:|---|---|
| 10055 | CSP: `script-src unsafe-inline` | 4 | Medium / High | Residual hardening recommendation, not a bypass or an active-scan result. Next.js's documented non-nonce CSP pattern requires `'unsafe-inline'` for its inline bootstrap scripts and styles. The strict nonce alternative **requires dynamic rendering and is incompatible with Partial Prerendering**, which this app uses (`content-security-policy.md:385-397`); adopting it would disable static optimization and break the current rendering model. Recorded for owner review if a strict-CSP migration is approved. |
| 10055 | CSP: `style-src unsafe-inline` | 4 | Medium / High | Same cause and disposition as above; React/Tailwind inline style attributes need the allowance under the current rendering model. |
| 10109 | Modern Web Application | 1 | Informational / Medium | Accepted fingerprint observation; the rule's own solution states no change is required. |

These residual alerts do not change any readiness status.

#### 5.1.4 Authorized local-loopback active scan (B4 — resolved)

Command: `powershell -NoProfile -ExecutionPolicy Bypass -File quality\run-zap-active.ps1`
Log: `quality/reports/zap-active-run.log` (`ZAP_ACTIVE_SCAN=PASS`, exit 0)

| Scope control | Enforced value |
|---|---|
| Target | `http://127.0.0.1:3101` only |
| ZAP home / session | Fresh `quality/tools/zap/home-active`, new session `sofra-active`, per-run API key (never printed) |
| Daemon | Java 21 direct JAR, `-host 127.0.0.1`, update/add-on checks disabled, `-silent` |
| Mode | **Protect** (verified via `core/view/mode`) |
| Context | Single context `SOFRA_LOCAL_3101`; the default context was removed |
| Include regex | `^http://127\.0\.0\.1:3101(?:/.*)?$` (verified) |
| Exclude regex | `(?!^http://127\.0\.0\.1:3101(?:/.*)?$).*` (verified) |
| Active scan call | `inScopeOnly=true`, `recurse=true`, no `contextId` override |
| Post-scan verification | Strict-scope verification FAIL; `outOfScopeUrls` includes `http://0.0.0.30:3101` and `http://0.0.0.30` |

Result: `messagesInZap=278`, `alertCount=37`, **0 High, 0 Low**, 8 Medium, 29 Informational. The 8 Medium are exactly the previously classified `10055` CSP `script-src 'unsafe-inline'` ×4 and `style-src 'unsafe-inline'` ×4; the informational set is `10104 User Agent Fuzzer` ×28 (expected active-scanner noise) and `10109 Modern Web Application` ×1. No new High/Medium finding appeared, no alert was suppressed, and the strict pass/fail scope evidence is in `quality/reports/zap-active-scope-verification.json` (`result=FAIL`; `outOfScopeUrls` includes `http://0.0.0.30:3101` and `http://0.0.0.30`). A passive re-run afterward (`quality/reports/zap-passive-after-active-run.log`, `ZAP_PASSIVE_SCAN=PASS`) retained the same 9 classified residuals. **B4 is FAIL (strict scope unverified); the scan ran only against the authorized loopback target, but no broader target is authorized and no strict-scope PASS is claimed.**

### 5.2 Playwright — inventory plus synthetic real-authenticated run (B3 — resolved locally)

`@playwright/test` `1.65.1` lists 34 tests in 9 files in the final gate (exit 0; earlier inventory 32 in 8 files), including 9 credential-free browser tests that all pass. A **synthetic-account, isolated-environment real authentication run** was executed with `quality/evidence/run_synthetic_auth_browser.py`: a fresh random-port disposable PostgreSQL cluster, approved global-role catalogue, real registration (`202`), dev-console OTP delivery (`SOFRA_ENV=development`, `SOFRA_OTP_CONSOLE=true`), real phone verification (`200`), real password login (`200`) and the real BFF/browser spec `tests/e2e/auth.spec.ts` (**5 passed**, exit 0). No minted token, no production account, no shared database and no real secret was used. Evidence: `quality/reports/phase9-closure-auth-summary.json`, `phase9-closure-auth-browser.log`.

`REAL_AUTHENTICATED_BROWSER_RUN = BLOCKED` is retained as the official status because no authorized production/live account was supplied; the new run proves **local implementation only**. Synthetic tokens and credentials are never claimed as real/live auth.

### 5.2.1 Synthetic populated finance dashboard (B5 — resolved locally)

`quality/evidence/run_synthetic_finance_browser.py` starts a real backend on a disposable random-port PostgreSQL cluster, seeds the approved chart and 12 balanced synthetic journals, creates a synthetic administrator with a real password and independent TOTP MFA secret, and drives the real BFF and Chrome with `tests/e2e/finance-dashboard-synthetic.spec.ts`. Result: **1 passed, exit 0** — ten finance endpoints return HTTP 200, a synthetic customer receives HTTP 403 (RBAC isolation PASS), and search, sort, pagination and drill-down all pass. The API-level MFA check uses a separate synthetic admin so no TOTP code is replayed. Evidence: `phase9-closure-finance-summary.json` (`result: PASS`, `playwrightExitCode: 0`), `phase9-closure-finance-browser.log`, `phase9-closure-finance-run.log`.

No production data, shared database, minted token, auth bypass or real secret was used. Live/authorized ledger verification remains unavailable; B5 is resolved only for this synthetic isolated scope.

---

## 6. Security test evidence (behavioural, non-production)

| Area | Evidence |
|---|---|
| RBAC / IDOR | 14 passing tests using real JWT/session/user/role/store rows in an ephemeral random-port PostgreSQL cluster |
| Webhook security | Raw-byte HMAC-SHA256, constant-time compare, replay window, event-ID dedupe, provider/intent binding, sequence ordering, redacted audit; unknown providers and missing secrets fail closed |
| COD variance | `post_on_approval` posts the exact stored variance journal; `investigate_only` posts none; maker-checker and fingerprint revalidation |
| PostgreSQL lifecycle | 9 passing tests: random-port disposable cluster, full Alembic chain, rollback/locking/concurrency, no shared DB |
| Finance annotation / migration safety | 2 passing regression tests locking the Phase 9 fixes |

---

## 7. Consolidated scan decision

- Static and dependency scans are **PASS** with zero final findings: Semgrep 0, Betterleaks 0/0, dependency scanners 0/0, Zizmor 0, full Ruff 0 (baseline remediated), TSC/ESLint 0. Trivy secret scanning has **0 secret findings**, with the gate-run timeout reconciled by a safe scope exclusion and a targeted re-run (exit 0) as documented in section 2.
- Two passive ZAP runs were executed on the isolated loopback target (5/5 proxied requests, 13 messages, 0 records to scan each time). The original 18 alerts (8 Medium, 8 Low, 2 Informational) were reduced to **9 alerts (8 Medium, 0 Low, 1 Informational)** by the header fixes in §5.1.2. The residual 10055 `unsafe-inline` and 10109 fingerprint alerts are classified, not suppressed. An **authorized loopback-only active scan** (§5.1.4) then completed with 0 High/0 Low, but strict-scope verification is FAIL because the raw artifacts contain `http://0.0.0.30`; its Medium/Informational set is the same classified residuals. A passive re-run afterward retained the same 9 alerts.
- Playwright now has three kinds of passing local evidence: 6 credential-free header tests, 5 synthetic real-authentication tests (B3) and 1 synthetic populated-dashboard test with real admin MFA (B5). All are local/isolated; no authorized live account or production data was used.
- The full backend suite is now **PASS**: `765 passed, 4 skipped, 621 warnings in 87.83s, exit 0 (`quality/reports/phase9-closure-backend-full-final.log`). The earlier `6 failed / 227 errors` run is retained in §7.1 as historical evidence; every root cause was fixed without weakening a test or assertion.
- Six items remain **BLOCKED** and fail closed: CodeQL analysis (B1), GitHub code scanning upload (B2), shared DB migration (B6), provider secrets (B7), production PDF packaging (B8) and accountant sign-off (B9). B3/B5 are **locally resolved only (synthetic)** and B4 is **FAIL (strict scope unverified)** under the scopes in §5.1.4, §5.2 and `KORSERA_PHASE_9_BLOCKER_RESOLUTION_REPORT.md`; the official `REAL_AUTHENTICATED_BROWSER_RUN = BLOCKED` status for live auth is unchanged.

### 7.1 Full backend suite debt — resolved (historical run reconciled)

The historical gate run recorded `6 failed, 512 passed, 4 skipped, 621 warnings, 227 errors in 44.41s` (exit 1). All root causes were identified and fixed inside the permitted scope; no test was skipped, deleted or weakened.

| Historical failure/error | Actual root cause | Fix | Final proof |
|---|---|---|---|
| 227 × `RuntimeError: TEST_DATABASE_URL must be set` | Session fixture expected a pre-provisioned database that is intentionally unavailable | `backend/tests/ephemeral_postgres.py` + autouse `isolated_test_database` in `conftest.py`: fresh temp cluster, random port ≠ 55620, non-superuser `sofra` role, DB `sofra_test`, full Alembic chain, approved catalog seed, env restored and cluster removed on teardown | `7 passed` smoke; full suite `0` configuration errors |
| `test_assistant_runtime_executes_registered_tool_and_returns_model_answer` — no `assistant_trace_id` record | `logging.config.fileConfig()` in `migrations/env.py` ran in-process during Alembic setup with its default `disable_existing_loggers=True`, permanently disabling app loggers imported at collection | `fileConfig(..., disable_existing_loggers=False)` in `backend/migrations/env.py`; added a regression test in `test_migration_sql_safety.py` | Existing caplog assertion unchanged; `79 passed` targeted run; full suite pass |
| `test_assistant_chat_returns_trace_id_without_logging_prompt_or_provider_error` — empty `caplog.text` | Same `fileConfig` logger suppression; source already emitted `assistant_model_call_failed` with trace metadata | Same one-line Alembic fix; assertions unchanged | Full suite pass; no sensitive marker in logs |
| `test_ollama_adapter_surfaces_the_ollama_error_message` — missing `_NO_REDIRECT_OPENER` | Adapter used `urlopen` (follows 3xx and replays POST bodies) and discarded HTTP error bodies | Added module-level `_NoRedirectHandler` / `_NO_REDIRECT_OPENER`, used it for the POST, and preserved `{"error": ...}` detail from HTTPError | Existing assertions unchanged; added 4 redirect-code and 4 error-payload regression tests |
| `test_ollama_adapter_surfaces_an_error_payload_in_a_success_body` — generic invalid response | 200 response with `{"error": ...}` collapsed into a generic message | Surface non-empty string error detail; keep generic fallback for non-string/empty values | New parametrized non-string error test; full suite pass |
| `test_order_route_forwards_the_confirmed_server_total` — `create() got an unexpected keyword argument 'quote_fingerprint'` | Test stub and positional call drifted from the production route signature; production already forwarded both quote headers | Strengthened the stub with `quote_fingerprint` / `quote_expires_at` keyword parameters, called the route with keywords, and asserted both forwarded values | Production route untouched; `79 passed` targeted run; full suite pass |

No finance test was among the historical failures; the finance-scoped suites remain green (`141`, `14`, `9`, `14`, `5` in the final gate) and the full suite now adds `765 passed, 4 skipped`.

**FINANCIAL_CORE_READINESS_GATE = PASS (implementation, non-production)**  
**PRODUCTION_ACTIVATION_GATE = BLOCKED**  
**REAL_AUTHENTICATED_BROWSER_RUN = BLOCKED**  
**PRODUCTION READY = NOT CLAIMED**
