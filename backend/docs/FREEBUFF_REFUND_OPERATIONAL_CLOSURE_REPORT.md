# SOFRA Refund — Operational Closure Report

Date: 2026-11-26
Repository: `C:\dev\SOFRA` (backend only)
Predecessor: `backend/docs/FREEBUFF_REFUND_FINAL_VERIFICATION_REPORT.md`
Report path: `backend/docs/FREEBUFF_REFUND_OPERATIONAL_CLOSURE_REPORT.md`

## 0. Status at a glance

| Gate | State | Basis |
| --- | --- | --- |
| Engineering Complete | **YES** | Scheduler, audit tool and sandbox harness implemented, wired and linted |
| Automated Tests Passed | **YES** | Finance suite 214 passed; full backend suite 1193 passed, 4 skipped (section 6) |
| Sandbox Verified | **NO** | No PayTabs credential exists in this environment; nothing was sent (section 2) |
| Operationally Activated | **NO** | Scheduler is off by default and was not enabled anywhere (section 4) |
| Production Ready | **NO** | Requires sandbox verification, a real-data audit and an owner activation decision |

Three open items from the previous report were addressed:

1. **PayTabs sandbox verification** — a real, guarded harness now exists; it could
   not be executed because no sandbox profile/credential is configured here.
2. **Legacy refund audit** — a read-only auditor and CLI now exist, with a
   classification suite proven on synthetic fixtures; no authorized
   de-identified database was available, so no real rows were audited.
3. **Reconciliation scheduling** — an opt-in, bounded scheduler following the
   project's existing worker pattern, with overlap protection, backoff,
   pause/resume and an admin status surface.

Nothing was deployed, enabled, migrated or written to a shared database. No Git
operation was performed.

---

## 1. Files changed

### Added

| File | Purpose |
| --- | --- |
| `backend/app/services/finance/reconciliation_scheduler.py` | Opt-in bounded scheduler for the PayTabs payment/refund sweep |
| `backend/app/services/finance/refund_audit.py` | Read-only classification of already-`succeeded` refunds |
| `backend/scripts/audit_legacy_refunds.py` | Guarded CLI wrapper around the auditor |
| `backend/scripts/verify_paytabs_refund_sandbox.py` | Guarded PayTabs sandbox refund probe (create + query + binding) |
| `backend/tests/finance/test_reconciliation_scheduler.py` | Overlap, bounds, backoff, failure isolation, control surface, one real sweep |
| `backend/tests/finance/test_refund_audit.py` | All six classifications, read-only proof, CLI guardrails |
| `backend/docs/FREEBUFF_REFUND_OPERATIONAL_CLOSURE_REPORT.md` | This report |

### Modified

| File | Change |
| --- | --- |
| `backend/app/api/routes/finance.py` | Added admin-only `GET /finance/provider/reconciliation/scheduler`, `POST .../scheduler/pause`, `POST .../scheduler/resume` |
| `backend/app/main.py` | Start/stop the scheduler thread in the existing lifespan, next to the two outbox workers |

No change to order pricing, discounts, loyalty, totals, Flutter/Admin UI, bot
services, prompts, models or their tests. No existing test was deleted,
skipped or weakened.

### Migrations

**None.** No schema change was needed: the scheduler reuses
`finance_refunds`/`finance_payment_intents` status columns, and the audit is a
read-only query. `alembic heads` still reports a single head
(`l20261126financecustody`).

---

## 2. Task 1 — PayTabs sandbox verification

### What was built

`backend/scripts/verify_paytabs_refund_sandbox.py` performs only what a mock
cannot prove:

1. `refund_intent()` against PayTabs with `cart_id = <random uuid>`, a chosen
   amount and currency.
2. Asserts a refund `tran_ref` came back, that it differs from the sale
   reference, that `cart_id` was echoed, and that amount/currency match.
3. `get_refund()` on the returned reference and re-asserts reference stability,
   cart binding, and a known status.
4. Requires the queried status to be definitive (`succeeded` / `failed`) rather
   than `pending`.

The tool refuses to run unless **all** of these hold:

* `PAYTABS_ENABLED` is truthy and `PAYTABS_PROFILE_ID`, `PAYTABS_SERVER_KEY`,
  `PAYTABS_REGION` are present;
