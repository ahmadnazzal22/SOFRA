# SOFRA — Integration Closure Report (2026-11-16)

Worktree: `C:\dev\SOFRA\.worktrees\integration`
Branch: `integration/phase-closure` · HEAD `4e50e74` · remotes: none
Scope: integration closure audit of Flutter/Android, FastAPI backend, PostgreSQL,
Docker/WSL, security, performance and iOS CI workflow.

Statuses used throughout:

| Status | Meaning |
| --- | --- |
| **VERIFIED** | Executed successfully; evidence path attached. |
| **PARTIALLY VERIFIED** | Evidence exists, but important behaviour remains untested. |
| **BLOCKED** | Needs an external dependency, permission, credential or environment. |
| **NOT IMPLEMENTED** | The required functionality does not exist in the code. |

---

## 1. Executive summary

The integration work itself is sound and now measured end to end: Flutter analysis
is clean, **65** unit/widget tests and 1 device integration test pass, the release
APK builds and is signed (with the debug key — see D-AND-02), the backend's **805**
tests pass, the migration graph upgrades/downgrades cleanly on a disposable
database, and the read-only API path holds 0 % errors at ~45 req/s with a p99 of
482 ms. Since the third pass the draft survives a real process death, catalogue
markup is stripped at render time, npm reports 0 vulnerabilities in both trees,
and gitleaks reports 0 findings with a documented `.gitleaksignore`.

The **product is not finished**, and the phase cannot be closed: the shipped app
has no working login, no registration, no order submission and no delivery flow,
which are `NOT IMPLEMENTED` (D-AND-11, D-AND-12, D-AND-13 and §16). The backend
implements all of it; the gap is client wiring plus external credentials
(WhatsApp/SMS, PSP, Apple distribution).

No critical or high-severity *security* defect was found in the integration scope.
All 7 Semgrep-style (`ruff S`) hits and the 10 secret-scanner hits were triaged to
false positives with code evidence (§11), and the secret-scanner false positives
are now suppressed by fingerprint so the gate is green and stays meaningful.

**Phase status: OPEN** — see §M in the reply; the blocking items are product
features, not integration defects.

---

## 2. Workspace and Git safety

| Check | Command | Result |
| --- | --- | --- |
| Branch | `git branch --show-current` | `integration/phase-closure` |
| HEAD | `git log -1 --format=%h` | `4e50e74` |
| Remotes | `git remote -v` | empty (never added one) |
| Staged files | `git status --porcelain` | none staged (`git diff --cached` empty) |
| Whitespace | `git diff --check` | exit 0 |
| Protected master | `C:\dev\SOFRA` | never opened for writing |

Nothing was committed, staged, pushed, merged, reset, rebased or stashed; no branch
was changed; `.env` files and secrets were never read or modified; no Docker
volume, database or `sofra_dev` row was deleted; no `prune`, `down -v` or
`wsl --unregister` was run.

---

## 3. Changed-file inventory

### 3.1 Tracked modifications (11)

| File | Reason |
| --- | --- |
| `backend/app/main.py` | security-header middleware incl. per-user `Cache-Control: no-store` |
| `backend/tests/test_security_headers.py` | asserts the header contract |
| `SOFRA_ANDROID_READINESS_REPORT.md` | Android claims aligned with real device evidence; §5 re-measured, §11.5 added |
| `SOFRA_END_TO_END_TEST_REPORT.md`, `SOFRA_FINAL_PHASE_CLOSURE_REPORT.md`, `SOFRA_RELEASE_READINESS_REPORT.md`, `SOFRA_SECURITY_PERFORMANCE_REPORT.md`, `SOFRA_SIX_WORKSTREAMS_CLOSURE_REPORT.md`, `SOFRA_DATABASE_COMPATIBILITY_REPORT.md` | corrected claims (test counts, ZAP 2.17.0, iOS status) |
| `.gitignore` | ignores `/.tools/`, crash dumps, backups |
| `eslint.config.mjs` | `mobile/**` added to `globalIgnores` — the config was linting Flutter web build output (8 457 phantom errors) |
| `package-lock.json` | lockfile-only, semver-compatible `npm audit fix` (dev tree: `typescript-eslint` 8.73.0, patched `minimatch`) |

### 3.2 Untracked additions (intentional)

`mobile/` (Flutter app + tests + `integration_test/`), `e2e/load/`,
`e2e/mobile/`, `.github/workflows/ios-simulator.yml`,
`SOFRA_ANDROID_READINESS_REPORT.md`, `SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md`,
`docs/evidence/` (this report plus all logs and screenshots),
`.gitleaksignore` (10 RFC 6238 fingerprints, explained in §11),
`backend/tests/test_db_failure_handling.py` (2 DB-outage tests).

No secret, keystore, APK, build directory or `.dart_tool` output is inside the
tracked tree; `.tools/` is git-ignored.

---

## 4. GitHub / open-source tooling research

Chosen set (all official projects, all Windows-capable, all project-local under
`.tools/` or an existing virtualenv):

