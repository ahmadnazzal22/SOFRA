# Financial Technology Research — KORSERA

**Date:** 2026-11-21 (original research, updated after remediation and Phase 9 evidence)  
**Repository:** `C:\dev\SOFRA`

The original core-phase research introduced **no runtime accounting dependency**. The later upgrade phase added the libraries and fonts recorded in §6. The authoritative, expanded comparison of dashboard/PDF/RBAC/webhook tools is `FINANCIAL_TECHNOLOGY_UPGRADE_RESEARCH.md`.

## 1. Method

Web/GitHub search performed on 2026-11-21 for double-entry ledger libraries, persistence, payment reconciliation, payouts/settlements, COD reconciliation, refunds/chargebacks, webhook verification and idempotency, Arabic PDF engines/fonts, React charts/tables and official documentation. Sources were public pages actually retrieved during this engagement.

## 2. Sources reviewed (original core research)

| Source | What was checked | Decision |
|---|---|---|
| [ekmungai/python-accounting](https://github.com/ekmungai/python-accounting) | MIT, SQLAlchemy/Postgres, IFRS reports, AR/AP aging | **Rejected as dependency**; would replace the tested kernel and create a second source of truth. Design ideas informed reporting scope. |
| [pgr0ss/pgledger](https://github.com/pgr0ss/pgledger) | SQL ledger, idempotency fingerprints, event/recorded timestamps, concurrency | **Rejected as dependency; concepts adopted**: single currency, permanent idempotency binding, `occurred_at` vs `recorded_at`, append-only audit, balances reconstructed from entries. |
| [marcieltorres/open-ledger](https://github.com/marcieltorres/open-ledger) | FastAPI/Alembic fit, maintenance | **Rejected**: low activity, duplicates kernel. |
| [ledger/ledger](https://github.com/ledger/ledger), [beancount/beancount](https://github.com/beancount/beancount) | Deployment/licence | **Rejected**: CLI/file-first, GPL family. |
| [devaccuracy/ledgerforge](https://github.com/devaccuracy/ledgerforge) | Marketplace splits, integer money, audit chain | **Rejected as dependency**; deterministic split/audit ideas noted. |
| [Stripe webhook docs](https://docs.stripe.com/webhooks) | Raw-body HMAC, timestamp, constant-time compare, replay window, event-ID dedupe | **Adopted as provider-neutral pattern**; now implemented in `webhooks.py`. |
| [Stripe webhook idempotency pattern](https://theroadtoenterprise.com/blog/stripe-webhook-idempotency-production) | Verify → dedupe → derive state → idempotent side effects | **Adopted**. |
| [Eco agent payment idempotency + webhooks](https://eco.com/support/en/articles/14846270-agent-payment-idempotency-webhooks) | HMAC over `timestamp.raw_body`, 5-minute replay window | **Adopted** for the test provider and generic verifier. |
| COD workflow sources ([CourierManager](https://couriermanager.com/cod-settlement-software), [Shiplystic](https://shiplystic.com/platform/cod-management), [36TY](https://36tycourier.com/services/cod-services)) | Expected → collected → remitted → discrepancy → payout per order | **Adopted** as `cod_collections → cash_handovers → cod_reconciliations`. |
| [Odoo Marketplace COD (Webkul)](https://webkul.com/blog/odoo-marketplace-cash-on-delivery-cod) | Seller payout separated from cash collection | **Noted**; restaurant/courier/platform accounts remain separate. |
| [Modern Treasury / LedgerSync](https://www.moderntreasury.com/journal/continuous-accounting-building-on-an-open-source-library) | Accounting-system sync | **Deferred**; no approved external accounting system. |
| Local project docs (`docs/finance/*`, `docs/archive/2026-11-20-financial-research/*`, `PRODUCT_ROADMAP.md`) | Prior decisions and blocked approvals | Used as authoritative context. Worktree-only PayTabs adapter was **not** copied. |

## 3. Adopted architecture

1. Keep the existing in-memory double-entry kernel as the authoritative posting engine; do not replace tested accounting primitives.
2. Add `SqlLedgerStore` implementing the existing `LedgerStore` protocol; reconstruct balances from entries, never cache truth.
3. PostgreSQL `NUMERIC(18,3)` for JOD; Decimal-only money layer; no floats.
4. Append-only tables and PostgreSQL triggers plus kernel audit events.
5. Provider-neutral payment core with raw-byte HMAC verification, dedupe, status history and reconciliation. Concrete providers fail closed until explicitly configured.
6. Business policy is explicit input: commission, refund commission treatment, discount bearer, COD variance treatment and settlement approval are never invented.
7. Original exports used UTF-8-BOM CSV and a dependency-free ASCII PDF. This was **superseded** in §6 by a real Arabic RTL PDF after the upgrade phase.

## 4. Rejected complexity

- No accounting framework replacing the kernel.
- No multi-currency conversion (JOD only).
- No copying worktree-only provider adapters without credentials/owner approval.
- No external accounting-system synchronization.
- No heavyweight workflow/queue/Excel dependency for this phase.

## 5. Corrected open external dependencies

- Payment provider credentials and webhook signing secret. Only the local `test` adapter is registered, gated by `SOFRA_ENVIRONMENT=test`.
- Production webhook adapters/secrets must be approved and implemented per provider.
- Accountant sign-off on the chart and journal templates.
- Business decisions on commission rates, discount bearer defaults, refund commission treatment and COD variance write-off.
- Real authenticated browser credentials for the live dashboard run.
- Production packaging of the PDF renderer runtime (Node + Chromium) is a separate deployment decision; local evidence does not prove the backend image contains it.

The Arabic font/licence decision is **resolved** for the fallback: self-hosted SIL OFL Amiri Regular/Bold. The original report's "font pending" line was stale.

## 6. Upgrade-phase additions and corrections

| Library / asset | Version | Purpose | Evidence / reason |
|---|---:|---|---|
| `weasyprint` | 70.0 | Researched primary HTML→PDF engine | Installed; import failed on this host with `OSError: cannot load library 'libgobject-2.0-0'`. Kept as an **optional extra** for environments with native Pango/GLib/HarfBuzz. |
| Playwright Chromium (already in repo via `@playwright/test` 1.65.1) | existing | Documented fallback PDF engine | Renders real bidi/RTL. Local Chromium build `chromium-1255` used successfully. |
| `pypdf` | 7.1.1 | Test-only PDF text extraction oracle | Added to backend dev dependencies; proved real Arabic round-trip. |
| Amiri Regular/Bold, OFL 1.1 | Google Fonts | Arabic PDF font | Chromium maps Noto Sans Arabic to presentation forms; Amiri preserves real Unicode letters and lam-alef order. Fonts and licence self-hosted under `backend/app/assets/fonts/`. |
| `recharts` | 3.11.0 | Dashboard charts | Chosen in `FINANCIAL_TECHNOLOGY_UPGRADE_RESEARCH.md`; implemented as client-side trend and payables composition charts fed only by finance API values. |
| `@tanstack/react-table` | 9.3.1 | Headless table state: sorting/filtering/pagination | Implemented for journal, trial-balance and audit tables using the v9 API; no v8 compatibility shim. |
| `react-is` | 19.3.0 | Recharts 3 peer requirement | Installed with `--save-exact` to match React 19.3.0; no peer warnings in the final build. |

No prerelease/nightly package, paid font, AGPL authoring engine, bulk dependency update, weakening of tests or stable-architecture replacement was accepted. The switch from WeasyPrint to Playwright is justified by the recorded native-library failure and the documented fallback policy.

Phase 9 verification: `npm install --save-exact recharts@3.11.0 @tanstack/react-table@9.3.1 react-is@19.3.0` exited 0; `npx tsc --noEmit`, targeted `npx eslint`, and `npx next build` each exited 0. `npm audit --omit=dev --json` reports 0 production vulnerabilities; the initial 7 moderate `npm audit --json` advisories were dev-only transitive ESLint tooling findings; final dev-inclusive audit is exit 0 / 0 vulnerabilities after the pinned override, with no bulk update. Real authenticated browser verification remains `BLOCKED`.
