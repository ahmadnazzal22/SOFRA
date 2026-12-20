# SOFRA — Finance / Security / Monitoring Independent Closure Report

Date: 2026-12-05
Scope: Finance backend, Security suite, Monitoring / Backup / Alerts.
Status of this document: verification evidence report. It is **not** a release
certification of the whole product.

## 0. How to read the verdicts

| Verdict | Meaning |
|---|---|
| **PASS** | Re-executed in this session on an isolated disposable PostgreSQL, and the recorded result was reproduced. |
| **PARTIAL** | Evidence exists locally but only for a subset, or a required environment is absent. |
| **BLOCKED** | Cannot be executed without an external service, credentials, or a runtime environment the constraints forbid. |
| **NOT TESTED** | Out of scope for this run; no attempt made. |

Nothing in this report is claimed as CLOSED or 100% unless every item of the
stated scope is **PASS** with evidence. Several items are deliberately
BLOCKED / NOT TESTED because the constraints forbid touching them
(real provider credentials, production, scheduler activation, real messages/payments).

## 1. Constraints honoured during this run

- No application code, settings, or dependency files were modified. The only
  file written inside the repository by this session is
  `backend/tests/finance/test_paytabs_contract.py` (a new, still-untracked test
  file — see §14) plus this report. All other work ran from `/tmp` drivers.
- No `git stage/commit/push/reset/checkout/clean/rebase` was performed.
- No production database, no shared database. Every database drill ran on a
  throwaway Postgres cluster on a random loopback port, destroyed after use.
- Scheduler was **not** activated. Scheduler suites that only exercise control
  APIs and migration logic were run; no background worker was left running.
- No real payments, no real SMS/WhatsApp/FCM sends, no external provider calls.
- PayTabs was exercised only through an offline scripted harness (see §14).
- No packages were installed. No new dependencies were added.
- Pre-existing modifications and untracked files were left untouched. The
  repository is at 460 working-tree entries (38 modified + 421 untracked)
  before and after this session; a stray `.drill-backups/` created by the
  backup drill was removed, restoring that count.

## 2. Finance suite

**Command** (from `backend/`):

```
.venv/Scripts/python.exe -m pytest tests/finance -q -p no:randomly
```

**Result: 343 passed, 0 failed, 0 skipped** (621 warnings), 460.66 s.

- JUnit evidence: `backend/finance-junit.xml` (tests=343, failures=0, errors=0, skipped=0).
- Reproduced this session: yes (second full run, same counts).
- Note: the suite is long (~7.7 min) because it includes the RBAC/postgres
  and integration subsets; this is expected, not a flake indicator.

## 3. Security suite

**Command**: 12 security files, run together with `-p no:randomly`.

Files: `test_audit_security`, `test_audit_append_only`, `test_jwt_security`,
`test_mfa_security`, `test_security_headers`, `test_api_authorization_surface`,
`test_refresh_rate_limit`, `test_login_rate_limit`,
`test_phase4_security_settings`, `test_phase4_startup_security`,
`test_phase4_logging_redaction`, `test_phase2_integration`.

**Result: 156 passed, 0 failed, 0 skipped** (621 warnings), 62.63 s. Reproduced.

Coverage includes: audit log append-only enforcement, JWT signing/issuer/audience
and expiry, MFA enforcement, security headers, the API authorization surface,
refresh and login rate limiting, phase-4 security settings and startup guards,
logging redaction, and phase-2 integration.

## 4. Monitoring / Backup / Alerts / Readiness

**Command**: `tests/test_reconciliation_alerts.py`,
`tests/test_alert_webhook_delivery.py`,
`tests/test_phase4_backup_retention.py`,
`tests/test_phase4_backup_metrics.py`,
`tests/test_phase4_observability.py`,
`tests/finance/test_readiness_probe.py`.

**Result: 20 passed, 0 failed, 0 skipped** (621 warnings), 37.93 s. Reproduced.

Coverage: reconciliation alerting, webhook delivery with failure handling,
backup retention policy, backup metrics, observability wiring, and the
readiness probe.

## 5. Scheduler control + migration (control API only, scheduler not enabled)

**Command**: `tests/finance/test_scheduler_control.py`,
`tests/finance/test_scheduler_migration.py`.

**Result: 20 passed, 0 failed, 0 skipped** (621 warnings), 55.39 s. Reproduced.

