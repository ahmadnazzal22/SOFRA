# SOFRA — Scheduler Controlled Activation Readiness

**التاريخ:** 2026-11-27
**النطاق:** جاهزية تفعيل مُتحكَّم به (Controlled Activation) لـ Scheduler المصالحة
(`reconciliation_scheduler`) — على إعدادات engine/safety التي تمت إثباتها في
`backend/docs/FREEBUFF_REFUND_AUTONOMOUS_FINAL_CLOSURE_REPORT.md`.
**القاعدة:** لا تفعيل في الإنتاج/المشترَك؛ لا دفع/Refund حقيقي؛ لا تنبيهات فعلية؛
لا Git operations.

## 0. خلاصة تنفيذية

| البند | النتيجة |
| --- | --- |
| Safety/Engineering gates | **PASS** — Migration، Pause، CAS، Heartbeat، Advisory Lock (contract)، SKIP LOCKED (inspection)، Dedup، Worker failure، Concurrent workers، Fail-closed، Pause mid-run — ومستوى دليل كل بند في §8.1 |
| Operational gates | **BLOCKED** (لا وجهة تنبيهات مشغّلة، لا فلاغ مفعّل/منشور، لا مراقبة نشر، لا اعتماد PayTabs) |
| **Scheduler activated in production?** | **NO — remains STOPPED** |
| **Scheduler activated even in preview?** | **NO** |

تصنيف كل بوابة PASS/FAIL/BLOCKED في §8. **لا بوابة YES بلا دليل قابل للتحقق.**

---

## 1. القيود (ملزمة)

- لا لمس `sofra_dev` أو any shared/production database.
- لا دفع/Refund/Payment حقيقي؛ لا أموال.
- لا تنبيهات فعلية لأشخاص؛ التسليم (إن وجد) إلى loopback/وجهة اختبار فقط.
- لا تفعيل خدمة إنتاجية أخرى.
- لا Git operations.
- حفظ الاختبارات وحدود الملكية؛ لا إخفاء إخفاق.

---

## 2. سلسلة Migration و Alembic

### 2.1 الرأس (HEAD)

```
$ python -m alembic heads
o20261127loyaltyreviewreveal (head)
```

- **رأس واحد فقط** (no branching).
- سلسلة Scheduler: `l20261126financecustody -> m20261126schedulercontrol -> n20261127fundingreview -> o20261127loyaltyreviewreveal (head)`.

### 2.2 جداول Scheduler (Revision `m20261126schedulercontrol`)

- `finance_scheduler_control`: PK `key`, `state ∈ {running,paused}`, `state_version > 0`,
  `reason`, `updated_by`, `updated_at`. Check constraints:
  `ck_finance_scheduler_state`, `ck_finance_scheduler_version`.
- `finance_scheduler_workers`: PK `worker_id`, heartbeat + observed_version + last_run_*,
  `state ∈ {running,paused,stopped}`. Index `ix_finance_scheduler_worker_heartbeat (heartbeat_at)`.
- لا seed صف: غياب الصف يعني "لم يُوقفه أحد قط"، والعلم البيئي يبقى المفتاح الأعلى.

### 2.3 Upgrade/Downgrade على PostgreSQL مؤقت/معزول

الاختبار `tests/finance/test_scheduler_migration.py` (2 passed, 35.95s) على عنقود
PostgreSQL مؤقت (`sofra_test` داخل OS temp على منفذ loopback عشوائي، يُحذف بالكامل):

- تطبيق `head` → الجداول + الأعمدة + PK + Check constraints + Index.
- `ck_finance_scheduler_state` يُنفَّذ فعلاً (رفض `state='crashed'`).
- downgrade ممنوع ما دام Pause محفوظ (`_assert_downgrade_safe` → RuntimeError "persisted scheduler pause").
- بعد Resume (running) → downgrade ينجح → الجداول تُحذف → `alembic_version = parent`.
- re-upgrade → `head` → 0 صفوف Pause (لا تسرب عبر round-trip).

### 2.4 سلامة Migration (Fail-closed)