* `--confirm-sandbox` (or `SOFRA_PAYTABS_SANDBOX_CONFIRMED=1`) is passed, i.e.
  the operator asserts the profile is a PayTabs **practice/sandbox** profile;
* `--sale-reference` is supplied.

It prints only variable *presence*, never a key or profile id. It performs no
capture, refunds no real card, writes to no database, and refuses to guess.

### What was actually executed

```
$ python scripts/verify_paytabs_refund_sandbox.py --check
{ "variables": { "PAYTABS_ENABLED": "missing", "PAYTABS_PROFILE_ID": "missing",
                 "PAYTABS_SERVER_KEY": "missing", "PAYTABS_REGION": "missing" } }
exit=2

$ python scripts/verify_paytabs_refund_sandbox.py --self-test
... 10/10 checks passed, "passed": true        # harness orchestration only

$ python scripts/verify_paytabs_refund_sandbox.py --confirm-sandbox --sale-reference SANDBOX-REF
Not configured. Missing variables: PAYTABS_ENABLED, PAYTABS_PROFILE_ID, PAYTABS_REGION, PAYTABS_SERVER_KEY
exit=2
```

**Sandbox not verified.** Neither `backend/.env` nor the process environment
contains any `PAYTABS_*` variable (`backend/.env` has 8 keys, none of them
PayTabs; `.env.example` documents the names without values). No credential was
invented, searched for elsewhere, or printed.

### What remains unproven, precisely

Locally provable and proven by contract tests (section 6): request shape,
`cart_id` binding rule, status mapping `A/P/D/E/V/X`, reference
distinctness, amount/currency/currency binding, and that no journal posts before
a verified success.

Only a live sandbox run can prove: that PayTabs actually echoes our `cart_id`
on refunds, that a real refund `tran_ref` is issued for a refund transaction,
that the query returns it with the same binding, and the real `A/P/D` behaviour
and timing. Until that run happens, treat PayTabs refund semantics as
contract-tested but not provider-confirmed.

### Owner action required

1. Provide a PayTabs **practice** profile (Profile ID + Server Key) and a region.
2. Create one sandbox sale with a PayTabs test card through the hosted page and
   record its `tran_ref`.
3. Export the four variables and run:
   `python scripts/verify_paytabs_refund_sandbox.py --confirm-sandbox --sale-reference <tran_ref> --amount 1.000 --currency JOD`
4. Run it again with a partial amount (for example `0.500`) against the same
   sale to prove a partial refund.
5. Paste the JSON results into this report and flip the Sandbox Verified gate.

The "full vs partial" distinction is one CLI invocation each; the probe itself
is amount-agnostic, so no separate code path exists to drift.

---

## 3. Task 2 — Legacy refund audit

### What was built

`audit_succeeded_refunds()` reads every `finance_refunds` row with
`status='succeeded'` and classifies it, with no `flush()` and no `commit()`:

| Category | Triggered by |
| --- | --- |
| `verified` | Reference present and distinct from the sale, currency and amount consistent, exactly one balanced refund journal whose debit to `liability.customer_advance` equals the refund, payment status agrees, approval recorded |
| `missing_provider_evidence` | No/blank refund reference, payment not PayTabs, or payment has no sale reference |
| `reference_mismatch` | Refund reference equals the sale reference, or two refunds share one provider reference |
| `amount_currency_mismatch` | Currency differs from the payment, non-positive amount, or refunded total exceeds the captured amount |
| `ledger_inconsistency` | Journal missing, duplicated, unbalanced, wrong source, wrong amount, or payment/order status contradicts the refund |
| `requires_manual_review` | Locally consistent but `approved_by`/`approved_at` missing |

Every finding also reports `provider_query_required`. For `verified` findings it
is **true**, because the refund table never stored the provider `cart_id`, so a
historical row cannot prove on its own that a PayTabs refund belongs to it. The
audit says so instead of overstating confidence.

`backend/scripts/audit_legacy_refunds.py` wraps it with hard guardrails:

* refuses a URL whose database name is `sofra`, `sofra_dev`, `sofra_prod`,
  `production`, `prod`, `postgres`, `template0/1`, or contains `prod`;
* requires `--confirm-database` to repeat the database name;
* rolls back and closes, never commits; exits `0` (all verified), `1` (findings)
  or `2` (refused).

### What was actually audited

