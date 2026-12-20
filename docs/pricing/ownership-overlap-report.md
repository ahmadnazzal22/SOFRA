# Freebuff ↔ OpenCode ownership and overlap report

Status: **quarantine record, not an integration plan.**
Date: 2026-11-20
Workspace: `C:\dev\SOFRA` (canonical, branch `master`, HEAD `2c893c0`)
Compiler of record: Freebuff

This document exists because the pricing/promotions/loyalty work landed in the wrong
owner's tree. Promotions, discounts, loyalty, delivery pricing, customer Flutter and
admin dashboards belong to **OpenCode**. Payments, financial infrastructure, accounting,
ledgers, settlements, refunds, commissions and KORSERA belong to **Freebuff**.

Nothing described here has been merged, cherry-picked, reverted or applied to a database.

---

## 0. Preservation record

| Fact | Evidence |
| --- | --- |
| Branch preserved | `git branch --show-current` → `master` |
| Baseline preserved | `git log -1` → `2c893c0 chore: establish backend phase B and C baseline` |
| Working tree preserved | `git status --porcelain \| wc -l` → **215** entries at report time; **218** after the later ledger stage (+2 new ledger packages, +1 ruff cache artifact) |
| No commits made | `git log -1` unchanged; nothing staged |
| No resets/cleans | Not run. Untracked `.pyc`, `.pgtest/`, `scratch_canary/`, `DATA/` all left in place |
| Migration unapplied | `ScriptDirectory.get_heads()` → `['d20261120pyld']`; no `alembic_version` row exists because no database accepted a connection |
| No database reachable | `backend/.pgtest.log` ends with `startup process (PID 19412) was terminated by exception 0xC0000142` … `database system is shut down` |
| Credentials untouched | `backend/.env` mtime `2026-11-15 06:18`, `.env.local` mtime `2026-11-15 00:40` — neither edited by this work |
| OpenCode worktree untouched | `C:/dev/SOFRA-opencode` on `opencode/customer-app-admin` is at the same `2c893c0` baseline; `git log 2c893c0..opencode/customer-app-admin` is **empty**, i.e. their work is uncommitted. That directory was not read, written or listed by this report |
| External edit detected (later) | During the ledger-kernel stage the pricing migration changed outside this work: 1176 → 1240 lines, hash `b3b8fca9…` → `a3e9d29c…`, mtime `2026-11-20 04:49:10`. Its `revision` (`d20261120pyld`) and `down_revision` pair are unchanged. The edit was **not** made by this session and the file was not written by it; the downgrade guard was refactored into `_assert_downgrade_safe()`, and `backend/tests/test_pricing_migration.py` was retargeted at that function |

### File hashes (SHA-256, first 16 hex chars)

Recorded so the exact bytes can be proven later after any hand-off.