- `_assert_downgrade_safe` يمنع إسقاط Pause محفوظ (يمنع resume صامت).
- Revision `o` (loyalty review) يمنع downgrade ما دام هناك decisions/authorizations/grants مسجّلة.
- Revision `n` (funding) يمنع downgrade ما دام هناك review cases أو redemptions على حملة ممولة.

**Gate: Migration Chain Integrity = PASS.**

---

## 3. Safety Mechanisms — Verified

### 3.1 Global Pause (DB-backed)

- Decision lives in `finance_scheduler_control` (not Python flag).
- `scheduler_control.get_control(session)` reads the row; absence = `paused=False, version=0`.
- Pause committed by one session visible to another (`test_pause_in_one_session_is_visible_to_another`).
- Cross-DB isolation (`test_control_state_is_not_shared_between_databases`).

### 3.2 Compare-And-Set (CAS)

- `set_state(..., expected_version=...)` increments `state_version` only if the
  current version matches; otherwise `ControlVersionConflict`.
- Bounded retry (`_CAS_ATTEMPTS=4`) on concurrent writes.
- `_ensure_row` uses savepoint + IntegrityError handling (concurrent create safe).
- Tests: `test_concurrent_resume_with_a_stale_version_is_refused`,
  `test_expected_version_serialises_two_operators`.

### 3.3 Heartbeat + Compliance

- `record_heartbeat(...)` persists per-process presence + `observed_version` +
  `last_run_at/status/duration` + `consecutive_failures`.
- `worker_report(...)` classifies: `ok` / `not_converged` / `stale` (TTL 180s default).
- `all_compliant` requires workers AND all `ok`.
- Stale heartbeat never reported compliant (`test_stale_heartbeat_is_never_reported_compliant`).
- Worker that claims paused version but reports running state → `not_converged`
  (`test_worker_report_flags_a_worker_that_has_not_converged`).

### 3.4 Advisory Lock

- `pg_try_advisory_lock(ADVISORY_LOCK_KEY=0x534F46525245434F)` deployment-wide.
- `_supports_advisory_lock` gates on PostgreSQL dialect; SQLite (isolated tests) → True
  (thread lock suffices for one process).
- Lock released explicitly at end of every run + on connection close.
- Diagnostics: `lock_release_failures`.

### 3.5 SKIP LOCKED

- `reconcile_provider_pending_intents`, `reconcile_provider_pending_refunds`,
  `expire_stale_payment_intents` all use `with_for_update(of=..., skip_locked=True)`
  on PostgreSQL (`_supports_row_lock`).
- Concurrent invocations cannot double-spend a retry.

### 3.6 Deduplication / Idempotency

- Unique idempotency keys on payment intents, refunds, journal entries.
- Savepoint-based `_flush_idempotent` converts IntegrityError → idempotent reuse.
- Refund state machine refuses resubmission; `processing` may restore to `approved`
  only after proving no provider request left the process.
- Provider query is authoritative (never client-supplied status).

### 3.7 Fail-closed

- Unreadable control → `SKIPPED_CONTROL_UNAVAILABLE`, no sweep, no money
  (`test_unreadable_control_fails_closed`).
- `_control_via` uses a short-lived independent session so a committed pause is
  seen (not stale snapshot).
- Provider outage → per-row failure, batch continues; no second provider refund.

**Gate: Safety Mechanisms = PASS.**

---

## 4. Pause/Resume/Restart/Worker failure/Concurrent — Test Evidence

Source tests: `test_scheduler_control.py` (18 passed), `test_scheduler_isolated_worker.py`
(3 passed), `test_scheduler_migration.py` (2 passed). Total **23 passed**.

