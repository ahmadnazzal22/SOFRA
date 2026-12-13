# SOFRA Design System v2 — «المطبخ الليلي» (Midnight Kitchen)

The customer interface was redesigned from zero around a new visual identity.
This document is the contract for the v2 system in `C:\dev\SOFRA`.
Implementation: `app/globals.css`, `app/components/ui/ui.css`,
`app/components/auth/signin.css`, `app/components/conversation/*.css`.

## 1. Identity

- **Concept:** a late-night kitchen counter. Dark, warm, confident, a little
  electric. Hospitality without the beige.
- **Voice:** short Arabic sentences, ember-coral calls to action, mint for
  freshness, live status and success.
- **Shape:** generous 20–34px radii, hairline borders, soft coloured glows
  instead of hard drop shadows.
- **Signature:** the SOFRA wordmark with a coral diamond, a mint asterisk
  ornament in the hero, and the chef mascot lit like a stage performer.

## 2. Colour tokens

| Token | Value | Role |
|---|---|---|
| `--paper` | `#0a0e11` | canvas |
| `--surface` | `#11171c` | cards, sheets, host bar |
| `--surface-tint` | `#162028` | quiet fills, chips |
| `--surface-sunk` | `#0d1317` | inputs, wells |
| `--ink` | `#f3efe6` | primary text |
| `--ink-soft` | `#cdd6db` | secondary text |
| `--ink-muted` | `#93a1aa` | metadata |
| `--primary` | `#ff5c39` | ember coral: primary action, price total |
| `--accent` | `#35d6a0` | electric mint: focus, links, live/success |
| `--signal` | `#f5b841` | waiting / attention |
| `--danger` | `#ff6b6b` | errors |
| `--line` | `rgba(243,239,230,.09)` | hairlines |

Text is warm cream on charcoal; coral and mint are used for emphasis, never
for long prose. Coral buttons carry near-black text for AA contrast.

## 3. Typography

- Display: **Alexandria** (`--font-display`) — geometric Arabic display face.
- Body: **IBM Plex Sans Arabic** (`--font-body`) — UI legibility at 14–16px.
- Arabic line-height 1.75 body, 1.3 headings; no letter-spacing in Arabic.
  Latin text opts into tracking through `:lang(en)`.
- Prices and counts use tabular numerals.

## 4. Space, radius, elevation

- Space scale 4 → 96px (`--s-1…--s-9`).
- Radii: 10 / 14 / 20 / 26 / 34 / pill.
- Shadows: `--shadow-sm|md|lg` (deep black) and `--glow` / `--glow-ember`
  (mint/coral halos).
- Layout: container 1240px, header 70px.

## 5. Motion

- **Motion** (formerly Framer Motion), the project's existing dependency:
  short entrances (≤ 500 ms), layout transitions for sheets and menus.
- CSS tokens `--fast` 150 ms, `--base` 240 ms, `--slow` 420 ms.
- Everything respects `prefers-reduced-motion`.

## 6. Primitives (`ui.css`)

Button (primary/secondary/ghost/quiet/danger · sm/md/lg · block/loading),
Chip, Badge (open/closed/neutral/accent/ink), Field, Price, DishTile
(`data-tone` buckets), Sheet, EmptyState, Skeleton, SkipLink.

Rules: pill actions, 20px fields, mint focus ring, ≥ 24×24 targets,
44px primary actions.

## 7. Customer surfaces

### Sign-in (`/signin`, `/signin/complete`)
Full-screen dark lobby: an ink brand room (giant outlined «سُفرة», statement,
capability pills, chef mascot) beside a glass form card. Same modes as before:
phone+password, register, OTP verify, MFA, Google. On phones the brand room
collapses into a compact header strip.

### Conversation (`/`, `/chat`)
- **Command bar:** wordmark, location, cart, language, account.
- **Host bar (not a side rail):** wide strip with the mascot, mood pill, latest
  answer, quick chips and the cart button.
- **Thread:** editorial assistant blocks (no bubble) with a mint sparkle mark;
  coral user bubbles; dish/branch/menu/cart/quote/order cards; horizontal order
  stepper on desktop, vertical on phones.
- **Composer:** floating dock with mint focus glow and a coral send button.
- **Hero:** oversized «ماذا تشتهي؟» with a mint/coral asterisk ornament,
  replacing the old 3D orbs.

### Voice policy
Voice controls are not part of the customer UI. `app/lib/voice-output.ts`,
`app/lib/voice-input.ts` and backend voice routes are preserved untouched.

## 8. Responsive

- ≥ 1080px: host bar and thread in one centered column (max 1020px).
- 601–900px: tighter gutters, smaller hero ornament.
- ≤ 600px: 12px gutters, full-width bubbles, compact chips, host bar 64px
  mascot, vertical order stepper.
- ≤ 420px: secondary chips collapse.

## 9. Accessibility

- WCAG 2.2 AA: contrast, target size, focus not obscured
  (`scroll-padding-top/bottom`), no drag-only interactions.
- Landmarks `header`/`main`/`role="log"` with `aria-live="polite"`.
- Location sheet: labelled modal, focus moves in, Escape closes, focus returns.
- Account menu follows the menu-button keyboard pattern.
- Skip link first on every page.
- axe-core passes on sign-in and conversation in Arabic and English.