**No real refund rows.** No authorized, de-identified copy of a database with
historical refunds was available, and writing to `sofra_dev` or any shared
database is prohibited. The auditor is therefore proven on synthetic fixtures
that reproduce each category, not on production history:

| Test fixture | Rows | Expected | Result |
| --- | --- | --- | --- |
| Provider-backed refund, balanced journal | 1 | `verified` | pass |
| Reference cleared | 1 | `missing_provider_evidence` | pass |
| Refund reuses the sale reference | 1 | `reference_mismatch` | pass |
| Currency changed to USD | 1 | `amount_currency_mismatch` | pass |
| Journal debit inflated by 1.000 | 1 | `ledger_inconsistency` | pass |
| Second journal for the same refund | 1 | `ledger_inconsistency` (`journal_count=2`) | pass |
| Approval metadata cleared | 1 | `requires_manual_review` | pass |
| Three mixed rows, one per defect | 3 | 1 verified / 1 missing / 1 amount | pass |
| Read-only proof | 1 | no new, dirty, or journal rows | pass |

Guardrail checks executed:

```
$ python scripts/audit_legacy_refunds.py \
    --database-url "postgresql+psycopg://u@127.0.0.1:5432/sofra_dev" \
    --confirm-database sofra_dev
Refusing to run: 'sofra_dev' is a shared or production database.
exit=2
```

`--confirm-database` mismatch is likewise refused with exit `2`.

### Owner action required

Run against an approved, de-identified snapshot and attach the JSON:

```
python scripts/audit_legacy_refunds.py \
  --database-url "postgresql+psycopg://<user>@<host>:5432/sofra_refund_audit" \
  --confirm-database sofra_refund_audit --output refund-audit.json
```

Then, for every `verified` finding, confirm with one read-only PayTabs query
before relying on it. `missing_provider_evidence` rows must not be re-settled;
they need a business decision (accept the loss or raise a PayTabs case).

---

## 4. Task 3 — Reconciliation scheduler

### Architecture chosen, and why

The project has **no** broker, queue daemon or APScheduler dependency. Its two
existing background jobs (`app/services/whatsapp_outbox.py`,
`app/services/notification_outbox.py`) are a single module-level daemon thread
started from the FastAPI lifespan, gated by an environment flag, using
`FOR UPDATE SKIP LOCKED` for claims. The scheduler copies that shape exactly
rather than adding a dependency or a second deployment unit.

```
FastAPI lifespan ──► reconciliation_scheduler.start_worker()
                        │  (daemon thread, off unless the flag is set)
                        ▼
                   tick()  ──► paused?  ──► skip
                        │      disabled? ──► skip
                        ▼
                   run_once()
                        ├─ thread lock (non-blocking)      → skipped_overlap
                        ├─ pg_try_advisory_lock(key)        → skipped_overlap
                        ├─ loop while under row + time budget
                        │    FinanceService.reconcile_provider_pending_intents(limit)
                        │    FinanceService.reconcile_provider_pending_refunds(limit)
                        │    session.commit()
                        └─ pg_advisory_unlock, close, release lock
```

Every state change still goes through the **existing** service methods that the
admin endpoint calls, so the scheduler introduces no second money path. It
cannot settle a refund without the same verified-provider rules.

### Configuration (all optional; off by default)

| Variable | Default | Clamp |
| --- | --- | --- |
| `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` | `false` | truthy values only |
| `SOFRA_RECONCILIATION_INTERVAL_SECONDS` | `300` | min `30` |
| `SOFRA_RECONCILIATION_BATCH_LIMIT` | `20` | `1..100` |
| `SOFRA_RECONCILIATION_MAX_ROWS_PER_RUN` | `100` | `1..1000` |
| `SOFRA_RECONCILIATION_MAX_RUNTIME_SECONDS` | `60` | min `1` |
| `SOFRA_RECONCILIATION_BACKOFF_BASE_SECONDS` | `30` | min `1` |
| `SOFRA_RECONCILIATION_BACKOFF_CAP_SECONDS` | `900` | min `1` |

A 5-minute cadence is the recommended starting point for a practice profile; the
refund sweep is idempotent and cheap when nothing is `processing`, so a longer
interval only delays settlement of pending refunds.

### No overlapping sweeps