| Scenario | Evidence / Test | Result |
| --- | --- | --- |
| Pause visible cross-session | `test_pause_in_one_session_is_visible_to_another` | PASS |
| Paused control blocks scheduled sweep | `test_paused_control_blocks_a_scheduled_sweep` | PASS |
| Resume allows next sweep | `test_resume_allows_the_next_scheduled_sweep` | PASS |
| Restart does not resume paused deployment | `test_restart_does_not_resume_a_paused_deployment`, `test_pause_survives_a_restart` | PASS |
| CAS stale version refused | `test_concurrent_resume_with_a_stale_version_is_refused` | PASS |
| Two operators serialized | `test_expected_version_serialises_two_operators` | PASS |
| Pause requires operator identity | `test_pause_requires_an_operator_identity` | PASS |
| Long reason truncated | `test_long_reason_is_truncated_not_persisted_raw` | PASS |
| Worker thread sweeps | `test_worker_thread_sweeps_pauses_and_resumes` | PASS |
| Pause stops new sweeps, keeps history | same (last_run_at/status=COMPLETED preserved) | PASS |
| Pause survives restart | `test_pause_survives_a_restart` | PASS |
| Resume restarts sweeps + heartbeat running | same | PASS |
| Concurrent ticks single-flight | `test_concurrent_ticks_never_sweep_twice` (B) + `test_overlapping_run_is_skipped` (D) | PASS — الثاني يعيد `skipped_overlap` ولا يدخل الـ Sweep |
| Fail-closed on unreadable control | `test_unreadable_control_fails_closed` | PASS |
| Pause arriving mid-sweep stops next batch | `test_pause_arriving_mid_sweep_stops_the_next_batch` | PASS (batch=1, paused_mid_run=True, calls=2) |
| Stale worker not compliant | `test_stale_heartbeat_is_never_reported_compliant` | PASS |
| Not-converged worker | `test_worker_report_flags_a_worker_that_has_not_converged` | PASS |
| PostgreSQL deployment-wide pause | `test_postgres_pause_is_deployment_wide` | PASS |
| Status without session does not guess | `test_status_without_a_session_does_not_guess_the_control_state` | PASS |
| Alerts evaluated after tick | `test_worker_thread_sweeps_pauses_and_resumes` (alerts non-empty) | PASS |

### 4.1 Pause does not corrupt in-progress transaction

Verified by `test_pause_arriving_mid_sweep_stops_the_next_batch`:
- A committed batch finishes fully (`status=COMPLETED`, `batches=1`).
- Pause is checked **between** batches (never mid-batch); each batch is a committed,
  verified unit of work.
- After pause commits, the sweep breaks out of the loop; no new batch starts.
- A later `tick()` returns `SKIPPED_PAUSED` with no additional calls.

**Gate: Pause Safety (no in-flight corruption) = PASS.**

---

## 5. Monitoring & Alerts — Available vs Needed

### 5.1 Available in code (engineering)

- Endpoints (admin-only, behind `get_admin_user`):
  - `GET /finance/provider/reconciliation/scheduler` → `status()` (control, workers, compliance,
    diagnostics, last_report, backoff).
  - `GET /finance/provider/reconciliation/health` → `health()` (alert set + events + stuck refunds).
  - `POST .../scheduler/pause` / `.../resume` (CAS via `expected_version`).
- Prometheus gauges/counters: `sofra_reconciliation_alerts_active`,
  `sofra_reconciliation_alerts_total`, `sofra_reconciliation_scheduler_last_run_success`,
  `sofra_reconciliation_scheduler_consecutive_failures`,
  `sofra_reconciliation_refunds_stuck_processing`.
- Heartbeat rows per worker with observed version + last run.
- Alert codes (14 fixed codes) with dedup dispatcher (raised/reminder@900s/resolved).
- `WebhookAlertSink` + `CompositeAlertSink` + `default_sink()` driven by env.
- `webhook_destination_state()` describes config without leaking URL/token.
- Worker thread name `reconciliation-scheduler`, daemon, per-process `_WORKER_ID`.

### 5.2 Needs operational destination (BLOCKED) — حالة البيئة الحقيقية (مقيسة الآن)

فحص حضور المتغيرات في بيئة العملية (الأسماء فقط، بلا قيم)، من `backend/`:

```text
SOFRA_RECONCILIATION_SCHEDULER_ENABLED=missing
SOFRA_RECONCILIATION_INTERVAL_SECONDS=missing
SOFRA_RECONCILIATION_BATCH_LIMIT=missing
SOFRA_RECONCILIATION_MAX_ROWS_PER_RUN=missing
SOFRA_RECONCILIATION_MAX_RUNTIME_SECONDS=missing
SOFRA_ALERT_WEBHOOK_URL=missing
SOFRA_ALERT_WEBHOOK_TOKEN=missing
SOFRA_ALERT_WEBHOOK_TIMEOUT_SECONDS=missing
SOFRA_ENVIRONMENT=missing
عدد مفاتيح backend/.env = 8   (Auth + DATABASE_URL فقط)
```

