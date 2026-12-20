# Phase 1 integration contract (Freebuff)

## Status

Foundation only. This package declares a versioned wire contract and durable
message plumbing. It does **not** execute payments, refunds, discounts, loyalty
writes, order-total changes, or provider calls. It is not imported by
`app.main.py`, `app.models`, Alembic, or any production route. No migration was
applied.

`LOCAL_SOURCE = "freebuff"`, `PEER_SOURCE = "opencode"`.

## Envelope (schema version 1)

Both repositories use one frozen Pydantic model, `IntegrationEnvelope`:

| Field | Rule |
|---|---|
| `event_id` | UUID string, 1-64 chars; primary dedupe identity |
| `event_type` | Registered for the claimed `source` only |
| `schema_version` | Integer; Phase 1 accepts only `1` |
| `source`, `target` | Literal `opencode`/`freebuff`; must differ |
| `sequence` | Positive per-aggregate sequence, 32-bit signed maximum |
| `aggregate_id` | UUID string; ordering cursor is per source + aggregate |
| `correlation_id` | Non-empty string linking related messages |
| `idempotency_key` | Non-empty, at most 200 chars; unique per owner |
| `kid` | Active key id used to sign the message |
| `occurred_at` | ISO-8601 timestamp with an explicit timezone |
| `payload` | JSON object; credential-like keys are rejected recursively |

Canonical bytes are `json.dumps(model_dump(mode="json"), sort_keys=True,
separators=(",", ":"), ensure_ascii=False).encode("utf-8")`. The receiver
parses the exact bytes that were signed; it never re-serializes before
verification.

## Event and command registry

Freebuff may emit:

- `payment.intent.created`
- `payment.captured`
- `payment.failed`
- `refund.succeeded`
- `refund.failed`
- `reconciliation.discrepancy`

OpenCode may emit (received by Freebuff):

- `order.due_confirmed`
- `order.status_changed`
- `order.due_revised`

Declared commands, not executed in Phase 1: `payment.start.requested`,
`refund.requested`.

## Money format

JOD amounts are JSON objects, never floats:

```json
{"amount": "12.345", "currency": "JOD", "precision": 3}
```

`jod_amount()` rejects booleans, floats and Decimals with more than three
decimal places. `is_jod_amount()` enforces `^(?:0|[1-9]\d*)\.\d{3}$`,
`currency == "JOD"` and `precision == 3`. Money field names are registered per
event type (for example `due_amount` for `order.due_confirmed` and
`paid_amount` for `payment.captured`).

## Compatibility

`check_compatibility()` fails closed. It rejects a wrong `target`, a wrong or
unknown `source`, an event type not registered for that source, and any
`schema_version` outside `1..1`. Incompatible messages are stored as
`incompatible`; their handler is never called.

## Security and replay

Signature material is `timestamp + "." + kid + "." + canonical_body`.
Header `x-sofra-signature` has the form `t=<unix>,kid=<kid>,v1=<hex>`.
`x-sofra-timestamp` and `x-sofra-event-id` are also emitted for correlation.
Verification uses HMAC-SHA256 and `hmac.compare_digest`; the accepted timestamp
window is +/- 300 seconds. A bounded **in-memory, process-local** fingerprint
cache rejects an exact signed message replayed within 600 seconds; durable
cross-worker replay protection still requires a shared store or documented
reliance on the Inbox dedupe below. KeyRing is also in-memory and supports
overlapping validity, active-key switching and revocation of inactive keys;
production keys must come from a secret store. Secrets are never logged or
persisted by this package.

## Durable plumbing

- Outbox table: `integration.integration_outbox`; states `pending`,
  `processing`, `sent`, `dead_letter`.
- Inbox table: `integration.integration_inbox`; states `received`, `processing`,
  `applied`, `deferred`, `ignored`, `conflict`, `incompatible`, `failed`,
  `dead_letter`.
- Ordering cursor: `integration.integration_inbox_cursor`. `last_sequence` is
  the last contiguous **applied** sequence; `highest_seen_sequence` and
  `gap_detected_at` expose an open gap for monitoring. The cursor is locked
  `FOR UPDATE` for every ordering decision, so concurrent deliveries for the
  same aggregate are serialized.
- Claiming uses `FOR UPDATE SKIP LOCKED`; stale locks are reclaimed after five
  minutes. Retry uses exponential backoff (1, 2, 4, 8, 16 seconds, capped at
  60) and five attempts before dead-letter. Every retry re-verifies the stored
  body digest and the stored HMAC/key id; a tampered persisted row fails closed
  instead of being applied.
- Inbox dedupe is unique on `(owner, source, event_id)`. A partial unique index
  also prevents two active rows from sharing one `(owner, source,
  aggregate_id, sequence)`. Redelivery of the same event ID returns the stored
  result without applying the event again. A different event ID at an
  already-seen sequence is recorded as a `conflict` and never applied.
- Ordering is strict and durable: `expected = last_sequence + 1`. A higher
  sequence is stored as `deferred`, not applied, and does not advance the
  cursor. When the missing sequence arrives, deferred rows are drained in order
  inside the same transaction that updates the inbox and cursor. A stale
  `sequence <= last_sequence` from a different event ID is recorded as a
  `conflict`; a stale duplicate of a known event ID remains a duplicate.
- Gaps are bounded: a sequence farther than `MAX_SEQUENCE_GAP` (1000) ahead is
  dead-lettered as `gap_too_large`; the number of held deferred/unresolved rows
  is capped. A deferred row older than one hour is marked `dead_letter` with a
  `gap_unresolved:` reason, retains its signed body and can be re-evaluated by
  `retry_deferred()` after the missing event arrives.
- The only Phase 1 handler is `record_only_handler`, which returns
  `{"effect": "none", ...}`.

## Transport and later activation

Phase 1 uses `app.integration.transport.InMemoryTransport` and `Mailbox` only:
no socket, provider, shared database, or external message. Later activation
requires owner approval, a production `Transport` implementation against an
authenticated receiver, a secret store for the HMAC keyring, a worker lifespan
hook, monitoring, and a separate end-to-end test plan. None of that is enabled
here.

See `docs/phase1_future_migrations.md` for the migration design, which is
documentation only and has not been applied.