| Tool | Repository | Version | License | Purpose | Decision | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| Flutter `integration_test` | flutter/flutter | SDK 3.47.9 | BSD-3 | Real device journey | **adopted** | already a dev dependency; no extra install; drives production `SofraApp()` |
| Maestro | mobile-dev-inc/maestro | 2.x | Apache-2.0 | Device flows | **deferred** | flows stale (D-AND-10) and the host cannot run it reliably; superseded by `integration_test` |
| Patrol | leancodepl/patrol | 4.11.0 | Apache-2.0 | Native dialog automation | **not adopted** | no native-permission journey yet; adds a generator + JUnit plumbing |
| Playwright | microsoft/playwright | 1.65.1 | Apache-2.0 | Dashboard E2E/a11y | **kept** | already configured at repo root |
| pytest | pytest-dev/pytest | 9.2.0 | MIT | Backend suite | **kept** | 803 tests already pass |
| Alembic | sqlalchemy/alembic | current | MIT | Migration check | **adopted** | `alembic check` proved zero model drift |
| Ruff (flake8-bandit `S`) | astral-sh/ruff | 0.17.5 | MIT | Python security lint | **adopted** | Bandit not installed; `S` rules are the same checks, one binary |
| Bandit | PyCQA/bandit | 1.9.4 | Apache-2.0 | Python security lint | **not adopted** | duplicates Ruff `S`; would add an unpinned dependency |
| Semgrep | semgrep/semgrep | 1.185.0 | LGPL-2.1 | Multi-language SAST | **not adopted** | rules moved to the restrictive Semgrep Rules License; Ruff+Trivy cover the gap |
| pip-audit | pypa/pip-audit | 2.10.1 | Apache-2.0 | Python CVEs | **adopted** | audited the real `.venv` |
| Trivy | aquasecurity/trivy | 0.76.2 | Apache-2.0 | Deps + container CVEs | **adopted** | one scanner for uv/pub/npm lockfiles |
| Gitleaks | gitleaks/gitleaks | 8.30.1 | MIT | Secret scan | **adopted** | full-history scan in 4 s |
| k6 | grafana/k6 | **v2.4.0** | AGPL-3.0 | Load test | **upgraded** | previous 0.55.2 is EOL; 2.4.0 runs the same script unchanged |
| OWASP ZAP | zaproxy/zaproxy | 2.17.0 (`zap-stable`) | Apache-2.0 | Passive DAST | **adopted** | baseline runs headless in Docker |
| actionlint | rhysd/actionlint | 1.7.7 | MIT | Workflow validation | **adopted** | the only way to validate CI without a remote |
| Locust | locustio/locust | 2.47.0 | MIT | Load test | **not adopted** | k6 already covers the read path with thresholds |

No tool was installed globally, no version was silently upgraded (k6 was upgraded
deliberately and both binaries are kept side by side), and no account, token,
issue, PR or repository setting was created.

---

## 5. Tool versions actually executed

| Tool | Version (from `--version`) |
| --- | --- |
| Flutter / Dart | 3.47.9 / 3.13.7 (rev `c197ca5199`) |
| JDK | 25.0.4 (Android Studio JBR) |
| adb | 1.0.41 (37.0.1) |
| Python | 3.14.7 (`C:\dev\SOFRA\.venv`) |
| pytest | 9.2.0 |
| SQLAlchemy | 2.1.8 |
| ruff | 0.17.5 |
| pip-audit | 2.10.1 |
| Docker Engine / Compose | 29.9.2 / v5.6.1 |
| Node / npm | v26.13.0 / 11.20.0 |
| Playwright | 1.65.1 |
| actionlint | 1.7.7 |
| k6 | v2.4.0 (`dd9395906d`) |
| Trivy | 0.76.2 |
| Gitleaks | 8.30.1 |
| ZAP | 2.17.0 |
| git | 2.56.0.windows.2 |
| `gh` | **absent** — GitHub public API used instead |

Evidence: `docs/evidence/tool-versions-20261116.txt`.

---

## 6. Flutter analysis and tests — **VERIFIED**

| Check | Command | Time (+03:00) | Exit | Result | Evidence |
| --- | --- | --- | --- | --- | --- |
| Analyzer (incl. `integration_test/`) | `flutter analyze` | 22:01:35 | 0 | `No issues found!` (8.1 s) | `flutter-integration-analyze.log` |
| Full unit/widget suite | `flutter test` | 21:31 | 0 | **33 passed**, 0 failed | `flutter-integration-test.log` |
| Device journey (real backend) | `flutter test integration_test -d emulator-5554` | 21:59 | 0 | **1 passed** (1 m 29 s) | `flutter-integration-device-20261116.log` |
| Draft persistence + catalogue text + API config (new) | `flutter test test/draft_persistence_test.dart test/catalog_text_test.dart test/api_config_test.dart` | 22:10–22:12 | 0 | **33 passed** (12 + 14 + 7) | `flutter-test-20261116-p2.log` |
| Full suite after all changes | `flutter test` | 22:49:28 | 0 | **65 passed** | `flutter-test-20261116-p3.log` |
| Analyzer after all changes | `flutter analyze` | 22:49:14 | 0 | `No issues found!` (8.4 s) | `flutter-analyze-20261116-p3.log` |
| Device journey re-run (post-manifest) | `flutter test integration_test/app_journey_test.dart -d emulator-5554 --no-uninstall` | 22:49:56 | 0 | **1 passed** (1 m 31 s) | `flutter-integration-journey-20261116-p2.log` |
| Device restart proof (two-phase) | seed → `am force-stop` (`pidof` empty) → verify | 22:18→22:20 | 0 / 0 | `2.370 × 3 = 7.110` restored in a new process | `flutter-draft-persistence-device-20261116.log` |

New in this pass:

* `mobile/test/chat_states_test.dart` (5 tests): search-progress indicator
  (`سُفرة تبحث في القوائم المنشورة…`), connection-failure message, HTTP 503
  service code, unreachable backend through `HttpCatalogRepository` +
  `MockClient` (`CatalogApiFailure.connection`), malformed payload rejection
  (`CatalogApiFailure.malformedResponse` — proves a bad response is never
  rendered as results).
