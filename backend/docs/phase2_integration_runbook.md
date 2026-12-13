# SOFRA Phase 2 Integration Runbook

## 1. Scope and hard boundary

This runbook describes the **default-disabled Phase 2 integration boundary**
implemented in `backend/app/integration/`. Phase 2 is engineering only.

It does **not** provide:

- an HTTP server, FastAPI route, listener, socket, or provider call;
- an application startup hook, lifespan task, scheduler, thread, or worker loop;
- an Alembic migration or production table creation;
- a secret store, environment-based enable switch, or production `Transport`;
- payment, refund, loyalty, discount, delivery-cost, or PayTabs operation;
- owner approval for any of the five pending financial policies.

Nothing in Phase 2 imports `app.main`, domain services, domain models, Alembic,
or PayTabs. The only durable tables used by the tests are the isolated Phase 1
`integration` schema tables created directly by the test harness.

**Activation is not authorized by this document.** Starting a real receiver,
worker, migration, credential store, or sandbox test requires separate owner
approval.

---

## 2. Components and ownership

| Component | Module | Responsibility |
|---|---|---|
| Wire contract, canonical JSON, event registry | `contract.py` (Phase 1) | Parse/build envelopes; unchanged by Phase 2 |
| HMAC, `kid`, rotation, replay cache | `security.py` (Phase 1) | Verify signed bytes; unchanged by Phase 2 |
| Outbox / inbox / cursor | `outbox.py`, `inbox.py` (Phase 1) | Durable state, ordering, retries; unchanged by Phase 2 |
| Key descriptors and safe rotation | `key_management.py` | Repr-safe wrapper over Phase 1 `KeyRing` |
| Receiver boundary | `receiver.py` | HTTP-like validation and status mapping |
| Worker boundary | `worker.py` | One explicit cycle over Phase 1 outbox/inbox |
| Transport containment | `resilience.py` | Convert timeouts/disconnects to retryable results |
| Redacted observability | `observability.py` | Allowlisted counters, records, health/readiness |
| Neutral financial gates | `financial_gates.py` | Deny-by-default decision check; no operation |
| Runtime defaults | `runtime_config.py` | All runtime flags default to `False` |

The **caller owns the database transaction**. `handle()` and `process_once()`
must be called inside a caller-created `Session`; the caller commits on success
and rolls back on error. Phase 2 never commits.

---

## 3. Configuration defaults

`Phase2Config()` is deliberately inert:

| Field | Default |
|---|---|
| `owner` | local repository source (`opencode` or `freebuff`) |
| `enabled` | `False` |
| `receiver_enabled` | `False` |
| `worker_enabled` | `False` |
| `max_body_bytes` | `1_048_576` (1 MiB) |
| `financial_gate` | `FinancialGate()` → `enabled=False`, no approvals |

The module **does not read environment variables, settings files, `.env`, or
secrets**. There is no config-file path that enables Phase 2 or any financial
decision. Activation requires an explicit in-process `Phase2Config(...)` object
constructed by caller code that is not part of this phase.

- `config.receiver_active` is true only when `enabled and receiver_enabled`.
- `config.worker_active` is true only when `enabled and worker_enabled`.
- A disabled receiver returns `503` / `status="disabled"`.
- A disabled worker raises `Phase2Disabled` from `process_once()`.

---

## 4. HTTP / Webhook contract

The receiver is framework-agnostic. It does not open a port. A future
authenticated endpoint would call:

```python
receiver.WebhookReceiver(
    config=config,
    verifier=verifier,
    observer=observer,
    handler=contract.record_only_handler,
).handle(session, body=raw_bytes, headers=request_headers)
```

### Required request shape

- Method/session: supplied by the future caller; Phase 2 validates only the
  supplied body and headers.
- `content-type: application/json` (parameters such as `charset=utf-8` are
  accepted because only the media type is compared).
- Body: exact Phase 1 canonical JSON bytes. Whitespace, key order, and value
  bytes are signed; do not re-serialize before verification.
- `x-sofra-event-id`: must equal `event_id` inside the envelope.
- `x-sofra-timestamp`: Unix seconds as decimal text.
- `x-sofra-signature`: `t=<unix>,kid=<kid>,v1=<hex_hmac>`.

The signed material is the ASCII `t` value, a dot, the `kid`, a dot, and the raw
body: `<timestamp>.<kid>.<body>`. HMAC-SHA256 is verified by the Phase 1
`Verifier`. Timestamp tolerance is **300 seconds**. The process-local replay
cache rejects reuse of the exact signed material for **600 seconds**.

Header lookup is case-insensitive for the three `x-sofra-*` headers and
`content-type`. Body size is checked before JSON parsing.

### Response mapping