إثبات أن العلم المطفأ يمنع أي Sweep فعلاً — تشغيل مباشر بنفس الوحدة، مع مصنع جلسات
يرمي استثناءً إن فُتح (أي Sweep كان سينفجر فوراً):

```text
settings.enabled = False
interval_s = 300.0  batch = 20  max_rows = 100  max_runtime = 60.0
backoff_base = 30.0  backoff_cap = 900.0  heartbeat_ttl = 180
status.running = False | control_available = False | paused = None
last_report = None
run_once(status) = skipped_disabled        # ولم تُفتح أي جلسة
```

وهذا يثبت خاصية إضافية: `SKIPPED_DISABLED` يُقرَّر **قبل** فتح قاعدة البيانات، فالعلم
المطفأ لا يلمس DB ولا شبكة.

مخرجات `scripts/refund_readiness_check.py` الحقيقية (exit 1، الحقول المحجوبة فقط):

```json
{
  "environment": "unset",
  "checks": [
    {"check": "provider", "sandbox_credentials_present": false,
     "blocking": ["missing PAYTABS_ENABLED", "missing PAYTABS_PROFILE_ID",
                  "missing PAYTABS_SERVER_KEY", "missing PAYTABS_REGION",
                  "missing PAYTABS_MODE"]},
    {"check": "alerts",
     "destination": {"configured": false, "variable": "SOFRA_ALERT_WEBHOOK_URL",
                     "token_configured": false},
     "blocking": ["no alert destination configured (SOFRA_ALERT_WEBHOOK_URL is unset)"]},
    {"check": "scheduler",
     "variables": {"SOFRA_RECONCILIATION_SCHEDULER_ENABLED": false,
                   "SOFRA_RECONCILIATION_INTERVAL_SECONDS": false},
     "enabled_by_flag": false,
     "blocking": ["scheduler flag is off (expected until activation)"]},
    {"check": "database", "skipped": true,
     "blocking": ["no database URL supplied; database checks skipped"]}
  ],
  "ready_for_sandbox_rehearsal": false
}
EXIT=1
```

باقي المحجوب تشغيلياً:

- لا قاعدة تنبيه منشورة في نظام مراقبة يزحف `/metrics`.
- لا مستقبل on-call مُتحقَّق من وصول تنبيه حرج إليه.
- لا نشر إنتاجي ولا scrape مُقاس عليه.

**Gate: Alerts Operational = BLOCKED (engineering PASS, destination absent).**

---

## 6. Gradual Activation Plan (documented, not executed)

Prerequisites (all must be PASS before any flag flip):

1. PayTabs credentials present & verified (separate workstream; currently BLOCKED).
2. `SOFRA_ALERT_WEBHOOK_URL` set to an HTTPS (or loopback in dev) destination + verified
   delivery (`test_alert_webhook_delivery.py` pattern, 10 passed).
3. Monitoring scrape on `/metrics` + alert rules for `scheduler_not_running`,
   `scheduler_run_failed`, `provider_not_configured`, `scheduler_worker_not_converged`.
4. Migration applied to target DB (`alembic upgrade head` → `o20261127loyaltyreviewreveal`).
5. Backup + rollback rehearsal documented (§7).

Steps (gradual, reconciliation tasks only):

- Phase 0 (current): Flag OFF. Thread polls every 15s, no sweeps. Manual admin sweeps
  (`POST /finance/provider/reconciliation`) remain available (pause never blocks incident
  response).
- Phase 1: Enable flag in **one** non-production environment with `SOFRA_RECONCILIATION_INTERVAL_SECONDS=300`
  (minimum 30s enforced), `BATCH_LIMIT=20`, `MAX_ROWS_PER_RUN=100`,
  `MAX_RUNTIME_SECONDS=60`.
  - تنبيه مهم: بعد الترحيل لا يوجد صف تحكّم، وغياب الصف = **running**. لذلك الخطوة الأولى
    ليست العلم، بل **تثبيت حالة Pause صريحة** (`POST .../pause?reason=activation rehearsal`)
    لإنشاء الصف عند `version=2` والتحقّق من تقارب العمال، ثم رفع العلم.
  - بذلك لا يبدأ أي Sweep في اللحظة التي يُرفع فيها العلم.