* `mobile/integration_test/app_journey_test.dart`: production app, real HTTP,
  asserts RTL, real results, add-to-draft, sheet subtotal, quantity +/−, and
  close/reopen draft retention.

The suite also covers the two regression fixes kept from the previous pass:
`test/draft_order_test.dart` (the `ProviderNotFoundException` crash, D-AND-07) and
the `ChatViewModel`/repository ownership change (no disposal of the app-scoped
repository).

Localisation (Arabic RTL, English LTR), routing and responsive/a11y widget tests
were already present and still pass — see `docs/evidence/audit-20261116-summary.md`.

---

## 7. Android build and emulator — **VERIFIED (emulator only)**

| Check | Command / artifact | Time (+03:00) | Exit | Result | Evidence |
| --- | --- | --- | --- | --- | --- |
| Debug APK | `flutter build apk --debug` | 20:57 | 0 | 169 109 181 B | screenshots 01–14 (§14) |
| Release APK (first) | `flutter build apk --release --dart-define=SOFRA_API_BASE_URL=https://api.sofra.example` | 21:31→21:36 | 0 | 55 417 693 B (52.9 MB), 271.9 s | `flutter-release-apk-20261116.log` |
| Release APK (after signing/manifest changes) | `flutter build apk --release` (no dart-define, to observe the default) | 22:29→22:31 | 0 | 55 450 481 B (52.9 MB); `apksigner` → `CN=Android Debug`; `aapt2` → `usesCleartextTraffic="false"`; KGP warning for `flutter_tts` | `flutter-release-build-20261116.log` |
| Package identity | `aapt dump badging` | 21:37 | 0 | `com.sofra.sofra_client`, `versionCode 1`, `versionName 1.0.0`, targetSdk 36 | same log + shell output |
| Signing | `apksigner verify --print-certs` | 21:37 | 0 | `CN=Android Debug` (debug keystore) → D-AND-02 confirmed | same |
| Web build | `flutter build web --release` | 21:36 | 0 | `build/web` 42 MB, icons tree-shaken 99 % | `flutter-web-build-20261116.log` |
| Install + launch | `adb install` / `simctl`-equivalent activity start | 21:00 | 0 | app launched, `versionName=1.0.0` | screenshots 01–14 |

Emulator: AVD `Medium_Phone_API_37.0`, 1080×2400, `emulator-5554`, boot ≈200 s.

Manual journey results (frames `android-integration-01…14`): search 2.370 →
badge 2 → sheet 4.740 → +7.110 → −4.740 → close/reopen keeps 4.740. The step that
previously ended in a lost draft (`am force-stop`) is now covered by the automated
two-phase test: the draft is restored in a new process (§6, D-AND-08 closed).

Limitations: emulator only — no physical device exists; release APK is debug-signed
and was not installed on a device (debug build was); Flutter Web compiles but the
app opens a `dart:io` socket, so the web target is build-only evidence.

---

## 8. Backend test results — **VERIFIED**

Environment: `TEST_DATABASE_URL=postgresql+psycopg://sofra:…@127.0.0.1:55432/sofra_test`,
`SOFRA_TESTING=1`, `C:\dev\SOFRA\.venv\Scripts\python.exe` (3.14.7).

| Suite | Command | Time (+03:00) | Exit | Result | Evidence |
| --- | --- | --- | --- | --- | --- |
| Full suite | `pytest -q -rs` | 21:13–21:14 | 0 | **803 passed, 4 skipped**, 1 warning, 89.86 s | `backend-suite-20261116.log` |
| Full suite (third pass, incl. new DB-failure tests) | `pytest -q` | 22:46:56 | 0 | **805 passed, 4 skipped**, 1 warning, 91.29 s | `backend-pytest-20261116-p3.log` |
| DB-outage behaviour (new) | `pytest tests/test_db_failure_handling.py -q` | 22:46:47 | 0 | 2 passed (no connection detail leaks; `/health` stays 200) | `backend-db-failure-20261116.log` |
| Security headers | `pytest tests/test_security_headers.py -q` | 21:13 | 0 | 4 passed | `backend-security-tests-20261116.log` |
| Targeted groups (auth, MFA, OTP surface, RBAC, audit, catalog authz, order price history, orders, migration graph/target guard) | `pytest -q` over 16 files | 21:37 | 0 | **160 passed**, 16.03 s | `backend-targeted-groups-20261116.log` |

Skipped tests are environment-gated (live OTP transport / external providers), not
disabled security assertions; no test was converted to a skip and no assertion was
weakened. Warning is a Starlette deprecation about `httpx` in `TestClient`.

---

## 9. Database health — **VERIFIED**

| Check | Result | Evidence |
| --- | --- | --- |
| PostgreSQL | `postgis/postgis:16-3.4`, `backend-db-1` healthy, up 2 h | `docker-wsl-diagnostics-20261116.log` |
| `/health` / `/catalog/search` | 200 both | `backend-db-health-20261116.log` |
| Test DB used | `sofra_test` (1 152 catalogue items, markdown-bearing fixtures) | same |
| `sofra_e2e` | 1 026 items, untouched | same |
| `sofra_dev` | **36 tables, 0 rows** — schema only, unchanged | psql counts, this pass |
| Migration head | `d20261117merge` (single head, mergepoint) | `alembic-state-20261116.log` |
| Upgrade | `alembic upgrade head` on new `sofra_test_audit20261116` → exit 0 | `alembic-roundtrip-20261116.log` |
| Drift | `alembic check` → `No new upgrade operations detected.` exit 0 | same |
| Reversibility | `alembic downgrade base` → exit 0, then `upgrade head` → exit 0 | same |
| Extensions | `plpgsql`, `postgis` (pgvector **not** required by SOFRA) | psql |
| Order guard | `SOFRA_TESTING=1` refuses migrations; `sofra_dev` additionally needs `SOFRA_MIGRATION_CONFIRM=sofra_dev` | `backend/app/db/migration_target.py` |

