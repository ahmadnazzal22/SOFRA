# SOFRA — Arabic/English Localization & RTL UX Complete Closure Report (Workstream 4)

**Surfaces audited:** Flutter client `C:\dev\SOFRA-flutter-app` (AR/EN ARB + `flutter_localizations`, RTL-aware locale), Partner web/dashboard `C:\dev\SOFRA\.worktrees\integration` (`lib/i18n.ts` 314 keys, Next.js App Router, `dir/lang` bootstrap), backend user-facing messages/schemas where applicable.  
**Protected main checkout:** `C:\dev\SOFRA` — **not modified**.  
**Date:** 2026-11-18

## 1. Research log

| Problem | Queries / sources | Candidates | Selected & why | Result |
|---|---|---|---|---|
| Locale-correct currency/number display | Flutter `intl`/gen-l10n ARB localization; CLDR conventions for JOD (Arabic `د.أ`, English `JOD`) | Hardcoded symbol vs ARB-driven label vs full `NumberFormat.currency` | **ARB-driven `jodSymbol`** (minimal, preserves existing 3-dp amount formatting and backend numeric contract) with regression tests | Fixed: EN no longer shows Arabic currency symbol. |
| RTL/LTR document direction | W3C/MDN logical properties & `dir/lang`; Next.js hydration patterns; Flutter `Directionality`/locale | Per-component hacks vs root `dir/lang` + logical layout | **Root-level direction** already present: Flutter locale controller (default `ar`, RTL) + web `<html lang/dir>` bootstrap + `directionOf(locale)`; verified in tests/code | No systemic direction defect found. |

## 2. Audit findings and fixes

### Flutter (`C:\dev\SOFRA-flutter-app`)
- **Parity:** `app_ar.arb`/`app_en.arb` **63/63 keys, 0 missing, 0 empty**. Added `jodSymbol` (AR `د.أ`, EN `JOD`) and regenerated.
- **RTL/LTR:** Locale persisted (`sofra_locale`, default Arabic) with RTL direction; `rtl_ltr_test.dart` and responsive/locale tests **pass**.
- **Defect fixed:** JOD price rendering hardcoded Arabic symbol in all locales → now uses localized `AppLocalizations.of(context).jodSymbol` (`catalog_search_result.dart`, `chat_screen.dart`). **Regression:** `test/price_format_test.dart`.
- **Remaining gaps (evidenced):** **53 hardcoded Arabic UI string literals** remain in chat flow/view-model/welcome (e.g. chat screen 43, view model 8) — not yet externalized to ARB, so English locale will still show Arabic copy in those specific chat surfaces. Backend enum/identifier values are not translated (correct). Full extraction/refactor of every chat literal was not completed in this pass to avoid risky behavior changes without broader test harness; documented as residual work.
- **Direction/mixed content:** Phone/price values rendered as data; no BiDi control characters introduced.

### Website / Partner dashboard (`.worktrees/integration`)
- **Catalog:** `lib/i18n.ts` defines **314 message keys**, each with `{ar,en}`. Direction helper `directionOf`; default `ar`.
- **Direction/layout:** `app/layout.tsx` sets `<html lang="ar" dir="rtl">` with pre-paint locale bootstrap script (`localStorage sofra.partner.locale`) and `suppressHydrationWarning` (intentional). `components/language-switcher.tsx` present.
- **Usage/parity checks:** 42 keys not found by literal-string reference scan (may include dynamic/planned keys) — **no missing translations detected**.
- **Defect fixed (this pass):** the keyboard bypass link in `app/layout.tsx` hardcoded the Arabic label `تخطَّ إلى المحتوى` even though `nav.skipToContent` already existed in the catalog, so English users' screen readers were announced Arabic. Extracted to a client component `components/skip-link.tsx` that renders `t("nav.skipToContent")`, and moved it inside `AppProviders` (the locale context) in `layout.tsx`. Verified with `npm run lint` and `npm run build`.
- **Intentionally static, not a defect:** `export const metadata` in `layout.tsx` is server-rendered before any locale is known and is already bilingual (`سُفرة — بوابة الشراكة | SOFRA Partner` plus a bilingual description); `globals.css` Arabic text is a source comment, not UI. Small compact affordances in `language-switcher.tsx`/`wordmark.tsx` (brand mark, `ع`/`EN` glyphs) are deliberate language selectors, not user-facing prose.
- **Lint/build:** `npm run lint` and `npm run build` **passed after the fix** (11/11 static pages generated, unchanged route set).

### Backend
- API error contracts use stable codes/messages; validation handler strips submitted values (security). Domain identifiers/enums remain canonical (not translated).

## 3. Automated/visual evidence

| Command | Result |
|---|---|
| Flutter `flutter analyze` | **No issues** |
| Flutter `flutter test` | **28 passed, 0 failed** (includes RTL/l10n/locale persistence/welcome/profile/location/chat + price localization regression) |
| Web `npm run lint` | **Pass** |
| Web `npm run build` | **Pass** |
| Python parity audit (ARBs) | **63/63, no gaps** |

Screenshots/Playwright visual RTL runs were **not executed** in this environment (requires running app servers/browsers against seeded state).

## 4. Files changed (this pass)

- `C:\dev\SOFRA-flutter-app`: `app_ar.arb`, `app_en.arb`, generated `app_localizations*.dart`, `catalog_search_result.dart`, `chat_screen.dart`, `test/price_format_test.dart` (currency localization fix + test).
- `C:\dev\SOFRA\.worktrees\integration`: `components/skip-link.tsx` (**new**), `app/layout.tsx` (skip link now locale-driven) — web localization fix.
- `C:\dev\SOFRA\.worktrees\integration\RTL_LOCALIZATION_COMPLETE_CLOSURE_REPORT.md` (this report).

## 5. External blockers

- Native speaker/market review for Jordanian Arabic tone across all dynamic/catalog content and notification copy.
- Visual QA screenshots across breakpoints/browsers/devices require runnable preview/E2E environment.

## 6. GO / NO-GO

| Area | Decision |
|---|---|
| Flutter ARB parity, RTL scaffolding/tests, currency localization correctness | **GO (scoped)** |
| Flutter chat-flow full string externalization for perfect EN parity | **NO-GO (residual)** — 53 hardcoded Arabic literals remain in chat surfaces |
| Web i18n key completeness, RTL `dir/lang` bootstrap, build/lint | **GO (scoped)** — includes the localized skip link added in this pass |
| Exhaustive visual/linguistic sign-off | **NO-GO (external/manual)** |

**Workstream 4 overall: CONDITIONAL GO** — critical localization defect fixed and verified, parity/direction foundations strong; complete extraction of all chat literals and human visual/linguistic QA remain.