- Phase 2: Resume (`POST .../resume`) in that environment; observe 24h: heartbeats,
  alert set empty, no stuck refunds, no consecutive failures.
- Phase 3: Only after Phase 2 stable 24h, repeat in production with same cadence.
  Production `enabled=true` only after owner's independent deployment authorization.
- Tasks enabled: `reconcile_provider_pending_intents` + `reconcile_provider_pending_refunds`
  only. No refund submission, no capture, no money movement beyond reconciliation of
  already-submitted rows.

Central immediate stop: `POST /finance/provider/reconciliation/scheduler/pause` (CAS). Takes
effect on next batch boundary; in-flight batch completes. All workers observe within
heartbeat TTL.

---

## 7. Rollback / Stop Plan

Immediate (seconds):
1. `POST /finance/provider/reconciliation/scheduler/pause?reason=...&expected_version=N`
   → central pause; all workers stop new batches at next boundary.
2. If thread must die: set `SOFRA_RECONCILIATION_SCHEDULER_ENABLED=false` + process restart
   (thread stops; flag gate prevents sweeps; manual admin sweeps still work).

Database rollback (only if migration itself must revert):
- Ensure state `running` (resume) first; `_assert_downgrade_safe` refuses while paused.
- `alembic downgrade l20261126financecustody` (parent) — drops both tables. Loses heartbeat
  history only؛ لا يُفقد أي بيان مالي (الجداول لا تحمل أعمدة أموال).
- Never downgrade while paused (would silently resume settlements).

Alerts rollback:
- Unset `SOFRA_ALERT_WEBHOOK_URL` → `default_sink()` يقرأ البيئة في كل نداء (لا cache)،
  فيسري الـ logging-only sink من التقييم التالي **بلا إعادة تشغيل**؛ وعنوان غير صالح
  يُخفَّض إلى الـ local sink بسطر خطأ واحد ولا يُسقط الطلب.

Fail-closed guarantees on rollback: unreadable control → no sweeps; provider outage →
per-row failure + backoff; no second provider refund.

---

## 8. Gate Classification (PASS / FAIL / BLOCKED)

| Gate | Status | Evidence |
| --- | --- | --- |
| Engineering Complete | **PASS** | §2–§4 mechanisms + endpoints + alerts plumbing present |
| Automated Tests Passed | **PASS** | Finance suite كاملة هذا الشوط: **315 passed / 0 failed, exit 0, 574.80s**؛ Scheduler: 18 control + 3 isolated + 2 migration؛ Alerts: 13 + 10 (هذا الشوط) |
| Migration Chain Integrity | **PASS** | `alembic heads` = single head `o20261127loyaltyreviewreveal`; upgrade/downgrade on isolated PG passed |
| Global Pause | **PASS** | DB-backed, cross-session visible (tests) |
| CAS | **PASS** | `ControlVersionConflict` on stale version (tests) |
| Heartbeat | **PASS** | per-worker rows + observed version + compliance (tests) |
| Advisory Lock | **PASS (contract level)** | `test_second_deployment_is_blocked_by_the_postgres_advisory_lock` + `test_advisory_lock_is_released_after_a_run` — يثبتان try-lock بالمفتاح `ADVISORY_LOCK_KEY`، وتحوّل `False` إلى `SKIPPED_OVERLAP` بلا Sweep، و`pg_advisory_unlock` بنفس الجلسة. **لم يُنفَّذ** اختبار استبعاد بين اتصالين PostgreSQL حقيقيين (§8.1) |
| SKIP LOCKED | **PASS (inspection)** | `service.py` أسطر 1108 / 1160 / 2195: `with_for_update(of=..., skip_locked=True)` على PostgreSQL فقط عبر `_supports_row_lock`. لا اختبار تزامن PostgreSQL مخصص له (§8.1) |
| Deduplication | **PASS** | idempotency keys + state machine (tests) |
| Fail-closed (unreadable control) | **PASS** | `test_unreadable_control_fails_closed` |
| Pause mid-run (no in-flight corruption) | **PASS** | `test_pause_arriving_mid_sweep_stops_the_next_batch` |
| Restart preserves pause | **PASS** | `test_pause_survives_a_restart` |
| Concurrent workers single-flight | **PASS** | `test_concurrent_ticks_never_sweep_twice` |
| Worker monitoring available | **PASS** (engineering) | status/health endpoints + Prometheus gauges |
| Alerts plumbing | **PASS** (engineering) | WebhookAlertSink + delivery proven on loopback (10 tests) |
| Alerts destination configured | **BLOCKED** | `SOFRA_ALERT_WEBHOOK_URL` unset; no operational receiver |
| Scheduler flag enabled (deployed) | **BLOCKED** | `SOFRA_RECONCILIATION_SCHEDULER_ENABLED` unset; no deployment |
| Scheduler deployed & monitored | **BLOCKED** | no production deployment/scrape verified |
| PayTabs credentials | **BLOCKED** | separate workstream (5 missing vars) |
| Historical audit data | **BLOCKED** | separate workstream |
| **Scheduler Operational** | **BLOCKED** | engineering PASS, operational destination absent |
| **Operationally Activated** | **NO** | flag off, no deployment, paused semantics not exercised in prod |
| **Production Ready** | **NO** | depends on PayTabs + alerts destination + deployment authorization |

