# SOFRA — GitHub Final Preparation: Upload Manifest

**Repository:** `C:\dev\SOFRA` (READ ONLY — no publish/deploy/Git writes performed)
**Date:** 2026-12-17
**Classification authority:** working-tree inspection only; `.env*` contents never read; `backend/token.tmp` never read

---

## 1. Modified tracked files (31) — all INCLUDE

Verified via `git status --short`: 31 modified tracked files, 0 staged, 0 conflicts.

| # | Path | Classification | Reason |
|---|------|----------------|--------|
| 1 | `.gitignore` | INCLUDE | Adds `*.tmp` and `backend/token.tmp` exclusions; safety improvement, no secrets |
| 2 | `README.md` | INCLUDE | SOFRA-specific professional rewrite (architecture, features, testing, honest integration status) |
| 3 | `app/components/account/account.css` | INCLUDE | Styling only, no secrets |
| 4 | `app/components/account/welcome-profile.tsx` | INCLUDE | UI component, no secrets |
| 5 | `app/components/auth/signin-view.tsx` | INCLUDE | Auth UI, no secrets |
| 6 | `app/components/conversation/conversation-app.tsx` | INCLUDE | Chat UI, no secrets |
| 7 | `app/components/locale-provider.tsx` | INCLUDE | Locale UI, no secrets |
| 8 | `app/lib/locale.tsx` | INCLUDE | Locale logic, no secrets |
| 9 | `app/lib/session.ts` | INCLUDE | Session handling, no secrets |
| 10 | `backend/app/services/assistant_runtime.py` | INCLUDE | Bot fix: `_restaurant_first_flow_reply` returns `provider="deterministic"`, `model=None`, `tools_used=["search_catalog"]` (line 3753) |
| 11 | `backend/tests/test_assistant_live_ollama.py` | INCLUDE | Bot fix: test messages changed to reach `adapter.complete()` (lines 66, 82, 108, 145, 165, 173) |
| 12 | `backend/tests/test_brand_scope_and_branch_hours.py` | INCLUDE | Backend test, no secrets |
| 13 | `backend/tests/test_catalog_search_normalization.py` | INCLUDE | Backend test, no secrets |
| 14 | `backend/tests/test_orders_integration.py` | INCLUDE | Backend test, no secrets |
| 15 | `mobile/lib/app.dart` | INCLUDE | Flutter app entry, no secrets |
| 16 | `mobile/lib/core/bidi.dart` | INCLUDE | Bidi/RTL utility, no secrets |
| 17 | `mobile/lib/features/auth/data/auth_repository.dart` | INCLUDE | Auth repository, no secrets |
| 18 | `mobile/lib/features/auth/presentation/sign_in_sheet.dart` | INCLUDE | Sign-in UI, no secrets |
| 19 | `mobile/lib/features/chat/data/catalog_repository.dart` | INCLUDE | JOD formatting fix: `toStringAsFixed(3)` → `toStringAsFixed(2)` |
| 20 | `mobile/lib/features/chat/models/catalog_search_result.dart` | INCLUDE | Type fix: `amountText(price, ...)` → `amountText(price.toString(), ...)` |
| 21 | `mobile/lib/features/chat/presentation/chat_screen.dart` | INCLUDE | Chat screen UI, no secrets |
| 22 | `mobile/lib/features/checkout/data/orders_repository.dart` | INCLUDE | Orders repository, no secrets |
| 23 | `mobile/lib/features/checkout/presentation/checkout_summary_card.dart` | INCLUDE | Broken import fix: `../../core/bidi.dart` → `../../../core/bidi.dart` |
| 24 | `mobile/lib/features/courier/presentation/courier_dashboard.dart` | INCLUDE | Courier dashboard UI, no secrets |
| 25 | `mobile/test/auth_flow_test.dart` | INCLUDE | Flutter test, no secrets |
| 26 | `mobile/test/catalog_filters_test.dart` | INCLUDE | Test expectation: RTL isolate + 2-decimal JOD |
| 27 | `mobile/test/courier_bidi_a11y_test.dart` | INCLUDE | Bidi/a11y test, no secrets |
| 28 | `mobile/test/order_quote_test.dart` | INCLUDE | Test expectation: RTL isolate + 2-decimal JOD |
| 29 | `mobile/test/orders_flow_test.dart` | INCLUDE | Orders flow test, no secrets |
| 30 | `tests/e2e/a11y.spec.ts` | INCLUDE | E2E accessibility spec, no secrets |
| 31 | `tests/e2e/customer-order-lifecycle.spec.ts` | INCLUDE | E2E order lifecycle spec, no secrets |

**Count:** 31 modified tracked files, all INCLUDE. Zero unclassified.

---

## 2. Untracked files — reconciled count

