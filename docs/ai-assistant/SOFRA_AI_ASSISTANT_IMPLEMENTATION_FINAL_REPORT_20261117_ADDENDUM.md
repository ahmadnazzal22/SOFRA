# SOFRA AI Assistant — Phase Closure Addendum (2026-11-17)

This addendum records the work done on 2026-11-17 in
`C:\dev\SOFRA\.worktrees\integration` (branch `integration/phase-closure`).
Historical reports and evidence are preserved; every new artifact is timestamped.
The earlier main report `SOFRA_AI_ASSISTANT_IMPLEMENTATION_FINAL_REPORT.md` keeps
its content and now points here from its final section.

## 0. Workspace, safety and protected resources

- Worktree verified: `C:/dev/SOFRA/.worktrees/integration`, branch
  `integration/phase-closure`, all edits confined to that path.
- Protected checkout `C:\dev\SOFRA` was not edited (speech adapter hashes
  `d09b0f5e…` and `658c5962…` unchanged).
- No stage / commit / push / merge / rebase / reset / stash and no deployment.
- `sofra_dev` untouched: 36 public tables, 1 user, 0 orders, alembic
  `d20261117merge`. `backend-db-1` healthy on `127.0.0.1:55432`.
- All backend tests used `sofra_test` only and left it empty afterwards
  (`users/orders/refresh_sessions/assistant_*` all 0; alembic `d20261119confirm`).
- Snapshot of the dirty worktree: `evidence/workspace-status-20261117-post-ws5.txt`.

## 1. Workstream 1 — Backend test isolation: CLOSED

**Original symptom.** 862 passed, 21 failed, 4 skipped, 1 teardown error.

**Root cause.** A single committed `refresh_sessions` row
(`395daba3-e679-4e5c-8bc0-4f34705891ed`) survived in the shared `sofra_test`
database from an earlier interrupted run. `test_mfa_lifecycle.py` asserted on a
*global* `select(RefreshSession.id)` count, so the leaked row failed a test that
should only ever see its own user's sessions; the remaining failures cascaded from
the contaminated state and a stuck socket.

**Fix (two parts, no assertion weakening).**
1. Removed exactly the leaked rows in `sofra_test` through targeted SQL (audit
   rows via `auth_audit_log_purge_ids`, then dependent session/token/user rows).
   No truncate, no schema change, no credential change, `sofra_dev` never touched.
2. Scoped the two brittle assertions in `backend/tests/test_mfa_lifecycle.py` to
   `where(RefreshSession.user_id == user.id)` — the same behavioural intent, but
   immune to other rows.
3. Added `backend/tests/test_test_database_isolation_regression.py` (2 tests):
   rolled-back `db_session` writes never persist, and isolation-sensitive session
   queries are user-scoped.

**Evidence.** `evidence/backend-failing22-recheck-20261117.log` (all 22 previously
failing/erroring tests pass), `backend-suite-full-20261117-run1.log` and `run2.log`
(883 passed / 4 skipped before the new tests), `backend-suite-full-20261117-run3.log`
(1 failure: an assertion on the old provider error string), `run4.log` and
`run5.log` (**911 passed, 4 skipped, exit 0, twice consecutively**).

**Acceptance.** Zero unexpected failures, zero teardown errors, repeatable runs,
`sofra_test` empty afterwards, `sofra_dev` untouched. The 4 skips are all
`tests/test_ollama_assistant_integration.py` lines 45/57/73/83, each stating
"Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests" — justified by the
WS5 rule that no local model is installed.

## 2. Workstream 2 — Pydantic AI and tool execution: CLOSED

Verified by reading the code and by the existing plus new tests:

- `assistant_runtime.py` exposes only `READ_ONLY_TOOL_NAMES`
  (`search_catalog`, `search_restaurants`, `check_delivery`, `track_order`) to a
  model, bounds rounds (`_MAX_TOOL_ROUNDS = 4`) and calls (`_MAX_TOOL_CALLS = 8`),
  validates/repairs arguments, and refuses unsafe intents.
- `create_order` is deliberately not model-callable: it is absent from
  `TOOL_DEFINITIONS`-visible names, `tool_catalog()`, `validate_tool_arguments()`
  and `execute_tool()` (each rejects non-read-only names with 404). A new HTTP test
  proves the generic endpoint cannot create an order.
- `pydantic_ai_assistant_adapter.py` uses typed tools with
  `RunContext[PydanticAIDeps]`; the authenticated user and DB session travel in
  deps and never enter the prompt; agent-side `UsageLimits(tool_calls_limit=8,
  request_limit=6)` fail closed; invalid tool arguments never reach `execute_tool`.