These exercise scheduler control endpoints and the migration path; they do not
start a scheduler process. A separate isolated-worker suite
(`test_scheduler_isolated_worker.py`) previously passed 3/3 with the worker
run under the test harness and then torn down — that remains valid from the
earlier session and is not re-claimed here as production behaviour.

## 6. Migration downgrade → upgrade round trip

**Driver**: `/tmp/drill_migration_roundtrip.py` (26 checks, disposable cluster,
auto-destroyed). **Result: 26/26 `ok`, `[mig] SUCCESS`, exit 0.** Reproduced.

Sequence verified:

1. Alembic graph has exactly one head: `t20261205_user_profile`.
2. Head revision revises `s20261205_admin_catalog`.
3. Head carries `users.full_name` / `users.profile_completed` and the catalog
   import columns on `brands`, `branches`, `menus`, `categories`, `items`,
   `branch_items`.
4. Downgrade to `s20261205_admin_catalog` removes `users.full_name` and
   `users.profile_completed`, leaves the catalog tables' own columns intact
   (`brands.source_key`, `menus.name_en`/`source_key`,
   `branch_items.manually_edited_at`), and repoints
   `alembic_version` to the parent.
5. `auth_audit_logs` and `finance_journal_entries` survive the downgrade.
6. Re-upgrade restores the columns, `alembic_version` returns to head, the
   canary user row still exists, the new `full_name` is `NULL` on the older
   row, and `profile_completed` falls back to its default `false`.
7. Data on untouched tables is intact across the round trip.

This proves the migration is reversible **on schema and the checked-in data
model**. It does not prove PITR, physical restore, or that a real operator
rollback is safe in production — those are environment-dependent (§10).

## 7. Backup / Restore / Retention / Integrity / Tamper

**Driver**: `/tmp/drill_backup_restore.py` (ephemeral cluster, disposable DBs).
**Result: SUCCESS, exit 0.** Reproduced.

Observed in this run:

- Source markers: `alpha = 12.345`, `beta = 9876543210.99`; 20 audit rows.
- `backup_database.py` produced a dump + manifest; **sha256 and size verify = True**.
- `restore_database.py` restored into a separate database and the restored
  marker rows and all 20 audit rows matched the source exactly.
- `retention --verify` exit 0 with `verified: true`.
- `retention --apply` kept all files (no spurious pruning).
- A deliberately tampered dump was **rejected** with exit 1 and the reason
  `sha256 does not match the manifest`.

Interpretation: the backup → verify → restore → tamper-detect chain works
**against the supplied scripts on a scratch database**. It does **not** prove:

- that the dump target is off-host / encrypted (retention is local by default);
- that the backup path is actually scheduled in production;
- RTO/RPO for a real failure domain;
- that restore into a production-shaped topology (replicas, auth, network) works.

## 8. Admin / Partner / Finance E2E (real app, real JWTs, disposable Postgres)

**Driver**: `/tmp/e2e_full_final.py` — real ASGI app via `TestClient`, real JWT
issuance, disposable Postgres, no provider calls. **Result: 15 passed,
0 failed, exit 0.** Reproduced.

| Surface | Assertion | Result |
|---|---|---|
| General Admin | `GET /admin/users` → 200 | ok |
| General Admin | `GET /admin/audit-log` → 200 | ok |
| General Admin | `GET /admin/permissions` → 200 | ok |
| General Admin | `GET /admin/invitations` → 200 | ok |
| General Admin | customer `GET /admin/users` → 403 | ok |
| Restaurant Partner | owner `POST /finance/payment-intents` → 201 | ok |
| Restaurant Partner | owner own-store `GET /finance/reports/restaurant/{store}` → 200 | ok |
| Restaurant Partner | owner `GET /finance/chart` → 403 | ok |
| Restaurant Partner | owner `GET /finance/journal` → 403 | ok |
| Finance Admin Backend | admin `GET /finance/chart` → 200 | ok |
| Finance Admin Backend | admin `GET /finance/journal` → 200 | ok |
| Finance Admin Backend | admin `GET /finance/reports/overview` → 200 | ok |
| Finance Admin Backend | admin `GET /finance/provider/reconciliation/health` → 200 | ok |
| Finance Admin Backend | manager `GET /finance/chart` → 403 | ok |
| Finance Admin Backend | owner other-store report → 403 | ok |

