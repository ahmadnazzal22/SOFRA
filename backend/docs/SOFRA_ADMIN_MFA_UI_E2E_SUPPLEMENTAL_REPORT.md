# SOFRA Admin MFA UI E2E — Supplemental Verification Report

Date: 2026-11-27  
Supplement to: `SOFRA_CREDENTIALS_PERMISSIONS_UI_FINAL_VERIFICATION_REPORT.md`

Repositories and baseline HEADs (unchanged):

- Canonical backend: `C:\dev\SOFRA` — `2c893c071228bc9effe8c988757d7cab1f0e11d3`
- Admin Dashboard: `C:\dev\SOFRA-admin-dashboard` — `1617fe5589cf243cf052e1ca7aafa8f41b312a00`
- Flutter app: `C:\dev\SOFRA-flutter-app` — `13a553378d0cc4dab8b93f07c8a4c1bd94d2a959`

Scope: close the previously recorded Admin MFA UI E2E gap using real Playwright Chromium tests against a disposable PostgreSQL cluster and the current canonical backend MFA contract. No backend application code, MFA/RBAC logic, migrations, production settings, shared data, bot code, or Flutter code was changed. No real administrator account, real TOTP secret, production credential, deployment, Git index operation, or destructive Git command was used.

## 1. Purpose and closure summary

This report supplements the prior verification report, which recorded `Admin MFA UI E2E` as an open environment/coverage gap. The gap is now closed:

- A real Admin MFA UI flow was added to the dashboard.
- A separate isolated MFA E2E harness and Playwright config were added.
- All 10 required scenarios pass in Chromium.
- The full existing Admin Playwright suite still passes: 32/32.

The prior report’s readiness labels remain authoritative unless explicitly supplemented here. This report does not claim operational activation, sandbox success, device verification, or production readiness.

## 2. Test environment and isolation

Two harness modes are provided by `e2e/e2e_harness.py` and `e2e/run-e2e-harness.mjs`:

| Mode | Database | Backend | Frontend | Command |
| --- | --- | --- | --- | --- |
| `default` | disposable `sofra_e2e` | integration backend lineage, offline migration/seed only, then Playwright webServer | random loopback dashboard port | `npm run test:e2e:isolated` |
| `mfa` | disposable `sofra_test` | canonical backend `C:\dev\SOFRA\backend` via ephemeral CORS wrapper | random loopback dashboard port | `npm run test:e2e:mfa` |

Isolation controls:

- A throwaway PostgreSQL 18 cluster is created with `initdb` on a random loopback port; only role `sofra` and one test database are created.
- Forbidden/shared ports `5432`, `55432`, and `55620` are excluded by `e2e_harness.py`.
- Default mode migrates from the integration lineage with `SOFRA_MIGRATION_DATABASE=sofra_e2e`, runs `seed_e2e_environment.py`, and imports the approved local restaurant dataset.
- MFA mode migrates the canonical lineage using Alembic’s supplied-connection path; this is required because the canonical migration target requires the database name to be exactly `sofra_test`.
- MFA mode sets `TEST_DATABASE_URL` and `SOFRA_TEST_DATABASE_NAME=sofra_test` because the canonical backend routes to the test database under `SOFRA_ENVIRONMENT=test`.
- The canonical backend has no browser-facing CORS middleware. `e2e/mfa_backend.py` wraps the unchanged FastAPI app with an ephemeral origin allow-list for the test dashboard only. No backend source file is edited.
- MFA signing, OTP, and encryption keys are generated per run and kept in the temporary cluster manifest, which is deleted on exit. No real key or live account is used.
- The integration backend cannot serve the MFA runtime here because `pydantic_ai` is not installed; installing it would touch the bot dependency surface and was intentionally not done.

## 3. Admin MFA UI implementation

The dashboard now understands the canonical login contract where an administrator receives `requires_mfa`, `challenge_token`, and `expires_in` instead of immediate tokens.

Implemented behavior:

