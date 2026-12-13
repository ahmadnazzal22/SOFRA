# Promotions, delivery pricing and customer loyalty

Status: implemented in the canonical backend (`backend/`), the Next.js customer and
partner web (`app/`), and the Flutter client module (`mobile/lib/features/checkout`).
Database-backed integration tests could not be executed in this environment because no
usable PostgreSQL/PostGIS instance was available (see [Limitations](#limitations-and-blockers)).

## 1. Money model

- All amounts are exact `Decimal`; floats are rejected at the schema boundary and never
  used for money arithmetic.
- Currency is JOD with three decimal places. Every rounding step uses
  `ROUND_HALF_UP` (`app/services/money.py`).
- The server is the only pricing authority. Clients send cart lines, an address and
  coordinates; they never send prices, fees or totals.
- Orders snapshot what was charged: line unit prices, line discounts, promotion
  discount, delivery discount, loyalty discount, delivery fee and a JSONB delivery
  breakdown plus a promotion snapshot. Later catalogue or policy edits never rewrite
  history.
- Quote confirmation uses the existing fingerprint contract (`X-Quote-Fingerprint`,
  `X-Expected-Order-Total`, `X-Quote-Expires-At`) with an enriched fingerprint that
  includes promotions, loyalty and delivery policy versions. A stale quote is rejected
  instead of silently repriced.
- Database checks guarantee non-negative money, discounts within the subtotal, and
  consistent totals at the storage layer as a backstop.

## 2. Promotions engine

Pure evaluation lives in `app/services/promotions/engine.py`; persistence, permissions,
redemptions and auditing live in `app/services/promotions/service.py`.

Supported types: `percent`, `fixed`, `free_delivery`, `delivery_percent`,
`delivery_fixed`, scoped to `order`, `item`, `category` or `delivery`.

Eligibility considers: branch/item/category targeting, schedule (`starts_at`/`ends_at`,
weekday mask, daily window including overnight windows), minimum subtotal, coupon code,
first-order-only, new-customer-only, minimum loyalty tier, total redemption limit and
per-customer limit. Codes are normalised to upper case and may contain only letters,
digits, `-` and `_`.

Stacking is deterministic and independent of database row order:

1. Eligible promotions are sorted by `priority` ascending, then by the larger computed
   discount first, then by id.
2. A non-stackable promotion applies alone (the best one wins).
3. Promotions sharing an `exclusion_group` are mutually exclusive; the first in the
   deterministic order wins.
4. Item/category discounts are allocated per line, capped at the line total, so an order
   can never go negative. Delivery promotions discount only the delivery fee.

Limits are concurrency-safe: promotion rows are locked (`SELECT … FOR UPDATE`) before a
redemption is written, and the unique constraint `(promotion_id, order_id)` makes a
duplicate redemption impossible even under retries. Redemptions are reversed when an
order is rejected or cancelled, restoring the counters.

## 3. Delivery pricing

The pure fee engine is `app/services/delivery_pricing.py`; policy resolution, zones,
fuel history and administration are in `app/services/delivery_pricing_service.py`.

**Policy resolution:** branch policy → store policy → global policy. Policies have a
status, an effective window and a version. When no policy resolves, checkout fails with
`409` rather than guessing a fee. The existing test-fixture branch fallback
(`delivery_policy_source == "test_fixture"`, `branch.delivery_fee`) is preserved so the
existing order suite keeps its deterministic behaviour.

**Distance:** straight-line (`straight_line`) geodesic distance in metres between the
branch location and the delivery coordinates via PostGIS `ST_Distance` on `geography`.
No routing provider is used; the quote states its basis so a future road-distance
provider can be added without changing the contract.

**Fee formula (configurable per policy):**

```
fee = base_fee
    + max(0, distance_km - included_km) × per_km_fee
fee = fee × zone_multiplier + zone_adjustment      (optional zone)
fee = fee + fuel_adjustment                        (optional, capped)
fee = clamp(fee, min_fee, max_fee)                 (max optional)
fee = 0                                            if free_delivery applies
```

The free-delivery threshold and delivery promotions bypass the minimum-fee clamp: a
free delivery stays free. A delivery promotion may reduce or zero the fee but never
below zero, and it is recorded separately from the base fee.

**The previously discussed candidate formula `0.75 + (distance_km − 2) × 0.25` is
implemented as an example configuration, not a universal rule.** It equals
`base_fee = 0.750`, `included_distance_m = 2000`, `per_km_fee = 0.250`, `min_fee = 0`
and is only applied if the owner creates such a policy. No pricing defaults were
invented in code.

**Fuel adjustment:** the policy stores a reference fuel price per litre and a surcharge
per kilometre. The adjustment is proportional to the current fuel price relative to the
reference, scaled by the chargeable distance and capped by `fuel_surcharge_cap`. Fuel
prices are an append-only history (`delivery_fuel_prices`) recorded by an administrator;
there is no automatic scraping or external index integration.

**Zones:** optional per-branch polygons (`delivery_zones`) with a multiplier and a fixed
adjustment, matched with `ST_Contains`. The stricter of zone and policy rules is the
policy clamp; zones never bypass the free-delivery or promotion rules.

There is intentionally **no per-order manual delivery-fee override**, because it would
create a fee-manipulation path with no audit-friendly business rule. Legitimate cases are
covered by policies, zones, free-delivery thresholds and delivery promotions.

## 4. Loyalty programme

Append-only ledger in `loyalty_ledger_entries`; `loyalty_accounts.points_balance` is a
cached projection maintained inside the same transaction. Database triggers reject
`UPDATE`, `DELETE` and `TRUNCATE` on the ledger and on fuel prices.

- **Earn:** only when an order reaches `delivered`. Points are
  `floor(order subtotal after discounts × points_per_currency_unit × tier multiplier)`;
  the entry is idempotent per `(order, earn)` through `idempotency_key`.
- **Redeem:** at checkout, capped by the programme's `max_redeem_percent`, the minimum
  redemption threshold, the customer's available balance and the order total. Points and
  a reward cannot be combined in one order. Redemptions lock the account row and write a
  negative ledger entry; the discount appears as `loyalty_discount`.
- **Reverse:** rejected/cancelled orders reverse both earned and redeemed points,
  capped at the available balance, with a compensating entry rather than mutating
  history.
- **Tiers:** threshold-based ranks with a multiplier (seeded in the migration; ranks
  can be edited by an administrator). Tier is derived from lifetime points.
- **Rewards:** catalogue of point-cost rewards, redeemable per order.
- **Referrals:** one code per customer, one referral per referred customer, no
  self-referral. The referrer is rewarded on qualification (the referred customer's
  first delivered order) and the referred customer receives their bonus.
- **Expiry:** an administrator-triggered, advisory-locked job expires points by ledger
  age; expired points are written as entries, never by deleting history.
- **Adjustments:** administrator-only, reason-required, audited through `record_event`.

## 5. API surface

| Method | Path | Auth |
| --- | --- | --- |
| POST | `/orders/quote` | customer |
| POST | `/orders` | customer |
| GET | `/stores/{store_id}/promotions` | `promotions.read` |
| POST | `/stores/{store_id}/promotions` | `promotions.manage` |
| GET/PATCH | `/promotions/{id}` | store member with read/manage |
| POST | `/promotions/{id}/status` | `promotions.manage` |
| GET | `/branches/{branch_id}/promotions` | customer (active campaigns) |
| POST | `/delivery/quote` | customer |
| POST | `/branches/{branch_id}/delivery-pricing/preview` | `delivery.pricing.read` |
| GET/POST | `/stores/{store_id}/delivery-policies` | `delivery.pricing.read` / `.manage` |
| PATCH | `/delivery-policies/{id}` | `delivery.pricing.manage` |
| POST | `/delivery-policies/{id}/status` | `delivery.pricing.manage` |
| GET/POST | `/branches/{branch_id}/delivery-zones` | `delivery.pricing.read` / `.manage` |
| GET | `/loyalty/account`, `/loyalty/history`, `/loyalty/rewards` | customer (self) |
| GET | `/loyalty/referral-code`, `/loyalty/referrals` | customer (self) |
| POST | `/loyalty/referrals/attribute` | customer (self) |
| POST | `/admin/loyalty/rewards`, `/admin/loyalty/adjustments`, `/admin/loyalty/expire` | SOFRA administrator |
| GET/PATCH | `/admin/loyalty/settings`, `/admin/loyalty/tiers` | SOFRA administrator |
| GET/POST | `/admin/delivery/fuel-prices` | SOFRA administrator |

Store endpoints check the caller's membership and the specific store permission;
customer endpoints are scoped to the authenticated user. Mutations reject foreign
origins at the BFF.

## 6. Permissions

New permissions, seeded by the migration and mirrored in
`app/services/store_permissions.py`, the historical seed snapshots and
`tests/test_catalog_migration.py`:

| Permission | Owner | Manager | Others |
| --- | --- | --- | --- |
| `promotions.read` | yes | yes | no |
| `promotions.manage` | yes | yes | no |
| `delivery.pricing.read` | yes | yes | no |
| `delivery.pricing.manage` | yes | no | no |

These grants are conservative defaults and require owner approval before production use;
they are documented as a decision, not as an approved commercial policy.

## 7. Schema and migration

Migration `d20261120_promotions_loyalty_delivery` (`revision = "d20261120pyld"`) merges the
two previous heads (`c20261113mfa`, `d20261117assistantmemory`) and is additive:

- New tables: `promotions`, promotion targets/redemptions, `delivery_pricing_policies`,
  `delivery_zones`, `delivery_fuel_prices`, `delivery_fee_quotes`, `loyalty_tiers`,
  `loyalty_program_settings`, `loyalty_accounts`, `loyalty_ledger_entries`,
  `loyalty_rewards`, `loyalty_reward_redemptions`, `referral_codes`, `referrals`.
- New order columns: `promotion_discount`, `delivery_discount`, `loyalty_discount`,
  `discount_total`, `loyalty_points_redeemed`, `coupon_code`, `delivery_distance_m`,
  `delivery_pricing_policy_id`, `delivery_fee_breakdown`, `promotion_snapshot`, plus
  `order_items.discount_amount`.
- Constraint and index highlights: unique `(promotion_id, order_id)` redemption,
  idempotent ledger keys, partial unique active policies per branch/store/global,
  non-negative money checks, consistent totals checks, append-only triggers for the
  loyalty ledger and fuel prices.
- Seeds: four permissions with role grants, loyalty tiers and the programme settings
  singleton.
- `downgrade()` refuses to drop the tables while loyalty, redemption or fee history
  exists; it never deletes financial history.

Apply with the existing guarded runner (target database must be `sofra_test` or
`sofra_dev`):

```bash
cd backend
./.venv/Scripts/python.exe -m alembic upgrade head
```

## 8. Web and mobile surfaces

- **Partner console** (`/manage/pricing`, linked from `/manage`): lists and creates
  promotions (draft status), lists and creates store delivery policies (including the
  fuel fields), toggles promotion status, and shows loyalty programme settings for
  SOFRA administrators. It calls the same permission-checked endpoints through the
  first-party BFF.
- **Customer web** (`app/components/conversation/cards.tsx`): the quote card shows the
  distance, zone, free-delivery state, fuel adjustment, each applied promotion, line
  discounts, the promotion/delivery/loyalty discounts, the discount total, the final
  total and the redeemable points balance.
- **Flutter** (`mobile/lib/features/checkout`): typed quote model, repository for
  `/orders/quote` and `/loyalty/account`, and an Arabic RTL `CheckoutSummaryCard` with
  coupon entry and a loyalty redemption switch. It is a reusable feature module: the
  current mobile app is chat/catalogue-only (no cart or account session), so the card is
  not yet mounted in a checkout screen.

## 9. Security and abuse prevention

- No client-supplied money, totals, fees or discounts are trusted.
- Coupon/code normalisation, deduplication and length limits; a maximum of five codes per
  quote.
- Redemption limits enforced under row locks and unique constraints; reversal restores
  counters exactly.
- Points cannot go negative; reversals are capped; the ledger is append-only at the
  database level; balances are re-derivable from the ledger.
- Store scoping on every partner endpoint plus permission checks; customer endpoints
  derive the customer from the token, never from the request body.
- Audit events recorded for promotion, policy, fuel, loyalty adjustment and expiry
  operations through the existing `record_event` path.
- Free delivery and promotions cannot produce a negative total; database checks reject
  such rows.
- Quote fingerprint includes all pricing inputs so a price cannot be locked in and then
  changed underneath the customer.

## 10. Configuration

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Application database (PostgreSQL + PostGIS) |
| `TEST_DATABASE_URL` | Test database; must be named `sofra_test` |

Currency and point values are stored per policy/programme row, not in environment
variables. The mobile client reads `SOFRA_API_BASE_URL` as a compile-time constant.

## 11. Verification

Executed and passing in this environment:

```bash
cd backend
./.venv/Scripts/python.exe -m pytest -q tests/test_money.py tests/test_promotions_engine.py \
  tests/test_delivery_pricing_engine.py tests/test_pricing_migration.py \
  tests/test_catalog_migration.py -p no:warnings   # 46 passed
./.venv/Scripts/python.exe -m ruff check app tests migrations
./.venv/Scripts/python.exe -c "import app.main"
```

```bash
cd mobile
flutter analyze      # no issues in the new checkout feature
flutter test test/order_quote_test.dart   # 4 passed
```

```bash
npx tsc --noEmit     # no errors in app/ (three pre-existing tests/e2e errors remain)
```

Not executed: database-backed integration tests (promotions redemption, delivery
policy resolution/zones/fuel, loyalty earn/redeem/expire/reversal, checkout and
cancellation/refund flows) because no PostgreSQL instance was reachable. The units they
would exercise are covered by the pure engine tests; the SQL, triggers, constraints and
concurrency paths are not runtime-verified.

## 12. Limitations and blockers

1. **No database available during this work.** Docker Desktop failed to start, the local
   PostgreSQL 18 service rejected the project credentials, and private-cluster attempts
   were blocked by Windows excluded port ranges / `pg_ctl` start failures. All DB-backed
   tests are therefore unrun, and the migration has not been applied here.
2. **No per-order fee override** (deliberate; see §3).
3. **Straight-line distance only.** Road distance/routing needs a provider decision and
   an approved vendor.
4. **Fuel prices are manual.** No automatic fuel-index feed.
5. **Permission grants are proposals** pending owner approval.
6. **Next.js customer coupon entry** is not exposed in the conversation flow; the API,
   admin console and Flutter module support coupons and points.
7. **Flutter checkout card is not mounted** in a screen because the app has no cart or
   authenticated account flow yet.
8. Pre-existing, unrelated failures: `tests/e2e/*.ts` type errors in `npx tsc --noEmit`,
   `mobile/test/widget_test.dart` fails, and `app/api/routes/admin.py` has an unused
   `AdminAccountItem`/`AdminAccountPage` import from pre-existing work in progress.
