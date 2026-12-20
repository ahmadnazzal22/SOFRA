# SOFRA Driver — production readiness (A5)

Live courier tracking stays **disabled**. This document records what is already
true, what still blocks a real launch, and who must approve each step. It is a
readiness statement, not an authorisation.

`SOFRA_DELIVERY_TRACKING` accepts `disabled`, `test`, `live`. Anything unset or
unknown outside the test environment resolves to `disabled`, and the whole
delivery surface answers `503`. Nothing in this closure flips that value.

Run the machine check any time:

```bash
cd backend
./.venv/Scripts/python.exe -m scripts.check_delivery_live_readiness
./.venv/Scripts/python.exe -m scripts.check_delivery_live_readiness --json
```

It is read-only (no gate change, no migration, no row deletion) and exits
non-zero while any blocker stands.

## 1. Checklist produced by the script

| Check | PASS when | Status now |
|---|---|---|
| `gate` | `SOFRA_DELIVERY_TRACKING=live` | BLOCKED — deliberately `test`/`disabled` |
| `schema` | database revision equals the script head | PASS in the test cluster (`p20261201deliveryexc`); production untouched |
| `test_only_orders` | `ck_orders_test_only` dropped | BLOCKED — lifting it is an owner decision |
| `tables` | all nine delivery/tracking tables present | PASS after applying the migrations |
| `address_tolerance` | `SOFRA_DELIVERY_ADDRESS_TOLERANCE_M` set (> 0) | BLOCKED — the radius is an owner decision (A6: never invented) |
| `gps_authority` | at least one designated administrator | BLOCKED — no row is seeded by design (A7) |
| `test_data` | no `is_test_order` rows in the live database | MANAGED — live traffic must use a separate database |
| `retention` | informational: pings older than `LOCATION_PING_RETENTION_DAYS` (90) | INFO — the cleanup schedule is operational |

## 2. What is already in place

* Courier actions are ownership-checked server-side; the client's role is never
  trusted for state.
* Every mutating delivery action is idempotent by key, serialised by an advisory
  lock inside one transaction, with a fingerprint that rejects key reuse.
* `delivery_failed` is a first-class state: never delivered, never cancelled,
  never a financial movement, always an administrative review with an audit row.
* GPS relief needs a designated administrator who is not the requester; an
  administrator cannot grant themselves the authority.
* Out-of-address hand-over records the server-measured distance, the proximity
  verdict and the courier's reason; the client never supplies a distance.
* The customer app and driver app render only values the API returns; the driver
  client shows no invented earnings, daily counts or success rates.
* Offer `expires_at` remains `NULL`; no countdown and no TTL is enforced.
* Regression suites for the delivery surface, the migration safety guard and the
  live checklist pass on a disposable PostgreSQL cluster named `sofra_test`.

## 3. What still blocks a real launch

1. **Owner decision — lift `ck_orders_test_only`.** Until it is lifted every
   order is pinned to a test order; that constraint is what keeps production
   data out of reach and must be removed deliberately, with a rollback plan.
2. **Owner decision — the address tolerance.** Without
   `SOFRA_DELIVERY_ADDRESS_TOLERANCE_M` every hand-over reports
   `proximity.state = unknown`. Pick the value from measured hand-over data, not
   from a guess; the code will not invent one.
3. **Operations — designate GPS-exception administrators.** No row is seeded, so
   a fresh deployment cannot approve a single exception until the owner names
   the administrators.
4. **Operations — a dedicated live database.** Live traffic must not share a
   database with test rows (`test_data` check).
5. **Operations — candidate release build.** Signed Android release build, a
   real-device pass on at least one mid-range and one low-end Android device,
   and background-permission behaviour confirmed with the OEM battery saver on.
6. **Operations — background location permissions.** `ACCESS_BACKGROUND_LOCATION`
   justification, Play Store declaration and a user-visible explanation are
   required before shipping a tracking build.
7. **Operations — retention and monitoring.** Schedule the ping cleanup, alert on
   `429` (location budget), on `5xx` in the delivery routes and on
   `idempotency_key_reused` spikes.
8. **Support — a `delivery_failed` policy.** Who calls the customer, how long a
   failed order may sit in review, and whether the store or support reopens it.
9. **Owner approval — the actual flip.** Setting `live` is a deployment decision
   with a named approver, a rollback (`SOFRA_DELIVERY_TRACKING=disabled`), and a
   first-day watcher.

## 4. Not verified by this closure

* Field GPS accuracy, background wake-up and battery drain on real hardware.
* Play Store review outcome for background location.
* Behaviour under real network loss on a mobile carrier (unit tests simulate
  timeouts and connection errors only).
* Production database migration timing and lock duration at real data volume.

Each item above is either measured on a device or decided by the owner; none of
it is claimed as verified here.

## 5. Rollback

Everything added by this closure is additive:

* `SOFRA_DELIVERY_TRACKING=disabled` removes the surface immediately.
* The migration `p20261201deliveryexc` downgrades by dropping only the six new
  tables and restoring the three previous `check` constraints; it refuses to run
  while the new tables hold rows, so a rollback cannot silently discard an audit
  trail. Take a dump first.
* Client builds tolerate a server without the new routes: a `404` on
  `delivery/failed` is surfaced as a clear Arabic error, and the pre-existing
  `complete` path is unchanged.
