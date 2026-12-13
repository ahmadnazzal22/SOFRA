# SOFRA Final Independent Evidence Audit

Date: 2026-11-17
Worktree: `C:\dev\SOFRA\.worktrees\integration`
Branch: `integration/phase-closure`
Audit mode: read-only except for this evidence document.

## Audit method

- No source, database, Docker volume, environment, dependency, Git history, or protected worktree was modified.
- Database checks were read-only metadata queries only.
- No real PayTabs transaction, OTP delivery, paid service, or physical GPS verification was attempted.

## 1. Migration audit

**VERIFIED**

- Migration file: `backend/migrations/versions/d20261118_core_ordering.py`
- File size: 13,571 bytes
- File mtime: 2026-11-17 01:33:12 +03:00
- Revision ID: `d20261118ordering`
- Down revision: `d20261117merge`
- Branch labels: none
- Depends on: none

Actual database revisions:

| Database | `alembic_version.version_num` |
|---|---|
| `sofra_test` | `d20261118ordering` |
| `sofra_e2e` | `d20261118ordering` |
| `sofra_dev` | `d20261117merge` |

Explanation for the date difference: the revision identifier uses the ordering-phase sequence name (`d20261118ordering`), while the report and file timestamp are dated 2026-11-17. The identifier is a migration revision name, not a calendar timestamp. The disposable test databases are at the ordering revision; `sofra_dev` is not.

## 2. `sofra_dev` untouched check

**VERIFIED**

Read-only metadata check only:

- Connected database: `sofra_dev`
- `alembic_version.version_num`: `d20261117merge`

`sofra_dev` does not contain the ordering migration (`d20261118ordering`). This supports the claim that `sofra_dev` was not migrated by this work. The check was limited to database metadata and did not modify `sofra_dev`.

## 3. Git status

**VERIFIED**

- Current branch: `integration/phase-closure`
- Staged changes: none (`git diff --cached` is empty)
- Changed paths reported by `git status --porcelain`: 63
- No commit, push, merge, reset, rebase, revert, or stash operation was performed during this audit.

Modified and untracked paths:

```text
 M .gitignore
 M SOFRA_DATABASE_COMPATIBILITY_REPORT.md
 M SOFRA_END_TO_END_TEST_REPORT.md
 M SOFRA_FINAL_PHASE_CLOSURE_REPORT.md
 M SOFRA_RELEASE_READINESS_REPORT.md
 M SOFRA_SECURITY_PERFORMANCE_REPORT.md
 M SOFRA_SIX_WORKSTREAMS_CLOSURE_REPORT.md
 M app/(dashboard)/page.tsx
 M app/(dashboard)/settings/page.tsx
 M backend/app/api/routes/orders.py
 M backend/app/core/config.py
 M backend/app/main.py
 M backend/app/models/__init__.py
 M backend/app/models/orders.py
 M backend/app/schemas/orders.py
 M backend/app/services/catalog_ingestion/translations.py
 M backend/app/services/orders.py
 M backend/app/services/otp_providers.py
 M backend/app/services/payments.py
 M backend/pyproject.toml
 M backend/scripts/seed_e2e_environment.py
 M backend/sofra_backend.egg-info/PKG-INFO
 M backend/sofra_backend.egg-info/SOURCES.txt
 M backend/sofra_backend.egg-info/dependency_links.txt
 M backend/sofra_backend.egg-info/requires.txt
 M backend/sofra_backend.egg-info/top_level.txt
 M backend/tests/test_database.py
 M backend/tests/test_migration_graph.py
 M backend/tests/test_order_assistant_tools.py
 M backend/tests/test_orders_integration.py
 M backend/tests/test_security_headers.py
 M backend/uv.lock
 M components/app-shell.tsx
 M components/icons.tsx
 M e2e/dashboard.spec.ts
 M e2e/helpers.ts
 M e2e/import-protection.spec.ts
 M eslint.config.mjs
 M lib/i18n.ts
 M lib/partner.ts
 M lib/types.ts
 M package-lock.json
 M playwright.config.ts
?? .github/
?? .gitleaksignore
?? SOFRA_ANDROID_READINESS_REPORT.md
?? SOFRA_IOS_FREE_CLOUD_BUILD_REPORT.md
?? app/(dashboard)/orders/
?? backend/app/api/routes/deliveries.py
?? backend/app/api/routes/payments.py
?? backend/app/models/ordering.py
?? backend/app/schemas/ordering.py
?? backend/app/services/deliveries.py
?? backend/app/services/order_payments.py
?? backend/migrations/versions/d20261118_core_ordering.py
?? backend/tests/test_core_ordering_payments_delivery.py
?? backend/tests/test_db_failure_handling.py
?? backend/tests/test_paytabs_provider.py
?? docs/evidence/
?? e2e/load/
?? e2e/mobile/
?? e2e/orders.spec.ts
?? mobile/
```