- `lib/types.ts` — added `MfaChallengeResponse`, `MfaVerifyPayload`, and a union login response.
- `lib/partner.ts` — added `verifyMfa()` calling `POST /auth/mfa/verify`; login returns either normal tokens or an MFA challenge.
- `lib/mfa-session.ts` — stores the challenge token only in `sessionStorage` under `sofra.partner.mfaChallenge`; it is in-memory/session-scoped, single-use, and cleared on success or sign-out.
- `components/auth-provider.tsx` — `signIn()` returns `"authenticated"` or `"mfa-required"`; no access/refresh/session tokens are written before successful verification. `verifyMfa()` writes tokens only after the API accepts the code, then clears the challenge.
- `app/login/page.tsx` — routes to `/mfa` when a challenge is returned and does not navigate to the dashboard shell prematurely.
- `app/mfa/page.tsx` — new bilingual verification page with a six-digit code field, localized generic errors, and no raw API `detail` rendering.
- `components/app-shell.tsx` — anonymous users with a pending challenge are redirected to `/mfa`; without a challenge they go to `/login`. Protected content is not rendered while unauthenticated.
- `lib/errors.ts` — maps verification failures to safe localized keys for invalid code, rate limit, network failure, server unavailability, and generic failure.
- `lib/i18n.ts` — added Arabic/English MFA page and error strings.

## 4. Required MFA scenario coverage

`e2e/admin-mfa.spec.ts` contains exactly the 10 required scenarios. Each test resets test-only TOTP replay state through `e2e/mfa_db_control.py` so a fresh challenge is never rejected due to the previous test’s counter.

| # | Required scenario | Playwright test | Result |
| --- | --- | --- | --- |
| 1 | Admin login → MFA challenge | admin login routes to MFA challenge instead of the dashboard | PASS |
| 2 | Protected pages blocked pre-MFA | protected pages are blocked before MFA completes | PASS |
| 3 | Valid TOTP success | valid TOTP verifies and opens the dashboard | PASS |
| 4 | Invalid TOTP safe error / no access | invalid TOTP shows a safe error and grants no access | PASS |
| 5 | Expired challenge rejected | expired challenge is rejected by both UI and API | PASS |
| 6 | Consumed/replayed challenge rejected | consumed and replayed challenges are rejected | PASS |
| 7 | No valid session pre-MFA | no valid access or refresh session exists before MFA | PASS |
| 8 | API/network failure without internal detail | API and network failures expose no internal detail or session | PASS |
| 9 | No bypass via reload/direct path | reload and direct admin paths cannot bypass MFA | PASS |
| 10 | Non-admin login unaffected | non-admin sign-in remains unaffected by the MFA route | PASS |

Additional assertions include `requires_mfa=true`, `expires_in=300`, challenge-token shape, `/auth/me` returning 401 before verification, `/auth/refresh` failing before verification, and exactly one refresh session only after successful verification.

## 5. MFA E2E execution

Command:

```powershell
npm run test:e2e:mfa
```

Final result:

```text
[harness] disposable PostgreSQL on 127.0.0.1:52239/sofra_test
m20261126schedulercontrol (head)
[harness] schema migrated from the canonical MFA lineage
[harness] MFA Playwright suite: API 52249, dashboard 52250
10 passed (46.0s)
[mfa] artifact secret scan: clean
[harness] disposable PostgreSQL cluster on port 52239 removed
```

Full log: `C:\dev\SOFRA-admin-dashboard\e2e\artifacts\mfa-suite-final.log`.

Harness/test fixes required to reach this result were confined to the Admin Dashboard test surface: ephemeral CORS wrapper, `TEST_DATABASE_URL`, whole-process-tree termination on Windows, TOTP counter reset between tests, expiry control preserving the schema’s `expires_at > created_at` check, safe application-alert locator, and use of the real `/auth/me` endpoint for the no-session assertion. No backend or migration behavior was changed.

## 6. Full Admin Dashboard regression

Command:

```powershell
npm run test:e2e:isolated
```

Final result:

```text
[harness] disposable PostgreSQL on 127.0.0.1:49685/sofra_e2e
[harness] default Playwright suite: API 51487, dashboard 51488
32 passed (1.7m)
[harness] disposable PostgreSQL cluster on port 49685 removed
```