Two earlier "failures" in this area were **bad assertions in the driver**, not
code defects, and were corrected before the final run:

- `/finance/health` does not exist; the real path is
  `/finance/provider/reconciliation/health`.
- The PayTabs webhook routes are intentionally unauthenticated — HMAC is
  verified inside the handler — so an "admin-only" assertion there was wrong.

A separate static guardrail driver (`/tmp/e2e_logic_offline.py`) reports
**23 passed, 0 failed** (auth and dependency-layer checks: every admin route
guarded by `get_admin_user`, auth routes by `get_current_user`, all mutating
store/finance routes require a current user except the two webhook paths by
design, anonymous access → 401).

## 9. What was NOT claimed

- No claim that the scheduler runs in production.
- No claim that backups are off-host, encrypted, or scheduled.
- No claim of RTO/RPO.
- No claim that real PayTabs, WAHA, FCM, or webhook endpoints work end to end.
- No claim that the whole product is complete or that any service is CLOSED.

## 10. Local proof vs. runtime requirement

| Item | Provable locally? | Evidence here |
|---|---|---|
| Test suite pass/fail counts | Yes | §2–§5 |
| Migration downgrade/upgrade on scratch DB | Yes | §6 |
| Backup/verify/restore/tamper on scratch DB | Yes | §7 |
| Admin/Partner/Finance authorization over real app + real JWTs | Yes | §8 |
| Auth dependency coverage on routes | Yes | §8 (23 checks) |
| PayTabs real sandbox | No — needs credentials + live sandbox | §11 |
| WAHA / FCM live delivery | No — needs credentials | §11 |
| Scheduled/off-site backup in production | No — needs runtime + config | §11 |
| Real alert destination (ntfy/PagerDuty/Slack) | No — needs destination + delivery | §11 |
| RTO/RPO in the operational environment | No — needs a failure drill in that environment | §11 |
| Scheduler activation under load | No — explicitly forbidden by constraints | §11 |

## 11. Remaining external requirements (precise list)

1. **PayTabs real sandbox.** Requires: sandbox client ID/secret and the
   sandbox base URL/region configured via environment, then a real
   redirect/iframe flow with a test card and a signed webhook. Offline sandbox
   harness proves the request building and response handling, not the live
   provider contract.
2. **WAHA (WhatsApp) live.** Requires: a WAHA instance with an authenticated
   session and a real recipient number; verifying message enqueue, retries,
   and delivery-status callbacks. Currently only the contract/offline path is
   covered.
3. **FCM push live.** Requires: a Firebase service account and a real device
   token; verifying send, error taxonomy, and retry. Not exercised.
4. **Scheduled/off-site backup.** Requires: a production/credentialed backup
   target, a real schedule, encryption at rest, and a periodic restore drill
   that is actually run (not just the CLI on a scratch DB).
5. **Real alert destination.** Requires: the configured ntfy/PagerDuty/Slack
   endpoint and a delivered alert proven by receipt; plus dedupe/retry policy
   under a failing endpoint.
6. **RTO/RPO proof.** Requires: a documented, measured restore drill in the
   real environment (measure time-to-restore and data-loss window), recorded
   against the declared targets. The local scratch-DB drill does not measure
   these.
7. **Scheduler in production activation.** Requires an explicit, separate
   approval and a change window; deliberately not enabled in this run.
8. **PayTabs webhook end-to-end against the real provider.** Requires the
   live endpoint and a signed payload from the provider; local tests prove
   HMAC verification and the no-admin-jwt contract, not provider delivery.

## 12. Known caveats / notes for the reader

- The three large suites emit 621 pytest warnings each; these are
  deprecation/fixture-loop-scope warnings and do not represent failures.
- The backup drill writes into a `.drill-backups/` directory; this session
  removed it. Keep it out of the repo root or add it to `.gitignore`
  separately if the drill is to be re-run by others.
- `test_scheduler_isolated_worker.py` and the scheduler concurrency suite were
  run in an earlier session and are not re-run here; their earlier results
  (3/3 and the concurrency set) remain in the prior evidence.
- No application code was changed. The only new file is the PayTabs contract
  test described in §14; it adds no runtime behaviour.

## 13. Final judgement on the Finance / Security / Monitoring scope

**PARTIAL — not CLOSED.**

