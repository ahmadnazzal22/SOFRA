# SOFRA — Conversation-first customer experience

Status: **implemented and verified against a real backend**, with the palette, logo and
assistant name explicitly **proposed** (not approved). This document records the research,
the three colour directions, the chosen system, the new information architecture, and what was
actually verified in a browser.

---

## 1. What changed

| Before | After |
| --- | --- |
| Public pages: home, `/restaurants`, `/restaurants/[branchId]`, `/assistant`, `/cart`, `/orders` | One protected conversation at `/`, plus a dedicated `/signin` screen. Retired paths redirect to `/`. |
| Primary navigation for Restaurants / Chatbot / My Orders | No marketing or catalog navigation. Discovery, menus, cart, checkout and order status all live inside the thread. |
| Assistant page with a chat box next to a catalog | Conversation as the product: intent → real tool call → in-thread cards → cart → server quote → confirm → track. |
| Green/white identity | “الطين والحبر” (Clay & Ink): ivory paper, ink type, terracotta primary, aubergine support, amber accent. |
| Arabic-only copy hard-coded in pages | Arabic (RTL) + English (LTR) with a live language switch and semantic tokens. |

---

## 2. Research before design

Reviewed during this work (patterns and public source code, not copy-pasted — no new
dependency was added and the Next.js architecture was kept):

- **Conversational commerce patterns** — chat-first ordering experiments in delivery apps and
  concierge-style storefronts: product/dish cards rendered *inside* the thread, an always-open
  composer, adaptive card density (compact summary vs. detailed menu), and 3–8 item carousels
  instead of long result pages.
- **AI product surfaces** — restrained motion, one clearly-marked assistant identity, visible
  “working” state, and results as first-class objects rather than plain paragraphs.
- **Premium food brands** — warm neutrals and spice-derived accent colours instead of the
  category default green; generous type scale and food-first imagery.
- **RTL design references** — mirrored layouts that flip reading order, icon direction and
  numeric/currency bidi handling (prices wrapped in `<bdi>`), rather than “translate and flip”.

Evaluation criteria used to accept a pattern: relevance to SOFRA's branch-specific catalog,
responsiveness, keyboard/ARIA viability, RTL adaptability, technical fit with Next 16 App
Router + the existing FastAPI contracts, and licence cleanliness (ideas only).

---

## 3. Three complete colour directions (all built as real UI explorations)

### A. Clay & Ink — **selected**

| Role | Value | Measured contrast |
| --- | --- | --- |
| Paper background | `#FBF5EC` | — |
| Ink text | `#1A1512` | 16.7:1 on paper |
| Muted text | `#6B6157` | 5.73:1 on paper |
| Primary (terracotta) | `#A8431F` | 5.56:1 on paper; ivory on clay 5.71:1 |
| Support (aubergine) | `#3F2230` | 10.2:1 with ivory |
| Accent (amber) | `#C98A2B` | 2.71:1 → **fills only, never text** |

Feel: warm paper and fired clay — a table, not a dashboard. Food photography and dish names
stay the loudest thing on screen; the assistant recedes to ink and a thin clay rule.

### B. Night Kitchen — dark saffron/copper

`#12100E` ground, `#F4EBDC` text, saffron `#E0A33A`, copper `#B4532A`. Dramatic and very
“late-night kitchen”, but long Arabic paragraphs on dark ground fatigue faster, and test-data
badges plus error states lose hierarchy. Kept as an alternate for a future dark theme.

### C. Linen & Olive — olive/cocoa

`#F4F1E8` linen, `#2E2A24` cocoa text, olive `#4A5A3A`, clay `#A8552F`. Calm and editorial, but
olive is the closest to the rejected green-and-white direction and reads “organic grocery”
rather than “hot food, now”. Rejected for category collision.

**Why Clay & Ink wins:** it is unmistakably not the green delivery default, it keeps a
16.7:1 text ratio for long conversations, terracotta reads as heat/appetite, and aubergine gives
one confident secondary without introducing a second competing accent. Amber is restricted to
non-text fills because it fails as text at 2.71:1 — a measured decision, not a taste one.

### Semantic tokens (`app/globals.css`)

`--paper`, `--surface`, `--surface-sunk`, `--ink`, `--ink-soft`, `--ink-muted`, `--ink-inverse`,
`--primary`, `--primary-deep`, `--primary-soft`, `--support`, `--support-soft`, `--accent`,
`--accent-deep`, `--accent-soft`, `--line`, `--line-strong`, `--danger`, `--danger-soft`,
`--positive`, radii (`--r-sm…--r-xl`, `--r-pill`), shadows (`--shadow-sm/md/lg`), motion
(`--fast`, `--ease`). Components never hard-code a hex value.