- Bounded retries/timeouts live in `_complete_with_timeout` (20 s wall clock, one
  retry only for transient failures). Adapter mapping is now explicit:
  `ModelRateLimitError`/`ModelQuotaExceededError` → `AssistantProviderRateLimited`
  (never retried, never routed elsewhere); connection/server/unavailable errors →
  transient (one retry); usage-limit breaches → `AssistantProviderError`.
- Logging carries trace/request ids and error *types*, never prompts, tokens or
  customer data.

Tests: `tests/test_assistant_runtime.py`, `test_assistant_conversations.py`,
`test_pydantic_ai_assistant_adapter.py` (26 passed), new
`tests/test_assistant_provider_remote.py` (18 passed).

## 3. Workstream 3 — Real HTTP order lifecycle: CLOSED

New file `backend/tests/test_assistant_order_http_lifecycle.py` (8 tests) drives
the real FastAPI app over HTTP with real authentication, real seeded test-catalog
fixtures and a real Pydantic AI agent calling the real `search_catalog` tool:

`register → verify → login → POST /assistant/chat (tool call + grounded Arabic
answer) → POST /assistant/orders/quote (full breakdown) → POST
/assistant/orders/confirm with Idempotency-Key → 201 → GET /orders/{id} →
POST /assistant/tools/execute track_order`.

Security cases in the same suite, all passing:

| Case | Result |
| --- | --- |
| Same idempotency key replay | same order id, exactly 1 order in DB |
| Different idempotency key after consumption | 409, still 1 order |
| Another authenticated customer uses the token | 404, 0 orders |
| Expired token (row expiry moved into the past) | 409 "expired", 0 orders |
| Expired token replaced by a fresh quote | 201 |
| Modified cart (quantity 2 → 3) with old token | 409 "cart", 0 orders |
| Price changed after quote | 409 "quoted total changed", 0 orders |
| Price change followed by a renewed quote | 201 at the new total |
| Confirm without a token | 422, 0 orders |
| Generic `/assistant/tools/execute` with `create_order` | 404, 0 orders |
| Provider free quota exhausted | 429 + `Retry-After: 60`, 0 orders |

Confirmation design (`assistant_confirmations.py`, `models/assistant.py`): the
bearer token exists only in the response, only its SHA-256 digest is stored, and
the row binds user id + canonical cart hash + quoted total + 10-minute expiry +
single consumption + idempotency key. Confirmation re-runs `create_order` with
`expected_total`, so a changed price or unavailable item invalidates the quote and
requires a new approval.

## 4. Workstream 4 — Device voice verification: CODE VERIFIED, DEVICE PENDING

- `flutter analyze`: **No issues found**.
- `flutter test`: **172 passed, 0 failed**, including the locale-resolution suite
  (`test/speech_locale_test.dart`) that proves Arabic/English locale selection,
  missing-voice fallback, and that a transcript only fills the editable composer.
- Implemented behaviour preserved: locales resolved from the device (Arabic
  preferred from installed `ar-*`), TTS negotiation with graceful fallback,
  language switching, no auto-submit and no order creation from speech.

**Not verified (no hardware/emulator available):** real microphone permission flow,
actual STT/TTS engine output, Arabic recognition quality, cancellation and lifecycle
on a physical Android/iOS device. Exact remaining check is documented in §9.

## 5. Workstream 5 — Free remote AI provider: INTEGRATED AND TESTED

**Provider-neutral architecture.** `configure_assistant_model_adapter` now supports
`ollama`, `pydantic-ai` (loopback Ollama through Pydantic AI) and
`openai-compatible` (remote). The FastAPI `/assistant` controller,
`AssistantModelAdapter` protocol, conversation logic and tool definitions are
unchanged; switching providers is configuration only.

**Remote free provider actually used.** `https://text.pollinations.ai/openai`
(OpenAI-compatible), anonymous tier: no account, no key, no card, response reports
`user_tier: "anonymous"`, served model `gpt-oss-20b`. Observed limit:
**1 reply per 45 seconds per IP**, enforced by HTTP 402 `{"code":"FREE_LIMIT"}`.

**Configuration guards (18 tests).** `SOFRA_ASSISTANT_FREE_ONLY` is mandatory;
`SOFRA_ASSISTANT_MODEL` is mandatory; a credential is mandatory unless the
explicitly named `SOFRA_ASSISTANT_ANONYMOUS_FREE` profile is used; the base URL
must be non-loopback HTTPS with no embedded credentials or query string; timeout
must be 1–120 s; the Ollama path still refuses non-loopback URLs.

**Guarantees.** Inference is remote (nothing local installed or executed); the
credential is server-side only and never reaches Flutter, responses or logs; an
exhausted quota fails closed with 429 and is never retried, never re-routed to
another provider, and there is **no paid endpoint or paid fallback in the code**.

**Real evidence.** `evidence/remote-free-provider-and-model-eval-20261117.md`
(provider facts, 402 body, fail-closed mapping) and
`evidence/remote-model-eval-20261117.json` / `.log` (real model calls, real tool
execution, measured latency).