Full log: `C:\dev\SOFRA-admin-dashboard\e2e\artifacts\full-suite-final.log`.

The default Playwright config now derives webServer ports from `E2E_API_URL`/`E2E_APP_URL` instead of hard-coding `8010`/`3100`, and ignores `admin-mfa.spec.ts` so the two suites cannot target each other’s backend. Earlier transient menu/quality failures were caused by a stale Next dev process and mismatched ports, not by application defects; after process-tree cleanup and port derivation, all 32 tests passed.

Coverage remains: auth, branches, dashboard shell, import protection, insight permission gates and DTO allowlisting, menus/catalog, accessibility in both locales, and mobile/tablet responsive layout.

## 7. Static gates

Executed from `C:\dev\SOFRA-admin-dashboard` after the final test changes:

```text
npx tsc --noEmit → no output / exit 0
npm run lint     → clean / exit 0
npm run build    → successful; Next.js 16.4.5; 15 routes
```

The build output includes the new `/mfa` route alongside the existing dashboard routes. Logs: `e2e/artifacts/tsc-final.log`, `lint-final.log`, and `build-final.log`.

## 8. Security and secret-handling checks

- The generated TOTP secret and MFA encryption key were produced locally per run and existed only in the deleted temporary manifest/process environment.
- Playwright artifacts for the MFA suite have trace, screenshot, and video disabled (`playwright.mfa.config.ts`) to prevent verification codes from entering artifacts.
- Error handling renders localized generic messages only: invalid code, network failure, rate limit, unavailable, or generic. A mocked 503 body containing `INTERNAL-DETAIL-SENTINEL` was not rendered or retained by the UI.
- The harness auto-scan reported `[mfa] artifact secret scan: clean`.
- A supplemental keyword scan of `e2e/artifacts` for secret/token field names returned zero matches.
- No real TOTP code, real admin credential, shared database, production token, or bot/assistant dependency was used or exposed.

## 9. Cleanup and baseline preservation

Cleanup verified after the final runs:

- MFA cluster port `52239` and default cluster port `49685` were stopped and removed by the harness.
- Dashboard/API ports `52250`/`52249` and `51488`/`51487` are free.
- No harness-owned `node`, `uvicorn`, or `postgres` process remains. Port `5432` belongs to the pre-existing local PostgreSQL service and was not contacted by the harness.
- No `sofra-admin-e2e-*` temporary directory remains. Two log-only directories left by earlier failed runs were identified and removed.
- Final HEADs match the baseline HEADs listed above.

Change inventory:

- Admin Dashboard source/config additions/modifications are limited to the MFA UI, MFA E2E harness/specs, and E2E port/config fixes described in Sections 3 and 5–6.
- Generated test logs/artifacts were written only under `C:\dev\SOFRA-admin-dashboard\e2e\artifacts`.
- This report is the only file added under `C:\dev\SOFRA\backend\docs`.
- No backend application, MFA, RBAC, migration, bot, Flutter, or production-settings file was edited.
- Pre-existing uncommitted work in all repositories was preserved; overlapping files were extended without discarding prior edits.
- No Git `add`, `commit`, `push`, `reset`, `clean`, `checkout`, or `restore` was executed.

## 10. Closure labels and final judgment

Exact closure labels for this supplemental work:

```text
Backend MFA Verified = YES (unchanged)
MFA UI E2E Complete = YES
Admin Dashboard E2E Regression = YES
Production Ready = NO
```

Supporting labels (unchanged unless noted):

```text
Local Verified — Admin Dashboard = YES (extended by this report)
Browser/E2E Verified — Admin = YES (extended to MFA UI)
Device Verified — Android / physical device = NO
PayTabs Sandbox Verified = NO
Operationally Activated = NO
```

`MFA UI E2E Complete = YES` is earned because all 10 required scenarios passed against the current canonical backend contract on an isolated disposable database. `Admin Dashboard E2E Regression = YES` is earned because the full 32-test suite passed afterward. `Backend MFA Verified` remains unchanged: this supplemental task did not rerun or alter backend tests/code. `Production Ready` remains `NO`; local browser verification does not imply sandbox validation, credential activation, device verification, or deployment readiness.