* **Per process:** `_RUN_LOCK` is acquired with `blocking=False`; a tick that
  finds it held returns `skipped_overlap` immediately instead of queueing.
* **Per deployment:** `pg_try_advisory_lock(0x534F46525245434F)` on the sweep
  session covers a second process or a rolling deploy; it returns
  `skipped_overlap` when held elsewhere and is always released in `finally`.
* **Per row:** the service's `FOR UPDATE ... SKIP LOCKED` selection means two
  sweeps could never claim the same refund row even if both ran.

### Bounds, retries and failure isolation

* Bounded by batch size, total rows per run, and a wall-clock deadline checked
  between batches.
* An idle sweep stops after the first empty batch instead of grinding through
  the budget.
* A row that fails inside the sweep is caught by the service, audited with its
  exception *class*, and counted in `failed`; the batch continues.
* A whole-run failure rolls back, records the exception class as
  `failure_reason`, and increments consecutive failures. The next tick is
  delayed by `base * 2^(n-1)` capped at the configured ceiling; a completed run
  resets the counter.

### Pause, resume, observability

* `pause()` / `resume()` are immediate and in-process; an operator-triggered
  sweep via the admin endpoint still works while the schedule is paused, so a
  pause never blocks an incident.
* Admin-only HTTP surface (same `get_admin_user` dependency as the existing
  sweep endpoint):
  * `GET /finance/provider/reconciliation/scheduler`
  * `POST /finance/provider/reconciliation/scheduler/pause`
  * `POST /finance/provider/reconciliation/scheduler/resume`
* Each run logs one line: trigger, status, batches, attempted total, changed and
  failed counts, duration in ms, and the failure reason (exception class or
  `none`). The status payload carries the same numbers plus the last report and
  the backoff state. No reference, amount, key or customer field is logged —
  asserted by a test that greps the serialized status for the row markers and a
  fake secret.

### Ownership

- **Run owner:** the platform/finance on-call operator who enables the flag.
- **Monitoring owner:** the same operator watches the run log line and the
  `backoff.consecutive_failures` counter; a non-zero counter or a `failed` run
  status is the alert condition.
- **Pause authority:** any global administrator, through the admin endpoint.
- **Escalation:** repeated `PaymentProviderError` (502) or
  `PaymentProviderNotConfigured` (503) means PayTabs is unreachable or
  misconfigured; pause the schedule and reconcile manually rather than raising
  the cadence.

### Activation procedure (not performed here)

1. Configure `PAYTABS_*` in the target environment.
2. Complete section 2 (sandbox verification).
3. Set `SOFRA_RECONCILIATION_SCHEDULER_ENABLED=true` and the desired cadence.
4. Restart the API workers; confirm `GET .../scheduler` shows
   `enabled=true`, `running=true`, and a `last_report` with `status=completed`.
5. Watch for one hour, then hand the monitoring duty to the on-call rota.

**Not activated anywhere.** Default is `false`, no environment file was
modified, and no deployment was performed.

---

## 5. Overlap and idempotency evidence

| Property | Test | Result |
| --- | --- | --- |
| Off by default | `test_scheduler_is_off_by_default` | pass |
| Settings clamped | `test_settings_are_clamped_to_safe_ranges` | pass |
| Disabled never calls the sweep | `test_disabled_scheduler_never_calls_the_sweep` | pass |
| Paused schedule skips, manual run works | `test_paused_schedule_skips_but_manual_runs_still_work` | pass |
| Batch and row budget honoured | `test_run_is_bounded_by_batch_and_row_budget` | pass |
| Idle sweep stops after one empty batch | `test_idle_sweep_stops_after_one_empty_batch` | pass |
| In-process overlap skipped | `test_overlapping_run_is_skipped` (real threads, blocking service) | pass |
| Second deployment blocked by advisory lock | `test_second_deployment_is_blocked_by_the_postgres_advisory_lock` | pass |
| Advisory lock released after a run | `test_advisory_lock_is_released_after_a_run` | pass |
| Failure keeps only the exception class | `test_failure_records_only_the_exception_class` | pass |
| Backoff grows and resets | `test_backoff_grows_and_resets` | pass |
| Status leaks no rows | `test_status_exposes_no_rows_or_references` | pass |
| **A scheduled sweep settles a pending refund exactly once** | `test_scheduled_sweep_settles_a_pending_refund_exactly_once` | pass |
| Deduplicated refund journals | covered by `test_partial_and_full_refunds_preserve_accounting` and the refund suite | pass |
| Retry reconciles instead of resubmitting | `test_ambiguous_submission_stays_processing_and_never_resubmits` | pass |