The disposable audit database was created for this run and left in place rather
than dropped, in line with the "never delete databases" rule.

---

## 10. Docker and WSL health — **VERIFIED (read-only)**

| Check | Result |
| --- | --- |
| Disk | `C:` 238 G total, **27 G free (89 % used)** — no exhaustion |
| Engine | Server 29.9.2, 8 CPUs, 8.2 GB memory, responsive |
| Compose | v5.6.1 |
| Containers | `backend-db-1` Up 2 h (healthy); `sofra-backend-1` exited 255 5 h ago (pre-existing, untouched); 5 OpenHands containers exited 255 six days ago (foreign, untouched) |
| Volumes | `sofra_phase_b_postgres_data`, `openhands-state` — intact, nothing pruned |
| PostgreSQL log | only negative-test artefacts (`auth_audit_logs is append-only`, `ck_branch_items_price_positive`) from the 18:38 suite run — **not** production errors |
| WSL | `Ubuntu` Stopped, `docker-desktop` Running, both WSL 2; WSL 1 unsupported on this machine |

No service was restarted, reset or unregistered. Evidence:
`docs/evidence/docker-wsl-diagnostics-20261116.log`.

---

## 11. Security scan results

| Scan | Command | Time | Exit | Result | Evidence |
| --- | --- | --- | --- | --- | --- |
| Secrets (history, 75 commits) | `gitleaks git . --redact --log-opts=--all` | 21:40 | **1** (leaks found) | 10 hits, **all one false positive** — **superseded by §11.1: 0 findings** | `security-gitleaks-20261116.log`, `gitleaks-report.json` |
| Deps (uv/pub/npm lockfiles) | `trivy fs --scanners vuln,secret …` | 21:41 | 0 | **0 vulnerabilities** | `security-trivy-20261116.log` |
| Python static (bandit rules) | `ruff check --select S backend/app` | 21:45 | **1** (7 findings) | 7 triaged false positives | `security-ruff-s-20261116.log` |
| Python CVEs | `pip-audit --path .venv/Lib/site-packages` | 21:46 | 0 | **No known vulnerabilities** | `security-pip-audit-20261116.log` |
| npm (production) | `npm audit --omit=dev` | 21:46 | 0 | **0 vulnerabilities** | `security-npm-audit-20261116.log` |
| npm (all, incl. dev) | `npm audit` | 21:46 | 0 | 7 moderate (`minimatch` DoS, dev toolchain only) — **superseded by §11.1: 0 after remediation** | same |
| DAST | `zap-baseline.py -t http://host.docker.internal:8000 -m 2` | 21:49 | **2** (warnings) | **0 FAIL**, 1 WARN-NEW (informational), 67 PASS | `security-zap-baseline-20261116.log`, `zap-baseline-20261116.{html,json}` |

### 11.1 Remediation re-runs (third pass, 2026-11-16)

| Scan | Command | Time (+03:00) | Exit | Result | Evidence |
| --- | --- | --- | --- | --- | --- |
| Secrets (75 commits) | `gitleaks git . --redact --log-opts=--all` with the new `.gitleaksignore` | 22:43:03 | 0 | **no leaks found** (was 10 false positives) | `security-gitleaks-after-ignore-20261116.log` |
| npm (all + production) | `npm ci` → `npm audit fix` (no `--force`) → `npm audit` | 22:34–22:35 | 0 | **0 vulnerabilities** in both trees; `typescript-eslint` 8.72.2 → 8.73.0, `minimatch` patched; lockfile-only, `package.json` untouched | `npm-20261116.log` |
| Python CVEs | `pip-audit --path /c/dev/SOFRA/.venv/Lib/site-packages` | 22:49:00 | 0 | `No known vulnerabilities found` | `security-pip-audit-20261116-p2.log` |
| Dependencies (filesystem) | `trivy fs --scanners vuln --severity CRITICAL,HIGH .` | 22:48:36 | 0 | 0 findings (npm lockfile 0) | `security-trivy-20261116-p2.log` |
| DAST | `docker run … zaproxy/zap-stable zap.sh -cmd -autorun zap.yaml` | 22:52 | 2 | **0 FAIL, 0 WARN, 62 PASS**, 0 alerts in the JSON; exit 2 = `failOnError` on the spider's 404 for the un-routed API root | `security-zap-baseline-20261116-p2.log`, `zap-baseline-20261116.{html,json}` |
| Dashboard lint | `npm run lint` | 22:39:20 | 0 | 1 warning (k6 anonymous default export). Before the fix: **8 457 errors / 16 503 warnings**, all from Flutter web bundles under `mobile/` | `dashboard-lint-20261116.log` |
| Dashboard build/typecheck | `npm run build` | 22:35:59 | 0 | 8 routes built | `dashboard-build-20261116.log` |
| Dashboard e2e | `npm run test:e2e` (Playwright, `sofra_e2e` DB) | 22:40:05→22:42 | 0 | **27 passed** (1.9 m) | `dashboard-e2e-20261116.log` |

