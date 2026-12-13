# SOFRA — UI Engineering Hardening, Round 2

Date: 2026-11-14
Scope: frontend correctness, performance, accessibility and a permanent regression suite.
No redesign, no dependency upgrades beyond the two test-only packages listed below.

## 1. Inputs inspected

- `docs/audit/report.json` (round 1 browser sweep, preserved as `report-round1.json`)
- `docs/audit/browser-audit.mjs` (temporary Playwright/axe harness)
- `docs/audit/lighthouse-signin.json` (round 1 mobile Lighthouse)
- existing uncommitted work in `app/`, `backend/`, `proxy.ts`, `next.config.ts`

Round 1 findings that were still reproducible: the assistant-tool **503** on every
conversation load, missing skip link, form errors not associated with inputs, an
account menu with no keyboard navigation, 11px cart-line metadata, and a `/signin`
document that ships **without its form**.

Round 1 findings that were **not** reproducible: horizontal overflow, clipped text,
small tap targets (0 in all 40 views), axe violations (0 in 30 pages).

## 2. Performance (mobile Lighthouse, same conditions as round 1)

Conditions: `lighthouse@13.6.0`, mobile form factor, simulated throttling
(1638 kbps / 150 ms RTT / 4× CPU), Chrome headless, `http://127.0.0.1:3000/signin`
(production build served by `next start`).

### The reported 4.0 s

Round 1 trace (`lighthouse-signin.json`): FCP 912 ms, **LCP 3964 ms**, TBT 140 ms,
perf 0.86. LCP element was `div.auth-page > main.auth-panel > div.auth-card > p.auth-fine`,
and its LCP breakdown was `elementRenderDelay = 3508 ms` with only `456 ms` TTFB.
A render delay of that size after a 0.9 s first paint is the signature of a paint that
waits for JavaScript.

Confirmed root cause: `/signin` returned

```html
<div style="min-height:100dvh;background:var(--paper)"></div>
```