| Path | Lines | SHA-256 prefix |
| --- | --- | --- |
| `backend/app/services/money.py` | 125 | `2658395286894f31` |
| `backend/app/services/promotions/__init__.py` | 23 | `52d8e2a202ab0d45` |
| `backend/app/services/promotions/engine.py` | 537 | `cbb2c8fdb13b9781` |
| `backend/app/services/promotions/service.py` | 855 | `e714df57a251bc7a` |
| `backend/app/services/delivery_pricing.py` | 324 | `d7a073083fe85202` |
| `backend/app/services/delivery_pricing_service.py` | 870 | `b405ddfb9a82a467` |
| `backend/app/services/loyalty/__init__.py` | 35 | `c742eb080a193c98` |
| `backend/app/services/loyalty/service.py` | 1084 | `8874434a1884f9ef` |
| `backend/app/models/promotions.py` | 297 | `ce630d9313acb158` |
| `backend/app/models/loyalty.py` | 385 | `f64774368dec0937` |
| `backend/app/models/delivery_pricing.py` | 321 | `6549ed2a067eb698` |
| `backend/app/schemas/promotions.py` | 218 | `c0890ffb346e0c52` |
| `backend/app/schemas/loyalty.py` | 161 | `78ae89b3f9b7d432` |
| `backend/app/schemas/delivery_pricing.py` | 191 | `5ea2eea3e9f5aa13` |
| `backend/app/api/routes/promotions.py` | 112 | `c011d20bf7c8fb1a` |
| `backend/app/api/routes/loyalty.py` | 190 | `0609b28c7160f2a3` |
| `backend/app/api/routes/delivery_pricing.py` | 170 | `69d3fa556d21949f` |
| `backend/migrations/versions/d20261120_promotions_loyalty_delivery.py` | 1240 | `a3e9d29cca5e91c8` |
| `backend/tests/test_money.py` | 55 | `ba4e3104bbe6347b` |
| `backend/tests/test_promotions_engine.py` | 402 | `4e1972d048264f1f` |
| `backend/tests/test_delivery_pricing_engine.py` | 207 | `3b196ba7974b9f9e` |
| `backend/tests/test_pricing_migration.py` | 72 | `022960cfc694a583` |
| `app/manage/pricing/page.tsx` | 11 | `2f5a2b7de24a8e9e` |
| `app/manage/pricing/pricing-console.tsx` | 540 | `ab1f51c7f1272b06` |
| `app/manage/pricing/pricing-console.module.css` | 289 | `93f2a15460ff48e3` |
| `mobile/lib/features/checkout/models/order_quote.dart` | 207 | `5956a076482ac3fa` |
| `mobile/lib/features/checkout/data/checkout_repository.dart` | 126 | `417e70a3b85dc681` |
| `mobile/lib/features/checkout/presentation/checkout_summary_card.dart` | 246 | `f1cb9e105c6904ed` |
| `mobile/test/order_quote_test.dart` | 125 | `28d9cadc41f92111` |
| `docs/pricing/README.md` | 298 | `1cb3f8c0a4eecb0c` |
| `docs/pricing/completion-register.md` | 100 | `42c2ac9c1f1ca41e` |

---

## 1. Ownership boundary applied in this report

| Domain | Owner | Freebuff's position |
| --- | --- | --- |
| Promotions, discount stacking, coupon redemption | OpenCode | Do not extend. Hold as inert evidence |
| Loyalty programme, points ledger, tiers, rewards, referrals | OpenCode | Do not extend. Hold as inert evidence |
| Delivery pricing policies, zones, fuel, fee calculation | OpenCode | Do not extend. Hold as inert evidence |
| Customer Flutter integration (checkout, quote UI) | OpenCode | Do not extend. Module is unmounted anyway |
| Admin dashboards (`/manage/*`) | OpenCode | Only the payment/settlement console is Freebuff's, and it is deferred |
| Payments, providers, intents, capture | **Freebuff** | Own. Currently a fail-closed stub only |
| Financial ledgers, double-entry, accounting | **Freebuff** | Own. Does not exist yet |
| Settlements, commissions, payouts | **Freebuff** | Own. Does not exist yet |
| Refunds, cancellations reversal, reconciliation | **Freebuff** | Own. Does not exist yet |
| KORSERA | **Freebuff** | Own. No competing ledger may be created |
| Exact money arithmetic (`money.py`) | **Freebuff** (shared kernel) | Own. Pure, no business rules |
| Store permission *catalogue* architecture | Shared platform | Only the four pricing keys added here are contested |

---

## 2. Files that must be handed to OpenCode (or discarded by them)

None of these are Freebuff's to keep. They are listed so OpenCode can decide
accept / rewrite / reject. All are untracked additions except the hunks in §3.

### 2.1 Backend — promotions (6 files, 1,723 lines)

| Path | Lines | Overlap with OpenCode |
| --- | --- | --- |
| `backend/app/services/promotions/engine.py` | 537 | Discount stacking, exclusion groups, priority ordering |
| `backend/app/services/promotions/service.py` | 855 | Campaign CRUD, redemption, audit events |
| `backend/app/services/promotions/__init__.py` | 23 | Package exports |
| `backend/app/models/promotions.py` | 297 | `promotions`, `promotion_redemptions`, targeting tables |
| `backend/app/schemas/promotions.py` | 218 | Campaign/redemption request+response models |
| `backend/app/api/routes/promotions.py` | 112 | `promotions.read/manage` endpoints |