### 11.2 k6 licensing decision (AGPL-3.0)

k6 is distributed under **AGPL-3.0**. Decision: **internal CLI use only, no
obligation triggered.**

* The binary lives in the git-ignored `.tools/` directory and is executed as a
  separate process against a loopback backend; it is not linked, embedded, bundled
  or redistributed with SOFRA, and no SOFRA source is offered over a network to a
  k6-derived derivative work.
* `e2e/load/catalog-load.js` is an ordinary script loaded by k6 at runtime; it
  contains no k6 code and is not a derivative work of the k6 server.
* Therefore §§5–7 AGPL obligations (source disclosure for a modified/conveyed work,
  network-use disclosure) are not triggered. Nothing was committed, shipped or
  published.
* If this ever changes — k6 shipped in an image, in a CI artifact consumed by third
  parties, or offered as a hosted service — re-evaluate: AGPL would then apply and
  the safest path is a commercial k6 licence.

### Triage

1. **Gitleaks ×10** — `backend/tests/test_mfa_crypto.py:19`, the **RFC 6238
   Appendix B published test vector** (`GEZDGNBV…`). Public by definition, used to
   assert `287082` at t=59. No credential. → *false positive*.
2. **S105 `auth.py:95`** — Pydantic field named `token_type` (OAuth bearer), not a
   password. → *false positive*.
3. **S105 `create_test_customer.py:51`** — an environment-variable **name**
   constant. → *false positive*.
4. **S324 `dataset.py:75`** — `sha1` generates short deterministic natural keys,
   not integrity or password hashing. → *accepted by design*.
5. **S310 ×4 (`otp_providers.py`, `ollama_assistant_adapter.py`)** — every URL is
   validated before `urlopen`: `_validate_https_api_url` rejects non-HTTPS,
   userinfo, query and fragment (called at lines 299, 413, 531); the Ollama
   adapter pins loopback HTTP only (lines 52–66) and rebuilds the endpoint from
   `netloc`. A `file:`/`ftp:` scheme cannot reach the request. → *false positive,
   mitigated in code*.
6. **ZAP WARN 10049** — `/` and `/sitemap.xml` have no `Cache-Control`. These are
   public, read-only, non-personal responses; the middleware deliberately sets
   `no-store` for `/auth`, `/orders`, `/customer`, `/partner`, `/admin`, `/staff`
   and for any request carrying `Authorization`. Adding a positive cache policy is
   a product/CDN decision. → *informational, accepted* (see D-SEC-01).