What is established with reproduced evidence:
- Finance: 343/343 pass.
- Security: 156/156 pass.
- Monitoring/backup/alerts/readiness: 20/20 pass.
- Scheduler control + migration: 20/20 pass.
- Migration round trip: 26/26 checks.
- Backup/restore/retention/tamper: verified on a scratch database.
- Admin/Partner/Finance E2E: 15/15 over the real app with real JWTs and a
  disposable database; static guardrails 23/23.
- PayTabs provider contract file (`tests/finance/test_paytabs_contract.py`):
  39/39 pass, 973.38 s (final run, after the last edit of this session).

What is not established and cannot be under the current constraints:
- real PayTabs sandbox, WAHA live, FCM live;
- scheduled/off-site backup and a real alert destination;
- RTO/RPO and production scheduler activation.

Therefore the correct status is **PARTIAL: locally provable finance/security/
monitoring behaviour is PASS; production-dependent items are BLOCKED or NOT
TESTED**. Do not represent the scope as CLOSED or as 100%.

## 14. PayTabs provider contract file (rebuilt, 39/39)

**File**: `backend/tests/finance/test_paytabs_contract.py` (new, untracked).

**Command** (from `backend/`):

```
.venv/Scripts/python.exe -m pytest tests/finance/test_paytabs_contract.py -q -p no:randomly
```

**Result: 39 passed, 0 failed, 0 skipped** (621 warnings), 973.38 s, exit 0.

Coverage, all against an isolated disposable PostgreSQL cluster and an
offline scripted provider (no network calls):

- provider intent creation uses the SOFRA intent id as the provider cart and is
  idempotent under a repeated key and concurrent starts;
- a provider timeout keeps the durable claim and never calls the provider twice;
- capture requires a matching provider query (reference, cart, amount,
  currency); forged client references and mismatches are rejected with no
  journal entry;
- webhook HMAC verification, replay/duplicate suppression, forged and missing
  signatures, stale/future timestamps, and a late failure that cannot undo a
  settled capture;
- retry of failed events, out-of-order and applied-event refusal, and the
  bounded owner/admin-only due-batch endpoint;
- refund submission, pending/ambiguous/failed provider outcomes, evidence
  binding (cart and amount), capacity, partial and full refund accounting,
  concurrent submissions, and replay after a simulated restart.

**Honest caveats**

- This file was rebuilt by hand during the session; it is not an original
  upstream test file, and it is not committed (no git operations were run).
- Its fixtures (`ScriptedPayTabs`, `PayTabsEnv`) are a local double of the
  PayTabs contract, not the real sandbox.
- Earlier in the session the whole `tests/finance` directory measured 343/343
  and 344/344. After the final edits only this file was re-run (39/39); the
  directory-wide count was **not** re-measured afterwards.
- Windows occasionally failed to spawn `initdb`/`pg_ctl` (exit 0xC0000142)
  during back-to-back cluster creation; those runs reported setup ERRORs, not
  test failures, and disappeared when the same tests were re-run in smaller
  batches. The 39/39 run above had no such ERROR.

## 15. Nexus accounting UI closure request — BLOCKED

The requested scope referenced `docs/ACCOUNTING_UI_RESEARCH_AND_PLAN.md` and
`lib/nexus-finance.ts`. **Neither file exists in the repository.** The real
finance surface is `backend/app/api/routes/finance.py`,
`backend/app/services/finance/service.py` and
`backend/app/services/finance/ledger/`.

| Item | Status | Why |
|---|---|---|
| The 16 accounting endpoints specified by that plan | BLOCKED | The plan document that defines the routes, payloads, RBAC matrix and JOD/Decimal rules is absent. Implementing from guesswork would invent a contract. |
| Nexus page / frontend integration | BLOCKED | No `lib/nexus-finance.ts`, no Nexus accounting page, and no endpoint contract to bind to. |
| Frontend E2E for that accounting UI | BLOCKED | Depends on the two items above. The only E2E evidence that exists is the courier app run (`EVIDENCE/courier-app-e2e.log`, `COURIER_E2E_PASS`) and the admin/partner/finance backend E2E in §8. |

What would unblock it: the actual plan document (or an explicit specification
of the 16 endpoints), and a decision on whether the Nexus UI is to be built in
this repository. Until then this part of the request is not done, and must not
be reported as done.