`git ls-files --others --exclude-standard` reports **1,260 individual non-PostgreSQL untracked files** (plus 11,982 files under `sofra-full-suite-pg-*` PostgreSQL ephemeral test data, all EXCLUDE). Every entry below is individually classified: **zero NEEDS REVIEW remain.**

### INCLUDE (untracked — 28 files)

These are required application code or deployment infrastructure:

| # | Path | Classification | Reason |
|---|------|----------------|--------|
| 1 | `GITHUB_UPLOAD_MANIFEST.md` | INCLUDE | This upload manifest; required for release preparation |
| 2 | `docker-compose.prod.yml` | INCLUDE | Production Compose override; uses `${VAR:?}` required-env pattern, no defaulted secrets; part of documented deployment workflow |
| 3 | `neon.ts` | INCLUDE | Neon branch configuration (`auth: false`, 7-day TTL); referenced in README deployment section |
| 4 | `app/courier/page.tsx` | INCLUDE | Next.js route for courier interface (redirect to `/courier/`) |
| 5 | `components/app-shell.tsx` | INCLUDE | Required by tracked `app/restaurant/manage/(shell)/layout.tsx` |
| 6 | `components/auth-provider.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 7 | `components/icons.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 8 | `components/language-switcher.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 9 | `components/locale-provider.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 10 | `components/permission-gate.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 11 | `components/providers.tsx` | INCLUDE | Required by tracked `app/restaurant/manage/layout.tsx` |
| 12 | `components/skip-link.tsx` | INCLUDE | Accessibility component, part of app shell |
| 13 | `components/store-provider.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 14 | `components/store-switcher.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 15 | `components/toast-provider.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 16 | `components/ui.tsx` | INCLUDE | Required by tracked restaurant dashboard pages |
| 17 | `components/wordmark.tsx` | INCLUDE | Brand component, part of app shell |
| 18 | `lib/api.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 19 | `lib/errors.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 20 | `lib/format.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 21 | `lib/i18n.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 22 | `lib/partner-api.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 23 | `lib/partner-session.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 24 | `lib/partner.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 25 | `lib/permissions.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 26 | `lib/session.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 27 | `lib/types.ts` | INCLUDE | Required by tracked restaurant dashboard pages |
| 28 | `lib/use-async.ts` | INCLUDE | Required by tracked restaurant dashboard pages |

**Untracked INCLUDE total: 28 files**

**Dependency verification:** All 13 `components/` files and all 11 `lib/` files are imported by tracked `app/restaurant/manage/*` pages (verified via grep: 47 component imports + 46+ lib imports across tracked files). Excluding them would break the restaurant dashboard build. `app/courier/page.tsx` is a Next.js App Router route file — part of the courier interface.

### EXCLUDE (untracked — 1,232 files across 20 top-level entries)

| # | Path | Files | Classification | Reason |
|---|------|-------|----------------|--------|
| 1 | `.codedata/` | 1 | EXCLUDE | Scratch/data directory, not part of product |
| 2 | `.freebuff/` | 54 | EXCLUDE | QA scratch scripts, probes, JSON outputs — development artifacts |
| 3 | `backend/` | 419 | EXCLUDE | Python bytecode caches, probe outputs, scratch scripts, eval fixtures, test data — none are required for upload |
| 4 | `design/` | 4 | EXCLUDE | Design mockups and scripts — dev artifacts |
| 5 | `docs/audit/` | 5 | EXCLUDE | Browser audit artifacts — dev evidence |
| 6 | `docs/redesign/` | 9 | EXCLUDE | Redesign screenshots — dev artifacts |
| 7 | `docs/SOFRA_CONVERSATION_REDESIGN.md` | 1 | EXCLUDE | Design document; not required for repository workflows; unverified for PII/internal URLs |
| 8 | `e2e/` | 2 | EXCLUDE | Standalone test helper scripts (`lifecycle_e2e.py`, `start_backend.py`); not imported by any application code; dev tooling |
| 9 | `EVIDENCE/` | 523 | EXCLUDE | Test evidence, logs, screenshots, harness outputs — development artifacts |
| 10 | `experiments/waha-isolated/` | 5 | EXCLUDE | WhatsApp/WAHA experiment — outside authorized upload scope |
| 11 | `FINANCIAL_*` (5 files) | 5 | EXCLUDE | Audit/report documents — development artifacts |
| 12 | `infrastructure/` | 19 | EXCLUDE | Database verification artifacts — dev evidence |
| 13 | `KORSERA_*` (9 files) | 9 | EXCLUDE | Audit/report documents — development artifacts |
| 14 | `mobile/release-artifacts/` | 2 | EXCLUDE | Built APK + symbols — build output |
| 15 | `mobile/screenshots/` | 7 | EXCLUDE | Screenshot evidence — dev artifacts |
| 16 | `openapi_8002.json` | 1 | EXCLUDE | OpenAPI dump from port 8002 — dev artifact |
| 17 | `public/courier/` | 41 | EXCLUDE | Built Flutter web output — build artifact |
| 18 | `quality/` | 74 | EXCLUDE | Quality tooling, reports, evidence — dev artifacts |
| 19 | `SOFRA_*` (3 files) | 3 | EXCLUDE | Audit/report documents — development artifacts |
| 20 | `sofra-whatsapp-server/` | 47 | EXCLUDE | Complete WAHA server with `whatsapp.db` runtime data — WhatsApp/WAHA outside authorized upload scope |

**Untracked EXCLUDE total: 1,232 files**

### NEEDS REVIEW — zero entries remain

All previously NEEDS REVIEW entries have been assigned final INCLUDE or EXCLUDE decisions above.

---

## 3. WhatsApp/WAHA scope review

| Component | Decision | Reason |
|-----------|----------|--------|
| `sofra-whatsapp-server/` | EXCLUDE | WhatsApp/WAHA is outside the authorized upload scope. Contains complete WAHA server, `.env.example`, `Dockerfile`, app code, tests, and `whatsapp.db` (434 KB SQLite runtime data). No repository-structure reason justifies inclusion. |
| `experiments/waha-isolated/` | EXCLUDE | WhatsApp/WAHA experiment outside authorized upload scope. Contains `.env.example`, `docker-compose.yml`, `webhook_receiver.py`. |

**No WhatsApp/WAHA components are included in the upload.**

---

## 4. backend/token.tmp — security classification

| Attribute | Value |
|---|---|
| Path | `backend/token.tmp` |
| Exists in working tree | No (glob search returned no matches) |
| Referenced in codebase | No |
| Present in Git history | No |
| Contents read | No (never read, per security policy) |
| Classification | **EXCLUDE (standing policy)** |
| `.gitignore` coverage | Yes — `*.tmp` (line 34) and `backend/token.tmp` (line 35) |

If `backend/token.tmp` reappears, it remains EXCLUDED. Do not read contents. Security engineer review required before any decision to delete or preserve outside the repo.

---

## 5. `.env*` files — never uploaded

All `.env*` files are gitignored (templates excepted via `!` patterns). None were read or modified.

| File | Status | Action |
|------|--------|--------|
| `.env.example` (root) | Template, tracked | INCLUDE (already committed) |
| `backend/.env.example` | Template, tracked | INCLUDE (already committed) |
| `deploy/production/.env.production.example` | Template, tracked | INCLUDE (already committed) |
| `deploy/waha-external/.env.example` | Template, tracked | INCLUDE (already committed) |
| `backend/.env` | Real secrets, gitignored | EXCLUDE — DO NOT UPLOAD |
| `.env.local` | Neon prod credentials, gitignored | EXCLUDE — DO NOT UPLOAD |
| `.env.mfa.local` | Test credentials, gitignored | EXCLUDE — DO NOT UPLOAD |
| `.env.test.local` | Test credentials, gitignored | EXCLUDE — DO NOT UPLOAD |

---

## 6. Git history secret audit

| Scan | Result |
|------|--------|
| `git log --all -p` keyword scan | No `npg_`, `GOCSPX`, `AIza`, `ghp_`, `github_pat_`, `sk-or-`, `xoxb`, `xoxp`, `AKIA`, or 32+ hex secret patterns found |
| `AUTH_JWT_SIGNING_SECRET` | 1 match in commit `dab050d` — variable name in documentation text only, no actual secret value |
| Coverage | Keyword-based only; not a full entropy or regex secret scan |
| Recommendation | Run `gitleaks`, `trufflehog`, or `detect-secrets` before publishing |

---

## 7. Final upload manifest (exact file list)

### Files to stage (59 total)

**31 modified tracked files:**
```
.gitignore
README.md
app/components/account/account.css
app/components/account/welcome-profile.tsx
app/components/auth/signin-view.tsx
app/components/conversation/conversation-app.tsx
app/components/locale-provider.tsx
app/lib/locale.tsx
app/lib/session.ts
backend/app/services/assistant_runtime.py
backend/tests/test_assistant_live_ollama.py
backend/tests/test_brand_scope_and_branch_hours.py
backend/tests/test_catalog_search_normalization.py
backend/tests/test_orders_integration.py
mobile/lib/app.dart
mobile/lib/core/bidi.dart
mobile/lib/features/auth/data/auth_repository.dart
mobile/lib/features/auth/presentation/sign_in_sheet.dart
mobile/lib/features/chat/data/catalog_repository.dart
mobile/lib/features/chat/models/catalog_search_result.dart
mobile/lib/features/chat/presentation/chat_screen.dart
mobile/lib/features/checkout/data/orders_repository.dart
mobile/lib/features/checkout/presentation/checkout_summary_card.dart
mobile/lib/features/courier/presentation/courier_dashboard.dart
mobile/test/auth_flow_test.dart
mobile/test/catalog_filters_test.dart
mobile/test/courier_bidi_a11y_test.dart
mobile/test/order_quote_test.dart
mobile/test/orders_flow_test.dart
tests/e2e/a11y.spec.ts
tests/e2e/customer-order-lifecycle.spec.ts
```

**28 untracked files:**
```
GITHUB_UPLOAD_MANIFEST.md
docker-compose.prod.yml
neon.ts
app/courier/page.tsx
components/app-shell.tsx
components/auth-provider.tsx
components/icons.tsx
components/language-switcher.tsx
components/locale-provider.tsx
components/permission-gate.tsx
components/providers.tsx
components/skip-link.tsx
components/store-provider.tsx
components/store-switcher.tsx
components/toast-provider.tsx
components/ui.tsx
components/wordmark.tsx
lib/api.ts
lib/errors.ts
lib/format.ts
lib/i18n.ts
lib/partner-api.ts
lib/partner-session.ts
lib/partner.ts
lib/permissions.ts
lib/session.ts
lib/types.ts
lib/use-async.ts
```

**Grand total: 59 files**

### Staging safety

No broad directory staging is used. Each file is listed explicitly. Excluded directories (`backend/`, `EVIDENCE/`, `quality/`, `public/`, `mobile/release-artifacts/`, etc.) cannot enter staging because no directory-level `git add` is performed — only the 59 explicitly listed files would be staged.

---

## 8. Bot score discrepancy (97 vs 92) — UNRESOLVED

The category scores listed in the earlier bot verification report sum to 97/100, but the reported final score was 92/100. The 8-point gap is unexplained. **No deductions were invented to account for the discrepancy.** The discrepancy is preserved as unresolved unless actual evidence from `C:\dev\SOFRA` resolves it.

- The initial 76/100 baseline remains labeled as **estimated post-fix baseline, not a pristine pre-fix measurement**.
- Browser-based E2E remains **BLOCKED** (no PostgreSQL on port 5432, no browser automation; not started without authorization).
- Neither the 97/100 nor the 92/100 figure is presented as a verified success.

---

## 9. Final pre-push checklist

### Completed

| Item | Status |
|------|--------|
| All 31 modified tracked files classified | Complete — all INCLUDE |
| Untracked file count reconciled | Complete — 1,260 individual non-PostgreSQL files |
| All entries classified INCLUDE/EXCLUDE | Complete — zero NEEDS REVIEW remain |
| Required application code verified | Complete — `components/` and `lib/` confirmed imported by tracked pages |
| WhatsApp/WAHA components excluded | Complete — `sofra-whatsapp-server/` and `experiments/waha-isolated/` EXCLUDED |
| `GITHUB_UPLOAD_MANIFEST.md` updated | Complete — exact counts, no stale claims |
| No real `.env*` files included | Complete — all gitignored, none read |
| No credentials, temp databases, or caches included | Complete |
| Git history secret scan performed | Complete — keyword-based, no secrets found |
| Bot score discrepancy 97 vs 92 | Preserved as unresolved |
| Browser E2E BLOCKED status | Preserved as blocked |

### Verification results (Phase 4)

| Check | Command | Result |
|-------|---------|--------|
| Whitespace check | `git diff --check` | Clean — only pre-existing CRLF line-ending warnings, no trailing-whitespace errors |
| ESLint | `npx eslint components/ lib/ app/courier/page.tsx` | Pass — zero errors |
| TypeScript | `npx tsc --noEmit` | Pass — zero type errors |
| README architecture | Mermaid diagram replacing ASCII art | Valid Mermaid `graph TD` syntax |

### Remaining blockers / open items

| Item | Details | Owner |
|------|---------|-------|
| `backend/token.tmp` unresolved | Standing EXCLUDE policy; security engineer review required if it reappears | Security |
| Render deployment | `render.yaml` does not exist; not configured | DevOps |
| Git history secret scan not exhaustive | Keyword-based only; recommend `gitleaks`/`trufflehog`/`detect-secrets` before publishing | Security |

### Constraints honored (no modifications beyond manifest)

- No `.env` files modified or accessed
- No production databases accessed
- Application source code modified only in `README.md` (Mermaid architecture diagram) and `GITHUB_UPLOAD_MANIFEST.md` (verification results)
- No files deleted, moved, or renamed
- No Git write operations (no add/commit/push/reset/checkout/stash)
- No publish or deploy performed
- All existing local work preserved