## 6. Workstream 6 — Real model quality and performance: MEASURED (SUBSET)

Script `backend/scripts/evaluate_remote_model.py`, corpus
`backend/evals/assistant_conversations.json`, labels unchanged
(`label_changes: "none"`), baseline computed on the identical subset.

| Metric | Real remote model | Deterministic baseline |
| --- | --- | --- |
| Cases | 8 | 8 |
| Exact tool-set matches | 8 / 8 | 8 / 8 |
| Tool-selection precision / recall | 1.0 / 1.0 | 1.0 / 1.0 |
| Completed turns | 5 / 8 (62.5 %) | 8 / 8 |
| Failure category | `AssistantProviderRateLimited` | none |
| Latency median | 6 225.9 ms | n/a |
| Latency p95 | 8 744.1 ms | n/a |

The five completed turns exercised the full production path — remote model chooses
a read-only tool, the tool runs against real test-catalog data, the model answers
in Arabic. Context retention, multi-turn state, clarification quality, grounded
accuracy and long-conversation behaviour are **not measured** because one tool turn
needs ≥2 replies and the anonymous tier allows one reply per 45 s. The
deterministic corpus-level metrics from earlier evidence remain the only
full-corpus numbers and are unchanged.

## 7. Workstream 7 — Final independent audit

| Check | Result |
| --- | --- |
| Backend full suite (`sofra_test`, `SOFRA_TESTING=1`) | **911 passed, 4 skipped, exit 0** twice (run4, run5) |
| Assistant runtime / conversations / Pydantic AI | 26 passed |
| Remote provider configuration + quota mapping | 18 passed |
| Assistant order confirmations (service level) | 5 passed |
| Assistant order lifecycle over real HTTP | 8 passed |
| Database isolation regression | 2 passed |
| `flutter analyze` | clean |
| `flutter test` | 172 passed |
| `sofra_dev` / Docker / secrets | untouched, verified |
| Git history | unchanged; worktree dirty by design |

## 8. Files changed or added in this pass

- `backend/app/services/assistant_provider.py` — remote `openai-compatible`
  provider, free-only/anonymous-free guards, HTTPS/timeout validation.
- `backend/app/services/pydantic_ai_assistant_adapter.py` — provider metadata,
  timeout plumbing, explicit quota/transient error mapping.
- `backend/app/services/assistant_errors.py` — `AssistantProviderRateLimited`.
- `backend/app/api/routes/assistant.py` — 429 + `Retry-After` for exhausted quota.
- `backend/tests/test_mfa_lifecycle.py` — user-scoped assertions (WS1).
- `backend/tests/test_test_database_isolation_regression.py` — new (WS1).
- `backend/tests/test_assistant_order_http_lifecycle.py` — new (WS3, WS5).
- `backend/tests/test_assistant_provider_remote.py` — new (WS5).
- `backend/tests/test_ollama_assistant_adapter.py` — expected error text now lists
  the third provider (behaviour intentionally extended, not relaxed).
- `backend/scripts/probe_remote_assistant.py`, `backend/scripts/evaluate_remote_model.py` — new.
- Evidence: `backend-failing22-recheck-20261117.log`,
  `backend-suite-full-20261117-run1…run5.log`,
  `remote-free-provider-and-model-eval-20261117.md`,
  `remote-model-eval-20261117.json` / `.log`,
  `workspace-status-20261117-post-ws5.txt`, and this addendum.

No dependency was added; no billing, card or paid service is involved anywhere.

## 9. Remaining owner actions (precise)

1. **Higher free AI allowance (optional).** The integrated provider works
   keylessly, but its anonymous tier allows one reply per 45 s, which caps
   multi-turn tool conversations. A free account key (GitHub sign-in, no card)
   removes the per-IP throttle: set `SOFRA_ASSISTANT_API_KEY` server-side and
   remove `SOFRA_ASSISTANT_ANONYMOUS_FREE`. No code change and no payment.
2. **Full-corpus model evaluation (needs item 1).** With an unthrottled key, run
   `scripts/evaluate_remote_model.py` across all 80 cases / multi-turn scenarios to
   produce context-retention, clarification and long-conversation metrics — the
   only figures still missing for WS6.
3. **Physical-device voice verification (needs hardware).** On an Android/iOS
   device or booted emulator: grant/deny microphone permission, confirm Arabic and
   English recognition with installed engines, confirm missing-voice fallback,
   confirm a transcript only fills the composer (never auto-sends or creates an
   order), switch language mid-session, and cancel during recognition.
4. **Privacy review of the chosen provider.** Before production traffic, confirm the
   provider's current terms permit this commercial use and that no customer personal
   data is sent beyond what the tool payloads already expose. SOFRA sends only the
   customer's message and public catalog results; no tokens, phone numbers or
   payment data are ever included.