The end-to-end scheduler test submits a real refund that PayTabs reports as
`pending` (refund stays `processing`), flips the scripted answer to `succeeded`,
runs the scheduler twice, and asserts: first run changed exactly one refund, the
second run attempted nothing, exactly one refund journal exists, and it is
balanced at 20.000 on both sides.

---

## 6. Test commands and results

All commands run from `backend/` with the project virtualenv, disposable
PostgreSQL only (`[ephemeral-pg] ... no shared database contacted`). The full
suite was green before this work at 1152 passed / 4 skipped; it is now 1193
passed / 4 skipped, with no failure and no skipped or weakened existing test.

```bash
# New scheduler + audit tests
python -m pytest -q -p no:cacheprovider --disable-warnings \
  tests/finance/test_reconciliation_scheduler.py tests/finance/test_refund_audit.py
# -> 25 passed

# Finance suite (refund, PayTabs contract/payload, reconciliation, RBAC, SQL)
python -m pytest -q -p no:cacheprovider --disable-warnings tests/finance
# -> 214 passed, 0 failed   (FINANCE_EXIT=0)

# Full backend suite
python -m pytest -q -p no:cacheprovider --disable-warnings
# -> 1193 passed, 4 skipped   (FULL_EXIT=0)

# Lint and compile
python -m ruff check app/services/finance/reconciliation_scheduler.py \
  app/services/finance/refund_audit.py app/api/routes/finance.py app/main.py \
  scripts/audit_legacy_refunds.py scripts/verify_paytabs_refund_sandbox.py \
  tests/finance/test_reconciliation_scheduler.py tests/finance/test_refund_audit.py
# -> All checks passed!

python -m compileall -q <same files>
# -> exit 0

python -m alembic heads
# -> l20261126financecustody (head)   [unchanged, no migration]

# Whole-tree lint sanity
python -m ruff check app tests scripts
# -> 21 errors, ALL pre-existing in untouched legacy scripts
#    (backup_database.py, backup_retention.py, restore_database.py,
#     simulate_customers.py: long lines and one unused import).
#    app/ and tests/ are clean.
```

Route registration was confirmed from the live OpenAPI document:

```
/finance/provider/reconciliation          ['post']
/finance/provider/reconciliation/scheduler        ['get']
/finance/provider/reconciliation/scheduler/pause  ['post']
/finance/provider/reconciliation/scheduler/resume ['post']
```

RBAC: all three new endpoints depend on `get_admin_user`, the same dependency
already protecting `/finance/provider/reconciliation`; there is no
store-scoped or customer-reachable path to scheduler state. No new ID-bearing
route was added, so no new IDOR surface exists.

---

## 7. Remaining requirements before activation

1. **Sandbox verification** (section 2) — the only item that cannot be done
   without an owner-provided practice profile and a sandbox sale reference.
2. **Real-data legacy audit** (section 3) on an approved de-identified snapshot,
   plus one read-only PayTabs query per `verified` finding.
3. **Business decision** on any `missing_provider_evidence` legacy rows.
4. **Durable cross-instance pause** — pause/resume is in-process by design
   (matching the existing workers). With several API workers, pausing one does
   not pause the others; operators should pause every worker or disable the flag
   and restart. Implement a database-backed pause flag only if the fleet grows.
5. **Cadence choice** — `300s` is a starting recommendation; PayTabs rate limits
   should be checked against the real practice/live profile before lowering it.
6. **Alert wiring** — the run log line and `backoff.consecutive_failures` need a
   dashboard/alert rule before anyone is on call for it.

---

## 8. Explicit non-claims

- No PayTabs request of any kind was made. **Sandbox Verified is NO.**
- No real refund row was audited; the auditor is proven on synthetic fixtures.
- The scheduler was **not** enabled, deployed or left running; `start_worker()`
  is called by the lifespan but exits its loop's work immediately while the flag
  is false.
- Nothing was applied to `sofra_dev`, a shared cluster or production; no
  migration was created or run.
- No Git command was executed; all changes are uncommitted working-tree edits.