### Typography

Rubik (display, Arabic + Latin) and IBM Plex Sans Arabic (body) via `next/font`, so Arabic
letterforms are designed rather than synthesised. Conversation copy is 15–16px with 1.75 line
height; prices use tabular figures and `<bdi>` isolation.

---

## 4. Information architecture

```
/                → proxy gate → /signin when no session cookie
/signin          → login · register · OTP verify · resend · MFA challenge
/                → the conversation (customer shell, no catalog nav)
/manage          → untouched restaurant/admin console
/restaurants*, /assistant, /cart, /orders → 307 to /
```

- `proxy.ts` is an **optimistic** cookie gate only. Real authorization is unchanged: every
  `/api/console/*` call forwards the access token and the backend authorizes; refresh-token
  rotation still happens in the BFF relay.
- Sign-in uses the existing endpoints (`/auth/register`, `/auth/verify-phone`, `/auth/resend-otp`,
  `/auth/login`, MFA challenge). No front-end-only session, no mock user, no weakened cookie
  flags (`HttpOnly`, `SameSite=Strict`, `Secure` in production).
- After authentication the customer lands directly on `/`.

---

## 5. The conversation engine

The backend's `/assistant/chat` answers `503 {"detail":"No approved assistant model provider is
configured."}` in this environment. Rather than fake an AI reply, the client orchestrates the
**real** tool surface (`POST /assistant/tools/execute` → `search_catalog`,
`search_restaurants`, `check_delivery`, `track_order`) plus the real order endpoints, and writes
its own Arabic/English copy from those results. That limitation is stated in the interface
(“الردود التوليدية غير مفعّلة… كل نتيجة من بيانات حقيقية”).

Intents (`app/lib/conversation-intent.ts`) are deterministic: greeting, help, search, browse
restaurants, open a branch menu, cart, checkout, track, cancel, unknown — with party size, price
ceiling, nearby and city extracted by the existing Arabic normaliser (which also strips
diacritics, so `قائمة` is matched as `قايم`).

Cards (`app/lib/conversation.ts` → `app/components/conversation/cards.tsx`):

| Card | Data source |
| --- | --- |
| Dish results | `search_catalog` (branch-specific price, availability, distance) |
| Branch results | `search_restaurants` |
| Branch menu | `GET /api/catalog/branches/{id}/menu` + `/hours` |
| Cart | local cart store, single-branch guard |
| Quote | `POST /orders/quote` (server-calculated subtotal, delivery, total) |
| Order | `POST /orders` with `Idempotency-Key` + `X-Expected-Order-Total`, then `GET /orders`, `POST /orders/{id}/cancel` |

No price, fee or status is ever computed in the browser. There is no item-modifier UI because
the catalog contract exposes none — promising customization would be a lie.

---

## 6. Arabic first, English fully supported

- Arabic is the default (`<html lang="ar" dir="rtl">`), written as Jordanian conversational
  Arabic (“بدي شي دافي”, “وين طلبي؟”, “سلتك”, “ما لقيت…”), not literal translation.
- English is a real second locale: `app/lib/locale.tsx` holds both dictionaries, switches
  `documentElement.lang/dir`, and every surface (gate screen, header, rail, composer, cards,
  order states, sheet) reads from it. English copy is written, not machine-mirrored.
- Bidi: prices, phone numbers and codes are isolated (`<bdi>`, `dir="ltr"`), so
  “3.56 د.أ” never re-orders inside an English or Arabic sentence.
- Icons that imply direction (the register/sign-in arrows) flip with the locale.

Known content limit: catalog data (dish and branch names/descriptions) is Arabic test data, so
an English session still shows Arabic dish names — that is data, not UI language.

---

## 7. Responsive & accessibility

- Shell is `100dvh`: sticky top bar, one scrollable body, composer docked and always visible
  (verified: composer stays at the bottom of the viewport while the thread scrolls).
- ≥1180px: two columns (thread + sticky cart/“how it works” rail). Below that: single column,
  rail hidden, no horizontal overflow at 390px (measured `scrollWidth === clientWidth`).
- Touch targets: measured no interactive element below 32×32 at 390px.
- Keyboard: composer submits with Enter, Shift+Enter for a newline, visible focus rings from
  the shared `ui-` primitives, `aria-live="polite"` thread, `aria-label`s on icon buttons,
  labelled form fields, `role="dialog"` location sheet.
- Motion: card entry, typing dots and the spinner all respect `prefers-reduced-motion`.
- Empty/loading/error states exist for search, cart, menu, orders and each network call.

---

## 8. Implementation map