7. **npm 7 moderate** — `minimatch` ReDoS reachable only through build-time
   tooling; production tree is clean. Not auto-fixed (dependency changes are the
   owner's call). → *accepted* (D-SEC-02).

Header verification (`tests/test_security_headers.py`, 4 passed) and the CORS /
authorization surface tests (`test_api_authorization_surface.py`,
`test_catalog_authorization.py`) pass inside the 803-test run. No destructive
active scanning was performed; the only authenticated-surface checks are the
pytest authorization suites, because no safe isolated credentials were provisioned
for a ZAP authenticated scan.

---

## 12. Performance and reliability — **PARTIALLY VERIFIED**

`docs/evidence/k6-run-20261116.log`, `k6-summary-20261116.json`
(k6 v2.4.0, read-only script `e2e/load/catalog-load.js`, ramping 1→10→0 VUs, 35 s,
target `http://127.0.0.1:8000` with `sofra_test` fixtures).

| Metric | Run 1 (p90/p95) | Run 2 (with p99) |
| --- | --- | --- |
| Requests | 1 758 @ 50.14 req/s | 1 587 @ 45.19 req/s |
| Failed checks / HTTP errors | 0.00 % (0/1 758) | 0.00 % (0/1 587) |
| Overall p90 / p95 / p99 | 304.3 / 368.6 / — ms | 346.0 / 413.3 / **482.1** ms |
| `search` p90 / p95 / p99 | 118.9 / 138.7 / — ms | 141.2 / 154.6 / **183.2** ms |
| `branches` p90 / p95 / p99 | 385.7 / 418.6 / — ms | 429.0 / 461.7 / **542.2** ms |
| `health` p90 / p95 / p99 | 20.7 / 23.4 / — ms | 25.3 / 31.7 / **43.5** ms |

Thresholds (`http_req_failed < 1 %`, search p95 < 1 500 ms, branches p95 < 1 000 ms,
health p95 < 500 ms) were all met; they are deliberately generous for a
single-container laptop stack. No write endpoint was exercised. **This says
nothing about production capacity**: one host, one Postgres container, warm
fixtures, no TLS, no reverse proxy.

---

## 13. iOS CI verification — **BLOCKED (never executed)**

| Claim | Status | Evidence |
| --- | --- | --- |
| Workflow syntax valid | **VERIFIED** — `actionlint 1.7.7` exit 0 | `docs/evidence/audit-20261116-summary.md` |
| Runner/Flutter pinning sane | **VERIFIED (static)** — `macos-latest` (macOS 26 arm64, Xcode 26.6, CocoaPods 1.17.0) with Flutter 3.47.9 | `.github/workflows/ios-simulator.yml` |
| Bundle id matches install/launch | **VERIFIED (static)** — `com.sofra.sofraClient` in `project.pbxproj`, `Info.plist` and `simctl launch` | same |
| Actually ran on GitHub Actions | **BLOCKED** — **no remote and no pushed commit**; `git remote -v` is empty, so the workflow has never run | `git remote -v` |
| Release-path compile (unsigned) | **WIRED, not executed** — `ios-simulator.yml` now runs `flutter build ios --release --no-codesign` and a bundle-id/signing preflight | `.github/workflows/ios-simulator.yml` |
| Signed IPA pipeline | **PREPARED, owner-gated** — `.github/workflows/ios-release.yml` imports a keychain certificate + App Store profile from secrets, refuses a mismatched profile, builds `flutter build ipa` and verifies the signature; it fails closed while secrets are absent | `.github/workflows/ios-release.yml` |
| Signed IPA / TestFlight | **BLOCKED** — requires paid Apple Developer enrolment and certificates | — |

The workflow must not be described as "passing CI". Note for the owner: Flutter
3.44+ defaults to Swift Package Manager, so the first real run should be watched
for CocoaPods/SwiftPM interaction with the plugins (`flutter_tts`, `geolocator`,
`shared_preferences`).

---

## 14. Screenshots and log references

All under `docs/evidence/`:

| File | Content |
| --- | --- |
| `android-integration-01…14*.png` | full device journey (search → draft → qty changes → restart) |
| `android-integration-journey-20261116.md` | frame-by-frame narration of those screenshots |
| `flutter-integration-analyze.log`, `flutter-integration-test.log` | analyzer + 33 tests |
| `flutter-analyze-20261116-p3.log`, `flutter-test-20261116-p3.log` | analyzer clean + **65** tests (final state) |
| `flutter-draft-persistence-device-20261116.log` | two-phase restart proof (seed → force-stop → verify) |
| `android-draft-restored-20261116.png`, `android-result-card-markdown-20261116.png` | restored draft after a real kill; result cards without markup |
| `flutter-release-build-20261116.log` | release build + manifest + signer verification |
| `flutter-integration-journey-20261116-p2.log`, `backend-pytest-20261116-p3.log`, `backend-db-failure-20261116.log` | re-run journey, full backend suite, DB-outage tests |
| `npm-20261116.log`, `dashboard-{lint,build,e2e}-20261116.log` | dependency remediation + dashboard gate |
| `security-gitleaks-after-ignore-20261116.log`, `security-pip-audit-20261116-p2.log`, `security-trivy-20261116-p2.log`, `security-zap-baseline-20261116-p2.log` | security re-runs after remediation |
| `flutter-integration-device-20261116.log` | `integration_test` run on `emulator-5554` |
| `flutter-release-apk-20261116.log`, `flutter-web-build-20261116.log` | release artifacts |
| `backend-suite-20261116.log`, `backend-security-tests-20261116.log`, `backend-targeted-groups-20261116.log` | backend results |
| `alembic-state-20261116.log`, `alembic-roundtrip-20261116.log` | migration evidence |
| `security-*.log`, `gitleaks-report.json`, `zap-baseline-20261116.{html,json}` | security scans |
| `k6-run-20261116.log`, `k6-summary-20261116.json` | load test |
| `docker-wsl-diagnostics-20261116.log`, `backend-db-health-20261116.log` | infra |
| `tool-versions-20261116.txt`, `audit-20261116-summary.md` | environment + earlier findings |

---

## 15. Defect register

### 15.1 Android/client (full detail in `SOFRA_ANDROID_READINESS_REPORT.md` §6)

| ID | Sev | Summary | Status |
| --- | --- | --- | --- |
| D-AND-01 | P3 | `flutter_tts` applies the Kotlin Gradle Plugin; future Flutter refuses such plugins | **blocked upstream** — 4.2.5 is the latest release and still applies KGP; build works on Flutter 3.47.9, no blind upgrade made |
| D-AND-02 | P2 | Release APK signed with the **debug** keystore (proven by `apksigner` again on 22:31) | **mitigated, still owner-blocked** — build reads `android/key.properties` when present and warns otherwise; owner-gated `.github/workflows/android-release.yml` + `mobile/tool/verify_release_signing.sh` now verify the signer and fail on `CN=Android Debug`; keystore is an owner action (runbook: `docs/evidence/ANDROID_UPLOAD_KEYSTORE_RUNBOOK.md`) |
| D-AND-03 | P3 | Stock Flutter icon, launcher name not localised | open |
| D-AND-04 | P2 | Default base URL is `http://10.0.2.2:8000`; the old claim "release blocks cleartext" was **wrong** (dart:io ignores the Android policy) | **fixed in two layers** — `usesCleartextTraffic="false"` in the main manifest (debug overlay re-enables it) and `resolveApiBaseUrl()` throws in release for missing/non-HTTPS URLs (7 tests) |
| D-AND-05 | P3 | `cmdline-tools` absent (`sdkmanager`/`avdmanager` unavailable) | environment |
| D-AND-06 | P2 | Emulator `system_server` crash-loop from corrupted AVD userdata after the disk hit 0 bytes | fixed (images deleted, not user data) |
| D-AND-07 | P1 | Draft badge crashed with `ProviderNotFoundException` | **fixed** + regression test |
| D-AND-08 | P3 | Draft lost on process restart (in-memory only) | **fixed** — `shared_preferences` store + restore on `/chat`; proven across a real `am force-stop` (22:18→22:20), 12 tests |
| D-AND-09 | P3 | Catalogue descriptions render raw markdown (`**2.37 دينار أردني**`, `---`) | **fixed** for markup via `normalizeCatalogText()` (14 tests, verified on device); transliterated seed names remain a data-quality task |
| D-AND-10 | P3 | `e2e/mobile/*.yaml` Maestro flows stale (app now starts at `/welcome`) | open |
| D-AND-11 | P1 | Login screen accepts anything: `_submit` waits 400 ms then `context.go('/chat')`; `AuthRepository` has **zero** call sites | **fixed** — real `/auth/login`, `/auth/mfa/verify`, single-flight refresh, rotation persisted, terminal sign-out on refresh 401, session restored from secure storage; 47 auth tests |
| D-AND-12 | P1 | Register shows «تم التسجيل بنجاح» without calling `/auth/register` | **fixed** — real registration (202), `/verify-phone` OTP screen with resend, → `/mfa` when required, expires/rate-limit/network states localised |
| D-AND-13 | P2 | Map shows geolocation + OSM tiles but coordinates are never sent; no branch selection | **fixed** — markers from `GET /branches`, coordinates submitted through authenticated-capable `GET /catalog/search` (`browse=true`, `radius_m`), deduped per branch and sorted by distance, accuracy chip, permission/GPS/network states, attribution always rendered |
| D-AND-14 | P3 | Framework 500s on DB outage carry no hardening headers (though they leak nothing) | verified + documented; recommendation in the Android report §6 |
| D-AND-15 | P3 | Chat history is still not persisted (only the draft) | accepted — transcripts need a retention policy |

### 15.2 Security / infrastructure

| ID | Sev | Finding | Status |
| --- | --- | --- | --- |
| D-SEC-01 | Info | `/` and `/sitemap.xml` are storable and cacheable without `Cache-Control` (ZAP 10049) | accepted — public read-only; policy decision |
| D-SEC-02 | Low | 7 moderate `minimatch` advisories in the **dev** dependency tree | **fixed** 22:34 — targeted `npm audit fix` (semver-compatible `typescript-eslint` 8.73.0, lockfile only); `npm audit` and `npm audit --omit=dev` both report 0 |
| D-SEC-03 | Info | `sha1` used for short catalogue natural keys (`dataset.py`) | accepted by design |
| D-SEC-04 | Info | gitleaks reported 10 hits for the RFC 6238 Appendix B public test vector (`test_mfa_crypto.py:19`) | **fixed** — `.gitleaksignore` fingerprints (`commit:…`), rerun 0 findings; no test assertion changed |
| D-OPS-01 | Info | `sofra-backend-1` container exited 255 five hours ago; 5 foreign OpenHands containers also exited | not touched — ownership unknown |
| D-TOOL-01 | Info | `npm run lint` failed with 8 457 errors because ESLint 9 linted `mobile/build/web/*.js` and `.dart_tool` output | **fixed** — `mobile/**` in `globalIgnores`; lint exit 0 with 1 intentional warning |

### 15.3 Findings added while executing the remaining workstreams (2026-11-16, evening)

| ID | Sev | Finding | Status |
| --- | --- | --- | --- |
| D-AND-16 | P3 | Android `applicationId` is `com.sofra.sofra_client` while the iOS bundle id is `com.sofra.sofraClient`; the map `TileLayer` in `location_screen.dart` uses `userAgentPackageName: 'com.sofra.sofraClient'` | open — needs one canonical, owner-approved app id; nothing breaks at runtime, but the OSM user agent does not match the Android package |
| D-BE-01 | P2 | DB-backed backend tests assert `SELECT current_database() = 'sofra_test'`, so the suite cannot run on an isolated clone (a `sofra_test_ws*` copy fails 29 tests + 7 errors on that single assertion) | open — test-isolation debt; the suite must keep using the shared `sofra_test` database, and only the migration check can use a disposable database |
| D-OPS-02 | P3 | `playwright.config.ts` hard-codes `BACKEND_DIR = C:\dev\SOFRA-admin-dashboard\backend` and `PYTHON = C:/dev/SOFRA/.venv/Scripts/python.exe`, i.e. paths outside this worktree | open — the run works on this host, but the gate is coupled to another checkout |

No **critical** or **high** severity defect is open in the integration scope.
D-AND-11/D-AND-12 were P1 product gaps, not integration defects: they were
`NOT IMPLEMENTED` features, and shipping them as-is was a false affordance.
Both are now implemented with tests (see
`SOFRA_REMAINING_WORKSTREAMS_IMPLEMENTATION_REPORT.md`).

Details of this evening's fixes, verification commands and remaining owner
blockers are in `docs/evidence/SOFRA_REMAINING_WORKSTREAMS_IMPLEMENTATION_REPORT.md`.

### 15.4 Independent final audit (2026-11-17) — status updates

Historical rows above are preserved unchanged; this table is the current status
backed by `docs/evidence/SOFRA_INDEPENDENT_FINAL_AUDIT_REPORT.md`.

| ID | Sev | Finding | Current status |
| --- | --- | --- | --- |
| D-BE-02 | P2 | PayTabs sent undocumented `cart_idempotency_key`, mapped `X` to pending, crashed on non-finite amounts, returned no amount/currency for reconciliation, accepted mismatched `tran_ref` | **fixed** — 29 provider tests |
| D-BE-03 | P2 | PayTabs provider is not wired to an order/payment route; no callback/reconciliation endpoint | open — deliberately not half-built without sandbox credentials |
| D-AND-17 | P2 | No manual map-pin selection | **fixed** + widget test |
| D-AND-18 | P2 | Saved locale never restored; controller rebuilt per build | **fixed** + regression tests |
| D-AND-19 | P2 | Sign-out-everywhere used an expired access token | **fixed** + regression test |
| D-AND-20 | P2 | Release silently fell back to the debug key (`D-AND-02`) | **fixed** — task-level `verifyReleaseSigning`; debug builds unaffected; explicit opt-in verified |
| D-AND-21 | P2 | Release could ship OSM community tiles (usage-policy violation) | **fixed** — release fails closed without `SOFRA_TILE_URL` |
| D-AND-22 | P3 | Proximity server errors shown as network errors; no loading/empty state | **fixed** + tests |
| D-AND-23 | P3 | JVM crash dump inside `mobile/android` | **fixed** (removed) |
| D-AND-24 | P3 | k6 script lint warning | **fixed** — 0 warnings |
| D-AND-25 | P3 | iOS workflow left signing material, lacked analysis, allowed provisioning updates | **fixed** (static; not executed) |
| D-OPS-02 | P3 | Playwright gate hard-coded another checkout's paths | **fixed** — repo-relative, overridable |
| D-OPS-03 | P2 | Playwright env lacked `AUTH_MFA_ENCRYPTION_KEY` (503) and used an uninstalled `pg8000` driver | **fixed** — e2e 27/27 on a fresh DB |
| D-OPS-04 | P3 | Import-protection e2e used wrong relative depth/external paths | **fixed** |
| D-OPS-05 | P3 | Generated `e2e/artifacts/**` trace JS made `npm run lint` fail (2 955 problems) | **fixed** — ignored and removed; lint exit 0 |
| D-AND-16 | P3 | Android/iOS app-id mismatch and map user agent | open — owner decision |
| D-BE-01 | P2 | DB tests assert `current_database() = 'sofra_test'` | open — test-isolation debt |
| RISK-01 | P3 | Directory-wide gitleaks scan produced 36 noise findings | **resolved for the gate** — tracked-snapshot scan, 0 findings, two narrow fixture ignores |

Open critical/high defects: none. Phase remains **OPEN** for the product and
owner blockers listed in the audit report §11.

---

## 16. Remaining blockers (external or out of scope)

| Area | Status | Why |
| --- | --- | --- |
| Customer registration (client) | IMPLEMENTED (device-verified: unit/widget only) | real `/auth/register` + `/auth/verify-phone`; live OTP delivery still blocked below |
| Customer login / session / MFA (client) | IMPLEMENTED (unit/widget verified) | secure storage, single-flight refresh, rotation, MFA branch; signed-in device run still needs live OTP |
| WhatsApp OTP | BLOCKED | no provider credentials / approved sender and destination |
| SMS fallback | BLOCKED | no provider credentials |
| Payment provider | BLOCKED | no PSP account or keys |
| Order submission (client) | NOT IMPLEMENTED | `/orders` exists behind a test gate; client never calls it |
| Checkout | NOT IMPLEMENTED | no cart → order → payment flow in the app |
| Delivery address in search | IMPLEMENTED (widget-verified) | coordinates now reach `GET /catalog/search`; real permission prompts not yet exercised on hardware |
| Courier assignment / delivery tracking | NOT IMPLEMENTED | backend partner routes exist; no client, no dispatch UI |
| Customer profile | NOT IMPLEMENTED | — |
| Notifications (push) | NOT IMPLEMENTED | no FCM/APNs setup |
| Dashboard order management UI | NOT IMPLEMENTED | Next.js admin exists; orders screen not built |
| iOS CI execution | BLOCKED | no git remote / no pushed commit |
| Signed iOS / TestFlight | BLOCKED | paid Apple enrolment |
| Physical Android device | BLOCKED | none available on this host |
| Rank licensing | BLOCKED | no written permission |

---

## 17. Exact next actions

1. **Decide the client auth contract** (secure storage + refresh + MFA branch) and
   wire `AuthRepository` into `login_screen`/`register_screen`, or hide both
   screens before any beta (D-AND-11, D-AND-12).
2. **Clean the seeded catalogue names** («وجبة اطفال بيف») at the data source;
   the rendering layer no longer shows markup, but transliteration is data quality
   (D-AND-09 remainder).
3. **Owner: generate the upload keystore** following the Android report §13, set
   `android/key.properties` locally, rebuild with an `https://` base URL and confirm
   `apksigner` no longer reports `CN=Android Debug` (D-AND-02). No secret may be
   committed; the file is already git-ignored.
4. **Add a remote and push** when the owner is ready, then watch the first real
   `ios-simulator.yml` run (SwiftPM vs CocoaPods) before quoting CI as green.
5. **Update or delete the stale Maestro flows** so CI cannot silently run dead
   paths (D-AND-10).
6. **Set a caching policy** for public catalogue responses (D-SEC-01) if a CDN or
   reverse proxy will front the API.
7. **Keep `.gitleaksignore` current** — the 10 RFC 6238 fingerprints are the only
   accepted entries; add a fingerprint only after confirming a public test vector
   or documented example, never to silence a real finding.
8. **If uniform hardening headers on 500s are required**, wrap the ASGI app
   outside Starlette's `ServerErrorMiddleware` (D-AND-14); the response currently
   carries no sensitive detail, which is asserted by tests.
9. **When credentials exist**, provision them through the owner's secret store and
   repeat OTP/payment verification — nothing in this report covers a live send.
10. **Re-run this audit's commands after any client-auth change**; the current
    numbers are only valid for `4e50e74` + the working tree described in §3.

---

*Report generated 2026-11-16 22:02 (+03:00) and revised 2026-11-16 22:57 (+03:00)
after the draft-persistence / presentation / release-readiness pass; §6–§8, §11.1
and §15 carry the newer measurements, each with its own log. Every number comes
from an executed command; nothing was inferred from source reading alone except
the explicitly labelled "static" iOS checks.*
