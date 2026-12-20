# OpenCode Final E2E Stability Verification Report

**Date:** 2026-11-28  
**Scope:** limited final verification of the single remaining Admin E2E sign-in timing failure recorded in `backend/docs/OPENCODE_REMAINING_E2E_INTEGRATION_CLOSURE_REPORT.md`.  
**Final classification:** `NO CODE CHANGE REQUIRED`.

## 1. Question verified

The remaining failure was:

- Test: `e2e/auth.spec.ts:55` — `partner authentication › an expired token is cleared and the visitor returns to sign-in`
- Failure point: `e2e/helpers.ts:37` — `await page.waitForURL((url) => !url.pathname.startsWith("/login"));`

The required distinction was:

1. a real application race condition;
2. an insufficient test wait; or
3. a test-environment/service issue.

No code, timeout, retry, assertion or harness file was changed during this verification.

## 2. Evidence compared

| Run | Context | Result | Relevant detail |
|---|---|---|---|
| Prior full Admin E2E (from closure report) | Ran while the long full backend pytest suite was also active | `38 passed / 1 failed` | Only failure was the `auth.spec.ts:55` sign-in timeout at `helpers.ts:37`. The page snapshot remained on `/login` with both fields filled and no visible credential error. The `Required` text was confirmed to be `Field`'s screen-reader-only marker in `components/ui.tsx:95`, not a validation alert. |
| Focused isolated rerun | Temporary harness script outside the repositories, same isolated E2E pattern, exact test selected with `--grep "expired token"` | `1 passed (10.3s)` | The same `signIn()` helper, same account and same assertions passed with no code change. |
| Clean full Admin E2E rerun | `npm run test:e2e:isolated`; disposable PostgreSQL on port `50452`; no known concurrent heavy suite | `39 passed (1.9m)` | The affected case passed in `2.1s`; all 39 default E2E cases passed. The harness removed the disposable cluster after completion. |

The clean rerun command used `node e2e/run-e2e-harness.mjs default` and started the API on port `53824` and the dashboard on port `53825`. It contacted no shared or production database.

## 3. Root-cause assessment

### Not a proven application race condition

The same sign-in path passed:

- in adjacent Dashboard E2E cases during the older full run;
- in the focused isolated rerun of the exact failing case; and
- in a clean full rerun with all 39 tests passing.

No application behavior changed between those runs. The failing page snapshot showed the login form still populated, not a partially completed redirect, an MFA branch, a validation error, or a contradictory authenticated state. A deterministic product race would be expected to reproduce under the same isolated harness; it did not.

### Not an insufficient-wait defect in the test

`e2e/helpers.ts:37` still uses the existing `page.waitForURL(...)`. `playwright.config.ts` remains unchanged:

- `timeout: 60_000`
- `expect: { timeout: 10_000 }`
- `workers: 1`
- `retries: 0`

The affected case completed in `2.1s` in the clean full run and `10.3s` in the focused rerun. No evidence showed that a correct redirect completed just after a too-short assertion window. No timeout was raised and no retry was introduced.

### Best-supported cause: test-environment/service load

The only observed failure occurred while a long, CPU/database-heavy backend suite was running concurrently. Under that load, the sign-in request/redirect did not complete before the existing wait expired. With no competing heavy suite, the same full suite passed completely. This makes the failure an environmental/timing effect of service load, not a proven Admin Dashboard defect.

The earlier Playwright trace artifact was overwritten by the focused rerun, so it was not available for this final comparison. The available run outputs, unchanged source/config, and clean full rerun are sufficient to classify the symptom without inventing a product fix.

## 4. Actions taken

- No application code changed.
- No E2E assertion, selector, timeout or retry changed.
- No service was deployed, activated or restarted outside the disposable harness lifecycle.
- No shared, staging-with-real-data or production database was used.
- No Finance, Scheduler, Bot, MFA/Auth foundation or previously closed component was modified.
- No Git operation was executed; repository state was not altered except for the creation of this requested report.

## 5. Effect on prior classifications

This verification supersedes only the sign-in **timing symptom** previously recorded as `D-19` / `E-02`–`E-04` / `E-07` in the closure report: a clean full rerun now proves the current suite stable without a code change. It does not reopen or close `D-17`, whose separate harness-lineage alignment remains an owner action. Production readiness remains outside the scope of this verification and is not changed by it.

## 6. Conclusion

The failure did not reproduce in an isolated focused run or in a clean full E2E run. There is no evidence of an application race condition or an insufficient test wait requiring an owned fix. The supported cause is test-environment/service load during the original overlapping run.

**Final classification: `NO CODE CHANGE REQUIRED`.**