## 4. Six ordering capabilities mapped to implementation and tests

| Capability | Implementation files | Relevant tests |
|---|---|---|
| 1. Cart and checkout/order creation | `backend/app/services/orders.py`; `backend/app/api/routes/orders.py`; `backend/app/schemas/orders.py`; `backend/app/models/orders.py`; `mobile/lib/features/orders/presentation/cart_screen.dart`; `mobile/lib/features/orders/presentation/checkout_screen.dart`; `mobile/lib/features/orders/presentation/payment_screen.dart`; `mobile/lib/features/orders/data/ordering_repository.dart` | `backend/tests/test_orders_integration.py`; `backend/tests/test_core_ordering_payments_delivery.py`; `e2e/orders.spec.ts`; `mobile/test/cart_checkout_test.dart`; `mobile/test/orders_flow_test.dart` |
| 2. Dashboard order operations | `app/(dashboard)/orders/`; `lib/partner.ts`; `e2e/helpers.ts` | `e2e/orders.spec.ts`; `e2e/dashboard.spec.ts` |
| 3. Order lifecycle and cancellation | `backend/app/services/orders.py`; `backend/app/api/routes/orders.py`; `backend/migrations/versions/d20261118_core_ordering.py`; `backend/app/models/orders.py` | `backend/tests/test_orders_integration.py`; `backend/tests/test_core_ordering_payments_delivery.py`; `e2e/orders.spec.ts` |
| 4. PayTabs-order integration | `backend/app/services/payments.py`; `backend/app/services/order_payments.py`; `backend/app/api/routes/payments.py`; `backend/app/models/ordering.py` (`OrderPayment`) | `backend/tests/test_paytabs_provider.py`; `backend/tests/test_core_ordering_payments_delivery.py` |
| 5. Courier, delivery and tracking | `backend/app/services/deliveries.py`; `backend/app/api/routes/deliveries.py`; `backend/app/models/ordering.py` (`Courier`, `Delivery`, `DeliveryEvent`, `CourierLocation`) | `backend/tests/test_core_ordering_payments_delivery.py`; `e2e/orders.spec.ts`; `e2e/helpers.ts` (`releaseCourierDeliveries`) |
| 6. Customer-facing order and tracking experience | `mobile/lib/features/orders/presentation/orders_screen.dart`; `mobile/lib/features/orders/presentation/order_tracking_screen.dart`; `mobile/lib/features/orders/presentation/order_result_screen.dart`; `backend/app/api/routes/deliveries.py` (`/orders/{order_id}/tracking`) | `mobile/test/orders_flow_test.dart`; `e2e/orders.spec.ts` |

## 5. Test result verification

### Backend

**VERIFIED**

- Log: `/tmp/sofra-backend-final.log`
- Result: `851 passed, 4 skipped, 1 warning`
- Database: disposable `sofra_test` with `postgresql+pg8000`

### Playwright

**VERIFIED**

- Log: `/tmp/sofra-e2e-full9.log`
- Result: `31 passed`
- Database: disposable `sofra_e2e`

### Import protection

**VERIFIED**

- Log: `/tmp/sofra-e2e-full9.log`
- Result: `2 passed`

### Flutter

**VERIFIED with correction**

- Log: `docs/evidence/flutter-test-final-audit-20261117.log`
- Result: `141 passed`
- Log: `docs/evidence/flutter-analyze-final-audit-20261117.log`
- Result: `No issues found!`

The claim of `163 passed` in the final blocker report is **NOT VERIFIED** and conflicts with the final audit log showing `141 passed`.

### Dashboard

**VERIFIED**

- Log: `docs/evidence/dashboard-final-audit-20261117.log`
- Sections present: `== lint ==`, `== tsc ==`, `== build ==`
- Build result: `✓ Compiled successfully in 2.8s`; static page generation completed `10/10`.