### 2.2 Backend — loyalty (3 files, 1,504 lines)

| Path | Lines | Overlap with OpenCode |
| --- | --- | --- |
| `backend/app/services/loyalty/service.py` | 1084 | Ledger, tiers, rewards, referrals, settings |
| `backend/app/services/loyalty/__init__.py` | 35 | Package exports |
| `backend/app/models/loyalty.py` | 385 | Tiers, accounts, ledger, rewards, referrals |
| `backend/app/schemas/loyalty.py` | 161 | Account/reward/referral schemas |
| `backend/app/api/routes/loyalty.py` | 190 | Customer + admin loyalty endpoints |

### 2.3 Backend — delivery pricing (5 files, 1,706 lines)

| Path | Lines | Overlap with OpenCode |
| --- | --- | --- |
| `backend/app/services/delivery_pricing.py` | 324 | Pure fee engine (distance, min fee, fuel, free delivery) |
| `backend/app/services/delivery_pricing_service.py` | 870 | Policy/zone/fuel CRUD, quote persistence |
| `backend/app/models/delivery_pricing.py` | 321 | `delivery_pricing_policies`, `_zones`, `_fuel_prices`, `delivery_fee_quotes` |
| `backend/app/schemas/delivery_pricing.py` | 191 | Policy/zone/fuel/quote schemas |
| `backend/app/api/routes/delivery_pricing.py` | 170 | `delivery.pricing.read/manage` endpoints |

### 2.4 Web — pricing surfaces (3 files + 1 nav link)

| Path | Lines | Overlap with OpenCode |
| --- | --- | --- |
| `app/manage/pricing/pricing-console.tsx` | 540 | Promotions/delivery/loyalty admin console |
| `app/manage/pricing/pricing-console.module.css` | 289 | Console styling |
| `app/manage/pricing/page.tsx` | 11 | Route shell at `/manage/pricing` |
| `app/manage/admin-console.tsx` | hunk | Nav entry added (see §3.4) |

### 2.5 Flutter — checkout (4 files)

| Path | Lines | Overlap with OpenCode |
| --- | --- | --- |
| `mobile/lib/features/checkout/models/order_quote.dart` | 207 | Quote model with discounts/points |
| `mobile/lib/features/checkout/data/checkout_repository.dart` | 126 | `/orders/quote` client |
| `mobile/lib/features/checkout/presentation/checkout_summary_card.dart` | 246 | Summary widget |
| `mobile/test/order_quote_test.dart` | 125 | Model parsing tests |