instead of the form. `SignInView` called `useSearchParams()`, which forced the whole
view out of the prerendered HTML (the page's Suspense boundary rendered its fallback),
so the *entire* sign-in surface — including the LCP text block — was painted only after
the JS chunk loaded and hydrated. The first paint was an empty ivory div.

### Fix

- `app/components/auth/signin-view.tsx`: `next` is now resolved from
  `window.location.search` when sign-in is submitted (same open-redirect guard), instead
  of `useSearchParams()` during render.
- `app/signin/page.tsx`: the now-unnecessary `<Suspense>` wrapper is gone.

Result: `/signin` HTML is 12,408 bytes containing the card, fields and fine print
(was 9,620 bytes with an empty shell). The form now paints with zero JavaScript, which
is covered by a test (`the sign-in form is server-rendered without JavaScript`).

Font work: `Rubik` shipped weight 500 although only 600/700 are used, so the configuration
was trimmed (`app/layout.tsx`). Preloaded font files went from 10 to 8. Typography,
families and subsets are unchanged.

### Measurements

| Build | Run 1 | Run 2 | Run 3 | Median LCP | Perf | TBT |
|---|---|---|---|---|---|---|
| Round 1 evidence (`lighthouse-signin.json`) | 3964 ms | — | — | 3964 ms | 0.86 | 140 ms |
| Round 2 re-measure, old build (`lh-before-1..3.json`) | 914 | 915 | 909 | 914 ms | 0.99 | 94–114 ms |
| Font trim only (`lh-after-1..5.json`) | 922 | 916 | 918 / 945 / 924 | 922 ms | 0.96–0.99 | 106–236 ms |
| Final, SSR sign-in (`lh-final-1..3.json`) | 914 | 918 | 909 | 914 ms | 0.99 | 96–110 ms |

Final LCP breakdown: TTFB 7–9 ms, element render delay 300–304 ms (was 3508 ms in the
4 s trace). Font payload on the page: 261 KB / 10 files before and after; the 2 removed
preloads were unused Rubik 500 files.

Honest reading: the 4.0 s was **not reproducible** on a warm server (six runs across two
builds measured 0.91–0.95 s), so there is no warm-case speedup to claim. What did change
is the failure mode: the LCP element no longer depends on JS/hydration, which is the
mechanism the 4 s trace showed.

## 3. Conversation capability probe (HTTP 503)

Traced path: `conversation.ts` → `tools.ts:runTool` → `POST /api/console/assistant/tools/execute`
→ BFF relay `app/api/console/[...path]/route.ts` → `backend/app/api/routes/assistant.py`.
The router carries `Depends(require_test_environment)`, so with `SOFRA_ENVIRONMENT != "test"`
every call returns `503 "This endpoint is available only in the test environment."`.
The frontend then fell back to the public catalog (`/api/catalog/search`), which is why
results were still correct — but the first message of each page load paid a failed
request and logged a console error.

Fix (no gate removed, no logging suppressed):

- `backend/app/api/deps.py`: `is_test_environment()` extracted as the single source of truth;
  `require_test_environment()` uses it and still raises 503.
- `backend/app/api/routes/assistant.py`: new `GET /assistant/capabilities`
  (authenticated via `get_current_user`, **not** test-gated) returning
  `{"tools": bool, "chat": bool}`.
- `app/lib/tools.ts`: one capability read per page load; when `tools` is false the tool
  surface is skipped and the existing public-catalog fallback runs. If the probe itself
  fails (older backend, network error) the previous behaviour is kept, so failures are
  still surfaced rather than swallowed.

Verification: `GET /assistant/capabilities` unauthenticated → `401 Authentication required.`
(auth preserved); `POST /assistant/tools/execute` still `503` when called directly (gate
preserved). Browser sweep: **0** 503 responses across 10 conversation loads (round 1: 10).
Regression test: `does not provoke the test-gated assistant tool 503`.

## 4. Permanent frontend regression suite

Tooling: `@playwright/test@1.65.1` (Apache-2.0, actively maintained) and
`axe-core@4.14.0` (MPL-2.0, already present transitively via `eslint-plugin-jsx-a11y`).
Both are dev-only; no runtime dependency changed. Browsers are not downloaded — the suite
runs the locally installed Chrome (`channel: "chrome"`).

- `playwright.config.ts` — one worker, production server reused via `webServer`
  (`reuseExistingServer: true`), base URL and credentials overridable by env.
- `tests/e2e/helpers.ts` — sign-in, locale seeding, reply waiting, axe runner.
- `tests/e2e/auth.spec.ts` — signed-out redirect, invalid credentials + `aria-describedby`,
  successful RTL sign-in, language switch persistence, **JavaScript-free sign-in paint**.
- `tests/e2e/conversation.spec.ts` — greeting, message submission, thread/session restore on
  reload, network-failure bubble, location dialog focus/Escape/focus-return, account-menu
  keyboard navigation, no 503 probe.
- `tests/e2e/navigation.spec.ts` — signed-out deep link, external `next` rejection, retired
  routes (`/restaurants`, `/cart`, `/assistant`) landing on the conversation.
- `tests/e2e/a11y.spec.ts` — axe (WCAG 2.2 A/AA + best practice) on sign-in and conversation
  in both locales, skip link as first tab stop and focus transfer to `#main`.
- `tests/e2e/responsive.spec.ts` — 320/390/768/1280 layouts without horizontal overflow,
  composer and send control present at every width.

Run: `npm run test:e2e` → **20 passed (20.1 s)**, exit 0.

## 5. Remaining accessibility issues

| Issue | State |
|---|---|
| Skip-to-content link | Added (`app/components/ui/skip-link.tsx`) to both customer surfaces, localized, first tab stop, focuses `#main` (`tabIndex={-1}`). CSS fixed for RTL/LTR centring. |
| Form errors ↔ inputs | `#auth-error` is referenced by `aria-describedby` on the phone/password/code inputs with `aria-invalid` while the error is shown. |
| Account menu keyboard | Focus enters the menu on open, ↑/↓ wrap, Home/End, Escape closes and returns focus to the trigger, Tab closes it, outside click still closes. |
| Small metadata text | `.cnv-cartLineMeta` raised from 11px to 12px. It is the only sub-12px metadata style in cards; badges keep 11px numerals. |

Re-verified: axe-core 0 violations across 30 page/locale/viewport combinations;
keyboard paths above covered by tests; dialog Escape + focus restore still true in all
10 viewport/locale runs.

## 6. Validation (exact commands, exit codes)

| Command | Exit | Result |
|---|---|---|
| `npx tsc --noEmit` | 0 | no errors |
| `npx eslint app tests playwright.config.ts` | 0 | no findings |
| `npm run build` | 0 | 16 routes, `/signin` and `/` prerendered |
| `npx playwright test --reporter=list` | 0 | 20 passed (20.1 s) |
| `node docs/audit/browser-audit.mjs` | 0 | 40 views, 30 axe pages, 0 violations, 0 overflow, 0 small targets, 0 × 503 |
| Lighthouse mobile ×6 | 0 | perf 0.96–0.99, a11y 1.00, LCP 909–945 ms |

Expected console noise in the sweep: one `401` (deliberate invalid login) and three
aborted requests in the deliberate backend-failure journey.

## 7. Files changed

Frontend
- `app/components/auth/signin-view.tsx` — SSR-safe `next` handling, skip link, `aria-describedby`/`aria-invalid`.
- `app/signin/page.tsx` — removed the Suspense fallback that hid the form.
- `app/components/ui/skip-link.tsx` (new), `app/(app)/layout.tsx`, `app/lib/locale.tsx`, `app/globals.css` — skip link + focus target + CSS.
- `app/components/conversation/conversation-app.tsx` — account menu keyboard pattern.
- `app/components/conversation/conversation.css` — 12px metadata, menu item focus style.
- `app/lib/tools.ts` — capability probe with unchanged fallback.
- `app/layout.tsx` — dropped unused Rubik 500.

Backend (configuration/observability only; no auth, policy or business rules touched)
- `backend/app/api/deps.py`, `backend/app/api/routes/assistant.py`, `backend/app/main.py` — `/assistant/capabilities`.

Tests/tooling
- `playwright.config.ts`, `tests/e2e/*` (new), `package.json` (`test:e2e` + two devDependencies), `package-lock.json`, `.gitignore`.

Evidence
- `docs/audit/lh-before-*.json`, `lh-after-*.json`, `lh-final-*.json`, regenerated `report.json`,
  preserved `report-round1.json`, regenerated screenshots.

## 8. Remaining blockers / limitations

- **Assistant tool surface is still test-gated by design.** `SOFRA_ENVIRONMENT != test` in this
  deployment, so generative/assistant-tool replies stay off; the UI detects this once and uses
  the published catalog. Enabling it requires changing backend environment configuration, which
  is outside this round's safe scope.
- **No backend test suite run** (it writes to a test database, prohibited here). The backend
  change was validated through hot reload, the unauthenticated 401, the preserved 503, and the
  browser suites.
- **The single 4.0 s LCP observation was not reproduced**; the reported numbers are honest
  medians, and the JS-dependent paint that would produce such a tail is now gone.
- The 12px metadata bump and skip-link styling were verified by automated layout/axe/keyboard
  checks, not by a visual design review.

## 9. Readiness

The UI is ready for real internal integration testing. Sign-in is now server-rendered, the
conversation probe no longer produces a phantom 503, dialogs and menus behave for keyboard
users, and the core journeys are covered by a committed regression suite that runs in ~20 s
against a production build.