**No YES gate without verifiable evidence above.**

### 8.1 مستويات الدليل — وحدودها الصريحة

كل تأكيد أعلاه مُصنَّف بمستوى دليله، ولا يُقرأ الأدنى كأنه الأعلى:

| مستوى الدليل | ما يشمله | البنود |
| --- | --- | --- |
| **A — PostgreSQL حقيقي معزول** | عنقود مؤقت `sofra_test` في OS temp على منفذ loopback عشوائي، يُحذف بالكامل | Migration upgrade/downgrade/re-upgrade؛ Pause عبر اتصالين مستقلين (`test_postgres_pause_is_deployment_wide`)؛ سياسة رفض الـ downgrade |
| **B — خيط الإنتاج على SQLite مؤقت (WAL)** | `start_worker`/`_worker_loop`/`tick` الحقيقية، Sweep مُستبدل بعدّاد | Sweeps دورية، Pause، Resume، Restart، Single-flight، Heartbeat يحمل آخر نتيجة |
| **C — قاعدة ملف مؤقت بجلستين مستقلتين** | عزل المعاملات حقيقي، لكن SQLite بلا advisory locks / بلا SKIP LOCKED | CAS، رفض النسخة القديمة، Pause في منتصف التشغيل، Fail-closed، تقرير العمال (stale/not_converged) |
| **D — عقد/بديل (Double)** | جلسة بديلة تسجّل المفاتيح والدوال | Advisory Lock، سلوك `lock_available=False`، تسجيل فشل المزوّد بالفئة فقط |

**حدود لا أخفيها:**

1. **Advisory Lock** مُثبت على مستوى العقد (D) وعلى مستوى Pause الحقيقي (A)، لكن **لا يوجد** اختبار يستحوذ على `pg_try_advisory_lock` من اتصال PostgreSQL حقيقي ويؤكد رفض الاتصال الثاني. الكود يستخدم المفتاح نفسه `0x534F46525245434F` في المسارين، لكن هذا استدلال لا قياس.
2. **SKIP LOCKED** مُثبت بالفحص المباشر للاستعلامات الثلاثة + بوابة `_supports_row_lock`، **بلا** اختبار تزامن PostgreSQL على الصفوف. أثره النهائي (منع الدفع المزدوج) مُثبت من جهة أخرى عبر Idempotency وآلة حالات الاسترداد.
3. اختبارات الـ Scheduler المنعزلة تستبدل `FinanceService` بعدّاد: **لا** يُثبت أنها تحرّك أموالاً أو تستعلم مزوّداً (وهذا مقصود — لا دفع حقيقي في هذا الشوط).
4. لم تُشغَّل Migration على أي قاعدة مشتركة أو إنتاجية؛ لا يوجد دليل على زمن التطبيق تحت حمل إنتاجي.

---

## 9. Activation Decision