## 6. Skipped backend tests

**VERIFIED**

All four skipped tests are in:

- `backend/tests/test_ollama_assistant_integration.py`

Skipped test locations:

- line 45
- line 57
- line 73
- line 83

Skip reason: `Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests.`

The catalog ingestion tests were not skipped in this environment because `data/source/menus_ar_2026.md` exists. The four skipped tests are exclusively the intentionally gated Ollama integration tests.

## 7. Importer baseline

**VERIFIED**

Latest plan against `sofra_e2e`:

- total: 2,280
- create: 0
- update: 0
- unchanged: 2,270
- skip: 10
- conflict: 0
- failed: 0

The 10 skipped operations are caused by 5 item records with conflicting duplicate prices:

- `item:896f6af9a5:...-3136db4c` (2.15 vs 2.50 JOD)
- `item:c23b9c9f22:...-9598711d` (13.65 vs 15.65 JOD)
- `item:c23b9c9f22:...-a36cca2c` (15.60 vs 17.60 JOD)
- `item:c23b9c9f22:...-b133ae9f` (17.55 vs 18.60 vs 19.50 JOD)
- `item:c23b9c9f22:...-062308dd` (1.95 vs 3.90 JOD)

Each blocked item also skips its dependent price operation, producing 10 skip operations. These require human price selection before import and are not failures.

## 8. pg8000 fallback review

**VERIFIED for compatibility and scope; NOT VERIFIED for production load/performance**

- `backend/app/core/config.py` accepts `postgresql`, `postgresql+psycopg`, and `postgresql+pg8000`; it normalizes the first two to Psycopg 3 and preserves pg8000.
- `backend/app/db/session.py` uses `timeout` for pg8000 and `connect_timeout` for Psycopg 3.
- `migrations/env.py` uses `timeout` when the driver name ends in `+pg8000`.
- `backend/pyproject.toml` adds `pg8000>=1.31.6` under `[dependency-groups] dev`, not as a runtime dependency.
- `backend/tests/conftest.py` applies an integrity-error shim only when pg8000 is importable.

Production safety assessment:

- Psycopg 3 remains the normalized production path.
- pg8000 is a pure-Python fallback for environments where the Psycopg binary cannot load.
- pg8000 is declared as a dev dependency, so it is not automatically part of a production install.
- The config still permits pg8000 if a production environment explicitly configures it, but that would require installing the dev dependency and is not the intended production path.
- No independent load, throughput, or long-running connection test was performed for pg8000.

## 9. Claims in the final blocker report that cannot be independently substantiated

1. **NOT VERIFIED / incorrect:** `Flutter: 163 passed`  
   The final audit log shows `141 passed`.

2. **VERIFIED:** `Backend: 851 passed, 4 skipped`  
   Substantiated by `/tmp/sofra-backend-final.log`.

3. **VERIFIED:** `Playwright: 31/31`  
   Substantiated by `/tmp/sofra-e2e-full9.log`.

4. **VERIFIED:** `Import protection: 2/2`  
   Substantiated by `/tmp/sofra-e2e-full9.log`.

5. **VERIFIED:** `Dashboard: lint, typecheck, and production build`  
   Substantiated by `docs/evidence/dashboard-final-audit-20261117.log`.

6. **NOT DIRECTLY TESTABLE:** `No further locally resolvable ordering blockers remain`  
   This is an assessment. The local verification is green, but PayTabs and physical GPS acceptance remain outstanding and are owner-blocked.

## 10. Owner-blocked items

**OWNER-BLOCKED**

- PayTabs sandbox/live merchant verification was not performed.
- Physical courier/device GPS verification was not performed.
- No real payment, OTP, paid service, or physical GPS claim is made.

## Conclusion

**VERIFIED:** Backend, Playwright, import protection, dashboard lint/typecheck/build, migration state, `sofra_dev` non-migration, and the four skipped Ollama tests.

**NOT VERIFIED:** The `163 passed` Flutter count; pg8000 production load/performance.

**OWNER-BLOCKED:** PayTabs real acceptance and physical courier/device GPS acceptance.

The overall SOFRA ordering phase remains **OPEN** because PayTabs and physical GPS acceptance are outstanding. Local automated verification is green aside from the Flutter count correction above.