# Pricing, promotions and loyalty — completion register

Scope: SOFRA promotions, delivery pricing and customer loyalty, end to end.
Repository: `C:\dev\SOFRA`, branch `master`, nothing committed or pushed.

## Requirement register

| # | Requirement | Status | Evidence / gap |
| --- | --- | --- | --- |
| 1 | Audit existing repositories and identify reusable pieces | Complete | Promotions, delivery pricing and loyalty did not exist; promotion/loyalty built additively on the existing order snapshot, permission, audit and Alembic-guard architecture. `.worktrees/integration` audited only, never merged. |
| 2 | GitHub/OSS research and comparison matrix | **Not completed this pass** | No new comparison matrix was produced; the existing `docs/archive/2026-11-20-financial-research/01-github-research.md` covers payment-ledger research, not promotions. Remaining work, not a hidden gap. |
| 3 | Promotions engine (types, scope, schedules, targeting, limits, stacking) | Complete (unit-tested) | `app/services/promotions/engine.py`, `tests/test_promotions_engine.py`. DB persistence/redemption code written, not DB-tested. |
| 4 | Delivery pricing (distance, zones, fuel, per-policy formula) | Complete (unit-tested) | `app/services/delivery_pricing.py`, `tests/test_delivery_pricing_engine.py`. The `0.75 + (d−2)×0.25` candidate is a configurable example, not a universal rule. |
| 5 | Loyalty ledger, tiers, rewards, referrals | Complete (code), DB tests unrun | `app/services/loyalty/service.py`, schema, routes, migration triggers. |
| 6 | DB schema, migration, constraints, permissions, audit, jobs | Complete (migration statically tested) | `d20261120_promotions_loyalty_delivery.py`, `tests/test_pricing_migration.py`, permission catalog + historical seed snapshots + matrix updated. Migration not applied here (no DB). |
| 7 | Security and abuse prevention | Complete (design + code) | Server-authoritative pricing, no client totals, locked redemptions, unique/idempotent keys, append-only triggers, store scoping, quote fingerprint. |
| 8 | Next.js customer display (Arabic RTL) | Complete | Quote card shows distance/zone, free delivery, fuel, applied promotions, all discounts, final total, points balance. Coupon/points entry not exposed in the chat flow. |
| 9 | Next.js partner admin (promotions, delivery, loyalty) | Complete | `/manage/pricing` page linked from `/manage`, store-scoped promotion and policy management, loyalty settings for administrators. |
| 10 | Flutter integration | Partial | `mobile/lib/features/checkout` models, repository, Arabic RTL summary card, 4 passing tests. Not mounted because the app has no cart/account flow. |
| 11 | Tests actually run | Partial | 46 backend tests pass (money, both engines, migration, catalog migration); 4 Flutter tests pass; `flutter analyze` clean for new code; `next build` compiled the app. DB-backed integration suites could not run — no PostgreSQL reachable. |
| 12 | Documentation | Complete | `docs/pricing/README.md` and this register. |

## Verification commands and results

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -q tests/test_money.py tests/test_promotions_engine.py \
  tests/test_delivery_pricing_engine.py tests/test_pricing_migration.py \
  tests/test_catalog_migration.py -p no:warnings
# 46 passed

./.venv/Scripts/python.exe -m ruff check app tests migrations
# clean for changed files; 2 pre-existing F401s in app/api/routes/admin.py

./.venv/Scripts/python.exe -c "import app.main"
# ok

cd ../mobile
flutter analyze        # new feature clean; 1 pre-existing info in chat_view_model.dart
flutter test test/order_quote_test.dart   # 4 passed
flutter test           # 4 new passed; pre-existing widget_test.dart fails

cd ..
npx next build         # compiled successfully; type-check fails on pre-existing tests/e2e exports
npx tsc --noEmit       # only the same three pre-existing tests/e2e errors
```

## Changed files (this work)

Backend — new:
`app/services/money.py`, `app/services/promotions/{__init__,engine,service}.py`,
`app/services/loyalty/{__init__,service}.py`, `app/services/delivery_pricing.py`,
`app/services/delivery_pricing_service.py`, `app/models/{promotions,loyalty,delivery_pricing}.py`,
`app/schemas/{promotions,loyalty,delivery_pricing}.py`,
`app/api/routes/{promotions,loyalty,delivery_pricing}.py`,
`migrations/versions/d20261120_promotions_loyalty_delivery.py`,
`tests/test_{money,promotions_engine,delivery_pricing_engine,pricing_migration}.py`.

Backend — modified:
`app/models/orders.py`, `app/models/__init__.py`, `app/schemas/orders.py`,
`app/services/orders.py`, `app/services/store_permissions.py`, `app/main.py`,
`migrations/versions/d20261111_catalog.py`, `migrations/versions/c20261112_permission_seed.py`.

Web — new:
`app/manage/pricing/{page.tsx,pricing-console.tsx,pricing-console.module.css}`,
`docs/pricing/README.md`, `docs/pricing/completion-register.md`.

Web — modified:
`app/components/conversation/cards.tsx`, `app/components/conversation/conversation.css`,
`app/lib/types.ts`, `app/lib/locale.tsx`, `app/manage/admin-console.tsx`.

Mobile — new:
`lib/features/checkout/models/order_quote.dart`,
`lib/features/checkout/data/checkout_repository.dart`,
`lib/features/checkout/presentation/checkout_summary_card.dart`,
`test/order_quote_test.dart`.

Note: the worktree already contained 214 uncommitted/untracked entries from earlier user
work (including a restored `app/schemas/admin_dashboard.py` that unblocks `app.main`).
Nothing was committed, reset, cleaned, pushed, merged or applied to a shared/production
database.

## Blockers and readiness

1. **No reachable PostgreSQL/PostGIS** (Docker Desktop failed; local PG18 rejected project
   credentials; private cluster ports blocked by Windows). Migration and all DB-backed
   tests are unexecuted. Pilot readiness for the database layer is therefore **not
   established**.
2. Permission grants are proposed defaults and need owner sign-off.
3. No approved routing/fuel-index provider; straight-line distance and manual fuel prices
   stand in.
4. Flutter checkout card is not mounted (no cart/auth), and the Next.js chat does not
   expose coupon/points entry.
5. Pre-existing unrelated failures: `tests/e2e` type errors, `mobile/test/widget_test.dart`,
   and unused admin dashboard imports.

Minimum next steps for a pilot: provision `sofra_test`, run `alembic upgrade head`, add and
run DB integration tests for promotion redemption/concurrency, delivery policy resolution
and zones, loyalty earn/redeem/reverse/expiry and referral qualification, then review the
permission defaults with the owner.