```
proxy.ts                                  session gate
app/(app)/layout.tsx, page.tsx            protected conversation shell
app/signin/page.tsx                       public gate screen
app/components/auth/signin-view.tsx|css   login/register/OTP/MFA
app/components/conversation/*             thread, cards, composer, location sheet
app/components/brand/wordmark.tsx|css     temporary typographic wordmark (no logo)
app/lib/conversation-intent.ts            deterministic intent reading
app/lib/conversation.ts                   replies + card payloads (ar/en)
app/lib/locale.tsx                        dictionaries, dir switching
app/lib/format-locale.ts                  price/distance/clock/weekday per locale
app/lib/origin.ts                         same-origin guard for BFF writes
app/api/auth/{register,verify,resend}     BFF proxies (origin-checked)
app/api/console/[...path]                 authenticated relay (+ Idempotency-Key forwarding)
```

Old customer UI (`app/(site)`, `app/components/site|home|orders`) was removed; its entry points
now redirect. `app/manage` was not touched.

---

## 9. What was actually verified

Environment: backend in test mode on `127.0.0.1:8001` (`SOFRA_ENVIRONMENT=test`,
`SOFRA_TESTING=1`, database `sofra_test`, fake OTP writer), Next production build on
`127.0.0.1:3100` with `SOFRA_BACKEND_URL=http://127.0.0.1:8001`.

Commands: `npm run build` → success (14 routes, Proxy present); `npx tsc --noEmit` via the
build's type check → clean; `npx eslint app proxy.ts` → 0 errors, 0 warnings.

Browser journey (Chromium, real cookie session):

1. Signed-out `/` → `307 → /signin`; direct deep links also gated.
2. Register `+962790000004` → 202; OTP read from the fake provider file → `/auth/verify-phone`
   200 → automatic login → landed on `/` conversation.
3. “بدي برجر لشخصين” → 12 real dishes from 2 branches, cheapest 2.84 JOD (tool call 200).
4. “أضف” → cart badge 1; “سلتي” → cart card with estimated subtotal.
5. “احسب الإجمالي وأكمل الطلب” → server quote 3.56 + 0.75 = **4.31 د.أ**.
6. “أكّد الطلب” → order created, status “بانتظار قبول المطعم”, cart cleared.
7. “وين طلبي؟” → order card with live status.
8. “أطلب إلغاء” + reason → cancellation accepted, status “أُلغي الطلب”.
9. “قائمة برجر ميكرز” → branch menu (120 items) with per-item add.
10. Language switch → `dir=ltr`, English greeting, English results (“12 dishes from 2
    branches; the cheapest is 1.25 JOD”), English card labels; switch back → `dir=rtl`.
11. 390×844: no horizontal overflow, rail hidden, composer docked, no sub-32px buttons.
12. `/signin` in both languages: mirrored layout, LTR English, no overflow.
13. Route checks: `/restaurants`, `/restaurants/:id`, `/assistant`, `/cart`, `/orders` → `307` to
    `/`; `/manage` still returns `200` (admin console keeps its own access rules and is excluded
    from the customer gate); `/` → `307 /signin` when signed out.

Screenshots: `docs/redesign/signin-ar.png`, `signin-en.png`, `conversation-ar.png`,
`conversation-en.png`, `conversation-results.png`, `conversation-quote.png`,
`conversation-order.png`, `conversation-menu.png`, `conversation-mobile-en.png`.

Test account on `sofra_test` only: `+962790000004` / `Sofra-test-2026!` (test data, test
database). Only `sofra_test` was used; no production data, schema, migration, Docker or volume
was modified.

---

## 10. Proposed vs. approved, limits, and next steps

**Proposed, awaiting owner approval**

- Colour direction “Clay & Ink” and its tokens.
- The temporary wordmark (typography only). **No logo has been designed** — that is deliberately
  the last branding step.
- No assistant product name is introduced anywhere; the UI says “سُفرة” / neutral phrasing.

**Known limitations (honest list)**

- No generative assistant: `/assistant/chat` has no configured provider, so replies are
  deterministic and built from real data. Wiring a model later should keep the same tool calls
  and cards.
- English UI over Arabic test-data content (dish/branch names).
- Backend error details are partly English; the gate screen translates the auth ones it knows.
- Delivery location is “use my current location” + a stored label. There is no map/pin
  adjustment UI, because the backend exposes no geocoding or pin-dragging contract; delivery is
  calculated server-side from coordinates. The permission-denied message is implemented but was
  not exercised here: the test browser never resolved the geolocation permission prompt.
- The conversation lives in memory for the session (reload starts a new thread); the cart and
  delivery location persist in `localStorage`.
- No automated front-end test suite exists in the repo; verification was manual browser +
  build/lint/type checks.
- The admin console (`/manage`) was intentionally left untouched.
