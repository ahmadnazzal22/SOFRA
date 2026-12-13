# OpenCode D-17 — E2E Harness Lineage Alignment Closure Report

**Date:** 2026-11-28  
**Starting point:** [OPENCODE_FINAL_OWNERSHIP_CLOSURE_REPORT.md](./OPENCODE_FINAL_OWNERSHIP_CLOSURE_REPORT.md)  
**Referenced reports:** [Remaining E2E / Cross-System Integration Closure](./OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md), [Final E2E Stability](./OPENCODE_FINAL_E2E_STABILITY_REPORT.md), [Owner Decisions Implementation](./OPENCODE_OWNER_DECISIONS_IMPLEMENTATION_REPORT.md), [Loyalty Review / Phone Reveal Gap Closure](./OPENCODE_LOYALTY_REVIEW_PHONE_REVEAL_GAP_CLOSURE_REPORT.md).

## 1. Root Cause

### What “Harness Lineage Alignment” means here

It means that the database schema and seed source prepared by the E2E harness must match the ORM/schema expectations of the backend that Playwright actually starts.

In this repository:

- `playwright.config.ts:22` sets `BACKEND_DIR` to `C:\dev\SOFRA-admin-dashboard\backend`; the `webServer` at `:67–83` starts the **Admin Dashboard backend**.
- `e2e/e2e_harness.py:39–41` defines `INTEGRATION_BACKEND = C:\dev\SOFRA\.worktrees\integration\backend`.
- `migrate_integration()` at `:208–222` runs Alembic from that integration backend.
- `seed_default_environment()` at `:239–281` seeds and imports the dataset using scripts from that integration backend.
- `run_default_suite()` at `:422–442` then runs the normal `npm run test:e2e` with `E2E_DATABASE_URL`, API/app URLs and Python path overridden to the disposable environment.

So D-17 described a real structural difference: **integration-lineage schema/seed source + Admin Dashboard backend application code**.

### Why that combination is correct, not a product defect

The Admin Dashboard backend’s own Alembic lineage is not self-sufficient for its current ORM. It contains only `c20261110auth` and `c20261111invotp`. A disposable probe showed:

- `alembic upgrade head` in the Admin Dashboard backend succeeds (`exit=0`).
- `scripts/seed_e2e_environment.py` then fails with `psycopg.errors.UndefinedColumn: column stores.test_data_key does not exist`.

The dashboard models expect columns such as `stores.test_data_key` and catalog provenance columns (`brands.source_key`, `branches.source_key`, etc.). Those are supplied by the integration lineage, specifically migrations `d20261114_zarqa_test_catalog.py` and `d20261117_catalog_import_provenance.py`.

Therefore the integration lineage is not an accidental mismatch; it is the schema source that actually matches the Admin Dashboard ORM. The remaining gap was an **evidence/definition gap**, not a reproduced harness failure or application defect.

### Why D-17 remained `BLOCKED` after `39 passed / 0 failed`

The clean E2E stability run proved that the suite is stable, and the final stability report explicitly stated that it did **not** close `D-17`. The earlier closure reports treated “integration lineage vs dashboard webServer” as an unresolved structural mismatch requiring a harness-owner decision. No direct evidence had been recorded showing that:

1. the dashboard backend’s own Alembic lineage is incomplete; and
2. the integration lineage is the required schema source; and
3. the default Playwright config and the isolated wrapper produce the same result on that lineage.

That direct evidence is now recorded in §§5–6.

## 2. Ownership

- The harness files involved — `package.json`, `playwright.config.ts`, `e2e/e2e_harness.py`, `e2e/run-e2e-harness.mjs` — are inside `C:\dev\SOFRA-admin-dashboard`, which prior reports classify as OpenCode-owned Admin Dashboard scope.
- The integration worktree backend at `C:\dev\SOFRA\.worktrees\integration\backend` was **read/used as a schema and seed source only**. No file there was modified.
- No Bot/Qoder, Freebuff/Finance/Scheduler/PayTabs/Refund/COD, MFA/Auth foundation, canonical backend or production/shared database file was touched.

**Conclusion:** the D-17 investigation and closure decision are within OpenCode ownership. No other owner’s files required modification.

## 3. Changes Made

**No repository code, configuration, assertion, timeout, retry or application behavior was changed.**

Two temporary verification scripts were created outside the repositories:

- `C:\Users\ahmad\AppData\Local\Temp\opencode\verify_d17_dashboard_lineage.py`
- `C:\Users\ahmad\AppData\Local\Temp\opencode\run_default_e2e_isolated.py`

The only repository file created for this task is this report. No assertion was weakened, no timeout was raised, no retry was added, and no test was skipped.

## 4. Exact Test Commands

Run from `C:\dev\SOFRA-admin-dashboard`:

```powershell
npm run test:e2e:isolated
```

Default Playwright config against a disposable integration-lineage database, via the temporary script outside the repositories:

```powershell
& 'C:\dev\SOFRA\.venv\Scripts\python.exe' 'C:\Users\ahmad\AppData\Local\Temp\opencode\run_default_e2e_isolated.py'
```

Dashboard-only schema probe, also outside the repositories:

```powershell
& 'C:\dev\SOFRA\.venv\Scripts\python.exe' 'C:\Users\ahmad\AppData\Local\Temp\opencode\verify_d17_dashboard_lineage.py'
```

The second script performs the same setup as `e2e_harness.py::run_default_suite()`, then invokes the unmodified default config through `npm run test:e2e` with ephemeral environment overrides. No plain default run was attempted without overrides because its configured `127.0.0.1:55432/sofra_e2e` is an externally prepared database and shared/production access is prohibited.

## 5. Before / After Results

| Check | Before this investigation | After this investigation |
|---|---|---|
| D-17 status in [Final Ownership Closure](./OPENCODE_FINAL_OWNERSHIP_CLOSURE_REPORT.md) | `BLOCKED`: “Harness lineage alignment remains a harness-owner action.” | `PASS`: alignment directly verified; no application defect found. |
| Isolated harness (`npm run test:e2e:isolated`) | `39 passed / 0 failed` in the prior stability run. | Fresh run: `39 passed (1.9m)`; affected `auth.spec.ts:55` passed in `1.8s`; disposable cluster on port `57728` removed. |
| Default Playwright config on isolated DB | Not previously executed with ephemeral overrides; D-17 therefore lacked direct evidence. | `39 passed (1.8m)`; affected `auth.spec.ts:55` passed in `2.2s`; disposable cluster on port `54779` removed. |
| Dashboard-only Alembic lineage | Assumed by D-17 wording to be the desired alignment target. | `alembic upgrade head` succeeded but seeding failed: `UndefinedColumn: column stores.test_data_key does not exist`. Dashboard-only lineage is not E2E-complete. |
| Consistency between harness modes | Not proven. | Both modes produced `39 passed / 0 failed` on separate disposable clusters using the same integration-lineage schema. |

## 6. Evidence

### 6.1 Source-level evidence

| File | Evidence |
|---|---|
| `playwright.config.ts:22–23`, `:67–90` | WebServer starts the Admin Dashboard backend and Next app; DB/API/app URLs come from E2E environment overrides. Timeouts remain `180_000`/`300_000` for server readiness and `60_000`/`10_000` for tests/expects; `retries: 0`. |
| `e2e/e2e_harness.py:39–41` | Explicit constants for canonical, integration and dashboard backends. |
| `e2e/e2e_harness.py:208–222` | `migrate_integration()` runs Alembic from the integration backend and prints “schema migrated from the integration lineage”. |
| `e2e/e2e_harness.py:239–281` | `seed_default_environment()` uses integration-backend seed/import scripts. |
| `e2e/e2e_harness.py:422–442` | `run_default_suite()` launches the normal `npm run test:e2e` with disposable env overrides. |
| `backend/migrations/versions/c20261110_auth_foundation.py`, `c20261111_invitation_otp.py` | Admin Dashboard backend’s own Alembic history covers only auth/invitation foundation. |
| Integration `d20261114_zarqa_test_catalog.py`, `d20261117_catalog_import_provenance.py` | Supply `test_data_key` and `source_key` columns required by the dashboard ORM and import assertions. |
| [Final E2E Stability §5](./OPENCODE_FINAL_E2E_STABILITY_REPORT.md) | Explicitly did not close `D-17`; only the timing symptom was superseded. |

### 6.2 Run-level evidence

- Isolated harness output: `[harness] schema migrated from the integration lineage`, `[harness] E2E accounts and imported dataset seeded`, `39 passed (1.9m)`, cluster removed.
- Default config output: same lineage/seed lines, `[d17] running DEFAULT Playwright config ... against the disposable database`, `39 passed (1.8m)`, cluster removed.
- Dashboard-only probe: `alembic upgrade head: exit=0`; `seed_e2e_environment.py: exit=1` with `psycopg.errors.UndefinedColumn: column stores.test_data_key does not exist`.

## 7. Remaining Blockers

**None for D-17.** The structural difference is intentional and validated: the Admin Dashboard application code runs against the integration-compatible schema that its ORM requires, and both harness modes produce identical passing results on disposable databases.

Scope note, not a D-17 blocker: the plain `npm run test:e2e` command still expects an externally prepared `sofra_e2e` database at `127.0.0.1:55432` unless environment overrides are supplied. It was not run in that unsupported form because shared/production access is forbidden. The supported isolated harness supplies the database and was verified twice.

No remaining evidence gap, timeout change, retry, skipped test, weakened assertion or application-behavior change was introduced.

## 8. Final Verdict

**`PASS` — D-17 is closed.**

The alignment is proven, the default and isolated harnesses are consistent (`39 passed / 0 failed` each), and no code change was required. Production readiness remains outside this closure decision and is unchanged. No Git operation was executed; all existing files and pre-existing changes were preserved.
