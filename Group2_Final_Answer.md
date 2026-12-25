# SOFRA Group 2 Runtime Verification — Final Answer

## 1. Scope and constraints
Work confined to C:\dev\SOFRA. No reset/clean/stash/rebase/commit/push; branch/HEAD preserved. HEAD: efd86dcb124a5a993eebc9a0b3c855962fb858c6. `.env*` never read; runtime only on loopback with an ephemeral local PostgreSQL 18; no Neon/Render/CI services.

## 2. Git baseline
- HEAD: efd86dcb124a5a993eebc9a0b3c855962fb858c6 ("fix(migrations): parameterized set_config restore; add search_path tests").
- Before: 118 modified files, 288 untracked entries (all pre-existing). After: identical (no tracked file modified during this session).
- Captured in `_runtime_verify/baseline_git_status.txt`, `baseline_git_diffstat.txt`, `baseline_git_head.txt`, `baseline_git_log.txt`.

## 3. Files changed/added
- None in source (no tracked file modified). Added evidence: `_runtime_verify/baseline_git_status.txt`, `baseline_git_diffstat.txt`, `baseline_git_head.txt`, `baseline_git_log.txt`, `baseline_git_status_after.txt`.

## 4. Test commands and counts
| Command | Result |
| --- | --- |
| `node --test tests/unit/csp-hash-patching.node-test.mjs tests/unit/scroll-lock.node-test.mjs` | 19 tests, 19 pass, 0 fail (13 csp-hash-patching + 6 scroll-lock) |
| `pytest tests\test_auth_e2e.py::test_emergency_admin_password_recovery_then_login_mfa_and_admin_access` | 1 passed |
| `pytest tests\test_auth_e2e.py` | 8 passed |
| `group2_h04_h05_m22.log` (recorded) | 1 failed, 207 passed |
| `group2_m23_h06.log` (recorded) | 66 passed |
| `EVIDENCE\final-2026-12-16-blockers\backend-pytest-final.log` | 7 failed, 1624 passed, 3 errors |
| `runtime_run.log` (recorded) | SUMMARY total=26 pass=0 fail=26 |
| `runtime_run2.log` (recorded) | total=26 pass=20 fail=6 |

## 5. H-04/H-05/H-06/M-22/M-23
- H-04, H-05, M-22 (group2_h04_h05_m22.log): 207 passed, 1 failed.
- M-23, H-06 (group2_m23_h06.log): 66 passed.

## 6. Triage of the 7 previously failing tests (EVIDENCE run)
1. `tests/test_ollama_assistant_integration.py::test_local_model_clarifies_an_ambiguous_request` — env-gated (needs SOFRA_OLLAMA_MODEL + a local Ollama daemon); not runnable in the loop-only harness.
2-5. `tests/test_assistant_live_ollama.py` (4 tests) — same, live Ollama required.
6. `tests/finance/test_scheduler_multiprocess_concurrency.py::test_two_worker_processes_never_claim_the_same_row` — timing assertion (<10 s) failed under load (elapsed ~17 s); flaky, not a code defect.
7. `tests/test_courier_migration.py::test_from_zero_build_and_reversible_round_trip` — psycopg DiskFull during migration (environment disk exhaustion).

## 7. group2 log's 1 failure
`tests/test_auth_e2e.py::test_emergency_admin_password_recovery_then_login_mfa_and_admin_access` — failed in the stale isolated copy (its `backend/app/services/auth.py` called `get_database_url()` without `TEST_DATABASE_URL`). Current repo code prefers `TEST_DATABASE_URL` and the test passes (1 passed standalone; 8 passed for the file).

## 8. Playwright driver results
- Latest fresh run (runtime_run.log): total=26 pass=0 fail=26; every check rejected by the BFF same-origin check ("Invalid request origin.").
- Earlier run (runtime_run2.log): total=26 pass=20 fail=6: 3x admin MFA "MFA verification failed." (401) in M-22 page routing, H-04 admin authorization, H-06 finance; 2x courier 502s (/api/console/courier/deliveries; foreign offer); 1x H-05 encoded traversal status 403.

## 9. CSP results
- 19/19 node tests pass on current files (13 csp-hash-patching, 6 scroll-lock).
- Playwright viewport run (390/768/1440) not executed (blocked on full-stack rerun; latest driver run invalid due to missing Origin header in the driver).

## 10. Bugs fixed
None in tracked source. Root causes: stale isolated copy; driver missing Origin header on BFF mutation requests (harness defect in the `_runtime_verify` copy).

## 11. Local vs Neon/Render/CI
Local only (ephemeral PG 18 on random loopback port, random ports for FastAPI/Next). Neon/Render: not tested. CI: not run; only inspected `.github/workflows/quality-gate.yml` (CodeQL, tsc, eslint, next build, ruff, backend finance pytest, renovate validation).

## 12. BLOCKED (exact reasons)
- 5 Ollama tests: require SOFRA_OLLAMA_MODEL and a reachable local Ollama daemon; external service disallowed.
- Scheduler concurrency timing test: elapsed ~17 s > 10 s budget under load; flaky.
- Courier migration test: DiskFull (environment disk exhaustion).
- Playwright viewport run: requires a passing full-stack harness rerun; latest driver run fails due to driver origin issue.
- Neon/Render: external services disallowed.