The module is **not wired into the app** (no cart/auth in OpenCode's current shell), so it
has no runtime effect. It is dead code until someone mounts it.

### 2.6 Docs describing OpenCode's feature set

| Path | Lines | Note |
| --- | --- | --- |
| `docs/pricing/README.md` | 298 | Business rules, API, permissions, schema — reads as the owner's spec |
| `docs/pricing/completion-register.md` | 100 | Requirement-by-requirement completion claims for OpenCode's domain |

These stay as evidence. They must not be treated as Freebuff's product documentation,
and §1/§4 of `README.md` (money model) is the only part Freebuff should re-home.

---

## 3. Canonical files where Freebuff edits are interleaved with other owners' work

These are the dangerous files: neither purely mine nor purely someone else's. Each entry
gives the exact hunk so it can be lifted out surgically later, without a merge.

### 3.1 `backend/app/main.py` — router wiring only

```text
14: from app.api.routes.delivery_pricing import admin_router as delivery_admin_router
15: from app.api.routes.delivery_pricing import router as delivery_pricing_router
16: from app.api.routes.loyalty import admin_router as loyalty_admin_router
17: from app.api.routes.loyalty import router as loyalty_router
19: from app.api.routes.promotions import admin_router as promotions_admin_router
20: from app.api.routes.promotions import router as promotions_router
29: app.include_router(promotions_router)
30: app.include_router(promotions_admin_router)
31: app.include_router(delivery_pricing_router)
33: app.include_router(loyalty_router)
34: app.include_router(loyalty_admin_router)
```

Self-contained. If OpenCode's tree lacks these three route modules, these lines break
`import app.main`. Removal is a clean six-line delete plus five `include_router` lines.

### 3.2 `backend/app/models/__init__.py` — model registration

```text
27: from app.models.delivery_pricing import (...)
34: from app.models.loyalty import (...)
44: from app.models.promotions import (...)
```

Same shape: removing the packages requires removing these imports.

### 3.3 `backend/app/services/orders.py` — checkout integration (the real coupling)

| Lines | What Freebuff added | Who is affected |
| --- | --- | --- |
| 31–36 | Imports: `delivery_pricing_service`, `loyalty_service`, `money`, `promotions_service`, `CartLine`/`PromotionEvaluation` | Checkout |
| ~206–260 | `_quote_fingerprint` extended with loyalty points/reward and full quote contents | Checkout confirm |
| ~304–310 | `OrderCalculation` fields: `delivery_fee`, `promotion_discount`, `delivery_discount`, `loyalty_discount` | Checkout |
| 923, 1037, 1160 | `with_for_update()` on `Order` for redemption/reversal | Cancellation |
| 1051 | `cancel_or_request_cancellation` now reverses loyalty earn | Refunds/cancellation |

`orders.py` is shared with the order-lifecycle owner. This is the file most likely to
conflict, and the one that must not be merged blindly.

### 3.4 `app/manage/admin-console.tsx` — one nav entry

```text
  6:   BadgePercent,
646:   <a className={styles.navItem} href="/manage/pricing">
647:     <BadgePercent size={18} /> العروض والتوصيل والولاء
```

Two-line revert if OpenCode supplies their own navigation.

### 3.5 `backend/app/services/store_permissions.py` — four catalogue keys

```text
48: "promotions.read": "View promotions and campaign performance",
49: "promotions.manage": "Create, edit, schedule and pause promotions",
50: "delivery.pricing.read": "View delivery pricing policies and zones",
51: "delivery.pricing.manage": "Configure delivery pricing policies and zones",
70-72: owner gets all four (68-72)
85-87: manager gets read+manage promotions, read pricing (no pricing manage)
```

Consequence worth flagging: manager can create promotions but not change delivery
prices. That asymmetry was a deliberate proposal, **not an approved policy**.

### 3.6 Permission seed snapshots (historical migrations)

| Path | Edit |
| --- | --- |
| `backend/migrations/versions/d20261111_catalog.py` | Added the 4 keys to the historical snapshot |
| `backend/migrations/versions/c20261112_permission_seed.py` | Same, so replayed seeds match |

Reason: `test_catalogue_is_seeded_exactly_as_approved` asserts DB permissions equal the
catalogue. Without the sync, every replayed database fails. This edit is defensible for
any tree that keeps the four keys, but it does mutate historical revisions — OpenCode
may prefer to revert both and seed only forward.

### 3.7 `backend/app/schemas/orders.py` — request/response contract

```text
38-39: loyalty_points, loyalty_reward_id (mutually exclusive validator at 59-61)
120-124: AppliedPromotionResponse
145: free_delivery_applied
154-168: OrderQuoteResponse money/discount/points fields
197-199: OrderResponse discount snapshot fields
```

This is the API contract the web chat and Flutter consume. Any divergence from
OpenCode's schema breaks `cards.tsx` and the checkout module together.

### 3.8 `app/components/conversation/conversation.css` — quote block styles

Appended `.cnv-quoteCard`, `.cnv-quoteLines`, `.cnv-quoteLines li`, `.cnv-quoteLines s`
(lines 283, 614, 749, 755, 1220) plus the related rows. The file is **untracked**, so
there is no committed baseline to diff against — attribution is by content, not by git.

### 3.9 `app/lib/types.ts` and `app/lib/locale.tsx`

- `types.ts` 109–166: `AppliedPromotion`, `DeliveryBreakdown`, extended `OrderQuote`.
- `locale.tsx` 113–126 (ar) and 249–262 (en): `quote.*` strings, 11 keys per locale.

Both files are shared with the whole web app; removals must be paired with `cards.tsx`.

### 3.10 `backend/app/schemas/admin_dashboard.py` — incidental restore, not feature work

The file was absent from disk (only a `.pyc` survived) while `app/api/routes/admin.py`
imported it, so `import app.main` failed. It was reconstructed from the compiled module
and the importer. `git ls-files` confirms it was never committed. It belongs to whoever
owns the admin dashboard; the two unused imports (`AdminAccountItem`, `AdminAccountPage`)
that make `ruff` report F401 in `admin.py` are a pre-existing defect, not introduced here.

### 3.11 Files confirmed **not** touched by Freebuff

- `app/globals.css` — the 335-line diff is the "Clay & Ink" design-token system, another
  agent's work. No quote styles were added there.
- `backend/app/services/payments.py` — pre-existing fail-closed provider stub.
- `backend/tests/conftest.py` — no pricing fixtures added.
- `mobile/test/widget_test.dart` — untouched, still failing as before.
- Any OpenCode worktree, branch or file.

---

## 4. Genuinely reusable financial-core components

These are the pieces Freebuff should keep, because they are financial engineering and
carry no business feature:

1. **`backend/app/services/money.py` (125 lines, `2658395286894f31`)** — the clean win.
   `Decimal`-only, rejects `float` and `bool`, ISO 4217 exponent table (JOD = 3),
   `ROUND_HALF_UP` quantisation, exact minor-unit conversion, no config, no DB, no
   imports from the pricing packages. Directly usable by payments, settlements,
   commissions and accounting. Promotions/loyalty import it, so it should live as a
   shared kernel and **not** be moved into OpenCode's namespace.

2. **Order money invariants in `backend/app/models/orders.py`** — database `CHECK`
   constraints, not Python hopes:
   `total = subtotal - discount_total + delivery_fee`,
   `discount_total = promotion_discount + loyalty_discount`,
   `discount_total <= subtotal`, all components `>= 0`. The *constraint pattern* is
   reusable by any ledger-bearing table. The promotion/loyalty columns themselves are
   OpenCode's.

3. **Server-authoritative quote fingerprint** (`orders.py` ~206–260) — hashes the exact
   server-computed fee, discounts, points, address and cart so a stale or edited client
   quote cannot be confirmed as the same quote. This is price-tampering defence, which is
   financial integrity, not promotions UI.

4. **Idempotency + append-only + cached balance pattern** (`loyalty/service.py`) — unique
   idempotency key per operation, DB trigger rejecting `UPDATE`/`DELETE` on the ledger,
   balance derived from entries and cached for reads. That is precisely the shape a
   payments ledger needs. Reusable as a **pattern**, not as a table, and KORSERA stays
   Freebuff-only.

5. **Audit integration via `record_event`** — every financial mutation emits an immutable
   event with actor and correlation data. Shared convention, keep it.

6. **Concurrency discipline** — `SELECT ... FOR UPDATE` around redemption and reversal,
   plus unique `(promotion_id, order_id)` to make double-spend impossible at the DB layer.
   The locking discipline transfers to capture/refund/settlement.

7. **Test patterns** — pure-engine unit tests, explicit float-rejection tests, static
   migration-invariant tests (`test_pricing_migration.py`), and the `46 passed` harness.
   Reusable as test *shape*; the assertions are OpenCode's domain.

8. **Alembic head merge (structural half of the migration)** — `d20261120pyld` merges
   `c20261113mfa` and `d20261117assistantmemory`. Any future migration, including
   Freebuff's payments migration, needs a single unambiguous head. The merge intent is
   reusable; the 17 `create_table` calls are not.

**Not reusable:** promotion stacking, coupon validation, loyalty tiers/rewards/referrals,
delivery zones/fuel/min-fee, `/manage/pricing` UI, Flutter checkout. Those are OpenCode's.

---

## 5. Overlap and collision risk register

| # | Risk | Trigger | Effect | Mitigation |
| --- | --- | --- | --- | --- |
| R1 | Duplicate permission keys | Both trees seed `promotions.*` / `delivery.pricing.*` | Unique violation on `permissions.key`, or silently divergent descriptions | Single owner decides key names; the other side drops §3.5 and §3.6 |
| R2 | Duplicate table names | OpenCode also creates `promotions`, `loyalty_accounts`, `delivery_pricing_policies` | `DuplicateTable` on `alembic upgrade head` | Unified schema review before any upgrade — the explicit reason the migration is unapplied |
| R3 | Conflicting revision graph | Both branches add a migration revising the same head | Two heads again, ambiguous `upgrade head` | Merge head only, or renumber after schema decision |
| R4 | `orders.py` checkout conflict | Both sides edit quote/confirm | Lost pricing logic, or double-applied discounts | Do not merge; re-implement against OpenCode's final checkout |
| R5 | Quote contract drift | `schemas/orders.py` diverges from `cards.tsx`/Flutter | Runtime KeyError / undefined price display | Contract owned by OpenCode; web/Flutter follow it |
| R6 | Delivery authority split | `branch.delivery_fee` fixture fallback vs policy engine | Two different fees for the same order | OpenCode decides the authoritative source |
| R7 | Loyalty double-earn | Both implementations earn on `delivered` | Points inflation | Only one ledger may exist; KORSERA remains Freebuff's |
| R8 | Migration auto-apply | Anyone runs `alembic upgrade head` in this tree | 17 tables + 4 permissions created on a shared DB | Flagged: `d20261120pyld` is currently the **sole head** of this tree |

R8 deserves emphasis: because this revision is the only head, any `alembic upgrade head`
executed from this working copy applies the whole pricing schema. That is not a merge, but
it is one command away. It stays unapplied by policy until the unified schema is reviewed.

---

## 6. What was done, and what was deliberately not done

Done in this step: inventory, hashing, hunk-level attribution, reusability analysis, this
document. No source file was changed.

Not done, by instruction:

- no merge, cherry-pick, rebase, commit, push or worktree operation;
- no `alembic upgrade`, `stamp` or `downgrade` against any database;
- no deletion, revert, `git checkout --`, `git clean` or stash;
- no read or write of `C:\dev\SOFRA-opencode`, `C:\dev\SOFRA-customer-ordering` or any
  other agent worktree;
- no new promotions, loyalty, delivery, Flutter or admin feature work;
- no financial command center (reserved for the final implementation stage, immediately
  before end-to-end testing).

---

## 7. Next Freebuff work (financial domain only)

Sequence, each step independent of OpenCode's schema review:

1. **Ledger kernel** — append-only, idempotent, double-entry, `Decimal`-only, built on
   `money.py`; database triggers rejecting `UPDATE`/`DELETE`, as the loyalty ledger did.
2. **Payment intents and capture** — extend the existing fail-closed `PaymentProvider`
   protocol; no provider approved, so no credentials and no live calls.
3. **Refunds and cancellation reversal** — full and partial, capped at captured amount,
   reversing exactly what was captured, never producing a negative total.
4. **Settlements and commissions** — period-based, derived from ledger entries, with
   reconciliation totals that must sum to zero across the double entry.
5. **Reconciliation and reporting queries** — read-only, auditable, no mutation paths.
6. **Financial command center UI** — last stage only, after the above pass end-to-end.

Explicit non-goals: promotions, discounts, loyalty points, delivery fee policy, customer
Flutter checkout, partner admin dashboards.

---

## 8. Open items requiring owner / OpenCode input

1. **Unified schema decision** — whose `orders` money columns, whose table names, whose
   permission keys. Until then the migration stays unapplied.
2. **OpenCode inventory** — their work is uncommitted at baseline, so this report maps
   overlap **by domain and by my files**, not against their actual file list. A read-only
   file list from `C:\dev\SOFRA-opencode` would make §2 exhaustive rather than
   conservative; it was not read, per the boundary instruction.
3. **Permission defaults** — manager gets `promotions.manage` but not
   `delivery.pricing.manage`. Proposal only, unapproved.
4. **`money.py` placement** — shared kernel, so it needs a home both owners can import
   without one side owning the other's package.
5. **Historical seed mutation** — §3.6 changes two old revisions. Revert or keep is
   OpenCode's call.