| `ReceiverResult.status` | HTTP | Meaning |
|---|---:|---|
| `applied` | 200 | New valid event recorded and handler returned normally |
| `duplicate` | 200 | Event already recorded; original result reused |
| `ignored` | 200 | Explicit no-effect outcome from a Phase 1-compatible handler |
| `deferred` | 202 | Sequence gap; durable row waits for contiguous drain |
| `received` | 202 | Stored before processing |
| `processing` | 202 | Stored and locked for processing |
| `disabled` | 503 | Phase 2 runtime flag is off |
| `missing_event_id_header`, `event_id_header_mismatch`, `timestamp_header_mismatch` | 400 | Header contract failure |
| `invalid_signature`, `unknown_kid`, `expired_timestamp`, `signature_error` | 401 | Fail-closed verification failure |
| `replay`, `conflict`, `stored_integrity_failure` | 409 | Replay, idempotency conflict, or stored-body change |
| `body_too_large` | 413 | Body exceeds `max_body_bytes` |
| `unsupported_content_type` | 415 | Media type is not `application/json` |
| `incompatible`, `failed` | 422 | Version/source/target/event-type mismatch or handler/invalid-contract failure |

Reason strings are pass-through tokens only. Bodies, headers, keys, signatures,
and exception text are never written to observer records.

---

## 5. Receiver lifecycle: explicit start and stop

There is no background receiver process in Phase 2.

**Start (explicit caller action):**

1. Build keys with `ManagedKeyRing([...], active_kid=...)`. Keys may overlap
   during rotation; `rotate()` returns a new ring and leaves the old one usable.
2. Create a Phase 1-compatible `Verifier` from the ring.
3. Create an explicitly enabled `Phase2Config` with `receiver_enabled=True`.
4. Create `WebhookReceiver` and call `handle()` once per supplied request.
5. Commit the caller's session after a successful result; roll back on error.

**Stop (explicit caller action):**

1. Stop passing requests to `handle()`.
2. Discard the receiver/verifier objects, or construct a default `Phase2Config`
   so subsequent calls return `503`.
3. There is no socket, listener, task, or thread to close. No shutdown hook is
   required or provided.

If a future FastAPI endpoint or reverse proxy is added, authentication, TLS,
rate limiting, and request-size enforcement at the edge are outside this phase
and require separate approval.

---

## 6. Worker lifecycle: explicit start and stop

There is no loop, scheduler, or lifespan hook in Phase 2.

**Start (explicit caller action):**

1. Create an enabled `Phase2Config` with `worker_enabled=True`.
2. Create a Phase 1 `Transport` implementation. The repository currently ships
   only the in-memory mock transport used by tests.
3. Create `IntegrationWorker(config, transport, verifier, ...)`.
4. Call `process_once(session)` one bounded cycle at a time. The call:
   - claims/due-dispatches the outbox through Phase 1 `claim_batch()` /
     `dispatch_batch()`;
   - retries failed and deferred inbox rows through Phase 1 `retry_failed()` /
     `retry_deferred()`;
   - wraps the transport with `GuardedTransport`;
   - returns merged Phase 1 + Phase 2 counters.
5. Commit the caller's session after the cycle; roll back on unexpected error.

**Stop (explicit caller action):**

1. Stop scheduling `process_once()` calls.
2. Discard the worker or construct a default `Phase2Config` so further calls
   raise `Phase2Disabled`.
3. There is no running thread or loop to cancel. Phase 2 does not sleep and does
   not own a timer.

`worker_id` must be unique per concurrent worker instance. `batch_limit`
defaults to 50. Stale `processing` locks are reclaimed by Phase 1 after 5
minutes; concurrent claims use `SKIP LOCKED`.

---

## 7. Retry, dead-letter, and recovery behavior

Phase 2 delegates durable state transitions to Phase 1 and adds only exception
containment:

- Outbox attempts: max **5**. Backoff: `1, 2, 4, 8, 16` seconds, capped at 60.
- Inbox handler attempts: max **5** with the same capped exponential backoff.
- Deferred rows are re-evaluated every **30 seconds**; unresolved gaps older
  than **1 hour** are marked dead-letter with `gap_unresolved:` and can be
  re-armed when the missing sequence arrives.
- Sequence gap above `1000` is rejected as too large by Phase 1.
- `TimeoutError` → retryable `timeout`.
- `ConnectionError` → retryable `disconnect`.
- Any other exception → non-retryable `transport_error` / dead-letter. Exception
  text, including any secret-like marker, is not logged by Phase 2.
- A returned `DeliveryResult(ok=False, retryable=True)` is retried by Phase 1;
  `retryable=False` dead-letters it.
- Recovery after a process restart uses Phase 1 stale-lock reclaim. No manual
  table rewrite is provided or approved.