**Scheduler is NOT activated.** It remains stopped (flag off, no sweep, manual admin
sweeps only). Reasons:
1. Operational gates BLOCKED (alerts destination, deployment, monitoring).
2. PayTabs credentials absent → reconciliation would only hit `provider_not_configured`
   alerts; no real verification possible.
3. No independent production deployment authorization in this session.

**ما لم يُنفَّذ صراحة في هذا الشوط:** لم يُضبط `SOFRA_RECONCILIATION_SCHEDULER_ENABLED`،
لم يُنشر أي عملية، لم يُفعَّل Pause/Resume على قاعدة منشورة، ولم يُرسل تنبيه واحد إلى
شخص. كل ما أُثبت هو سلوك الوحدة نفسها على بيانات مؤقتة أو عنقود مُلقى.

Engineering is ready; operational activation requires §6 prerequisites + owner's
deployment authorization.

---

## 10. External Requirements (not actionable here)

| Requirement | Why blocked here | Prepared counterpart |
| --- | --- | --- |
| `SOFRA_ALERT_WEBHOOK_URL` (+ token) | No messaging service bound; no permission to alert a person | Webhook sink + loopback proof + readiness probe |
| Production deployment + metrics scrape | No deployment authorization; shared/prod untouched | Endpoints + Prometheus gauges + runbook |
| PayTabs Practice profile + creds | External secret; cannot create/use production data | Harness + offline contract tests |
| Historical de-identified snapshot | No authorization; `sofra_dev` forbidden | Audit tool + synthetic audit |

---

## 11. Safety Declarations

- No real payment/refund/money movement; no PayTabs HTTP request.
- No `sofra_dev` or shared/production DB touched; migration tests on ephemeral PG only.
- No real alerts sent to persons; delivery proven only to loopback test receiver.
- Scheduler not enabled in any environment; only isolated thread in tests.
- No Git operations performed.
- Tests not weakened; ruff clean on touched files.
- Existing changes preserved; هذا الشوط أضاف **تقريراً واحداً فقط** ولم يعدّل أي كود أو اختبار.

---

## 12. Evidence Commands

المجلد: `backend/` — كل رقم أدناه مأخوذ من تشغيل فعلي في هذا الشوط.

```text
# 1) رأس الترحيل
$ ./.venv/Scripts/python.exe -m alembic heads
o20261127loyaltyreviewreveal (head)

# 2) Migration على عنقود PostgreSQL مؤقت (يُحذف بالكامل) — upgrade/downgrade/re-upgrade
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
    tests/finance/test_scheduler_migration.py
2 passed, 621 warnings in 35.95s

# 3) التحكم: CAS / Pause / Heartbeat / Fail-closed / Pause mid-run / PostgreSQL
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
    tests/finance/test_scheduler_control.py
18 passed, 621 warnings in 80.03s

# 4) التحكم + خيط الإنتاج المعزول (معاً)
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
    tests/finance/test_scheduler_control.py tests/finance/test_scheduler_isolated_worker.py
21 passed, 621 warnings in 37.72s

# 5) التنبيهات: 13 محلي + 10 تسليم HTTP على loopback
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings \
    tests/finance/test_reconciliation_alerts.py tests/finance/test_alert_webhook_delivery.py
23 passed, 621 warnings in 19.87s

# 6) بوابة الاختبارات الكاملة (المصدر النهائي)
$ ./.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --disable-warnings tests/finance
315 passed, 0 failed, 621 warnings in 574.80s   → FINANCE_EXIT=0
  (السويت الكاملة تتجاوز مهلة الأمر الواحد 295s، لذا شُغّلت كعملية خلفية وقُرئ سجلها حتى اكتمالها)

# 7) Ruff
$ ./.venv/Scripts/python.exe -m ruff check app/services/finance/reconciliation_scheduler.py \
    app/services/finance/scheduler_control.py app/services/finance/reconciliation_alerts.py \
    app/api/routes/finance.py
All checks passed!
```

**جمع الحالات:** 18 (control) + 3 (isolated worker) + 2 (migration) = **23 حالة Scheduler**،
كلها داخل الـ 315؛ لا فشل واحد ولا Skip مخفي. لم يُعدَّل أي اختبار قائم في هذا الشوط
(لا إضعاف ولا مهلات جديدة).