Use `worker.metrics(session)` to merge Phase 1 outbox/inbox status counts with
Phase 2 counters before deciding whether a dead-letter needs owner review.

---

## 8. Observability and safe logging

`Phase2Observer` stores only allowlisted tokens. It never stores raw bodies,
raw headers, signatures, secrets, or arbitrary exception strings.
`render_logs()` emits sanitized `component/event/event_id/kid/detail` fields.

Common Phase 2 counters:

- `receiver.requests`, `receiver.applied`, `receiver.duplicate`,
  `receiver.deferred`, `receiver.failed`, `receiver.replay`,
  `receiver.invalid_signature`, `receiver.unknown_kid`, `receiver.disabled`, etc.
- `transport.timeout`, `transport.disconnect`, `transport.transport_error`,
  `transport.invalid_transport_result`, `transport.failed`.
- `worker.cycles`, `worker.outbox.*`, `worker.inbox_failed.*`,
  `worker.inbox_deferred.*`.

`health_report(config)` returns `disabled` or `ok`. `readiness_report(...)`
returns `ready` or `not_ready` with explicit reasons such as `phase2_disabled`,
`receiver_disabled`, `worker_disabled`, `keyring_unavailable`, and
`transport_unavailable`. No key material is inspected.

This is an in-process observer only. Exporting metrics to a monitoring system
is a future activation decision.

---

## 9. Five pending financial decisions

All five decisions remain **unapproved**. The gate is deny-by-default and is
not a policy engine: it authorizes no operation and invents no amount, timing,
account, ledger entry, or retry rule.

| Decision | Affected components / wire events | Phase 2 state |
|---|---|---|
| COD collection / refund | receiver refund events; worker refund retries; Freebuff COD/ledger boundary; OpenCode order-total read-only boundary | Gated; no money call |
| Payment expiry / late success webhook, including the 15-minute proposal | receiver payment/capture/failure events; worker expiry timing; Freebuff payment state boundary | Gated; no expiry or capture rule chosen |
| Provider-state conflict before a new Payment Intent | receiver reconciliation/payment events; worker conflict quarantine/replay; Freebuff intent-creation boundary | Gated; no new intent call |
| Loyalty reversal on cancel / full / partial refund | receiver order/refund events; decision-gated handler boundary; OpenCode loyalty ledger | Gated; ledger untouched |
| Delivery-discount accounting | receiver due-revision/refund events; decision-gated handler boundary; OpenCode discount and Freebuff finance boundaries | Gated; no accounting entry |

`gated_handler(handler, gate)` can wrap a future decision-dependent handler. With
the default `FinancialGate()` it fails closed with
`phase2_financial_gate_disabled`. Even an explicitly enabled gate with explicit
approvals only permits the wrapped handler to run; Phase 2 still supplies no
financial operation.

The 15-minute expiry value is a **proposal only**. It is not implemented, not
stored as a default, and not applied to any event.

---

## 10. Migration and database boundary

No Phase 2 migration file exists or was applied. Alembic heads remain:

- OpenCode: `i20261122tariffrouting`
- Freebuff: `j20261126inbox`

The Freebuff notification revision `j20261126inbox` is independent external
work. Phase 2 did not modify, rename, merge, or delete it.

Production tables, order totals, loyalty ledgers, discounts, and finance
journals are outside the tested boundary. Do not treat Phase 2 mock evidence as
permission to apply a migration or activate durable production tables.

---

## 11. Verification commands

Run from `backend/`:

```powershell
python -m ruff check app/integration tests/test_phase2_integration.py
python -m pytest tests/test_phase2_integration.py -q
python -m pytest tests/test_phase1_integration.py -q
python -m pytest tests/test_phase1_integration.py -q -k "concurrent or restart or deferred or gap or duplicate or retry or order"
```

Migration guard tests:

```powershell
# OpenCode
python -m pytest tests/test_migration_graph.py tests/test_migration_target_guard.py -q

# Freebuff
python -m pytest tests/test_migration_target_guard.py tests/test_migration_sql_safety.py -q
```

All integration tests use the disposable PostgreSQL harness in
`tests/ephemeral_postgres.py` and the isolated `integration` schema. No shared
database, real provider, PayTabs credential, or network message is used.

---

## 12. Required approvals before any activation

Owner approval is still required for:

1. Each of the five financial policies above.
2. Secret store, key-rotation procedure, and durable replay strategy.
3. Production `Transport` and an authenticated, TLS-protected receiver.
4. Migration design, review, backup/restore drill, and deployment window.
5. Sandbox credentials/account and any real PayTabs interaction.
6. Worker scheduling/indexes, monitoring export, dead-letter operations, and a
   separate end-to-end test/rollout plan.

Until those approvals exist, the correct operational state is **disabled**.
