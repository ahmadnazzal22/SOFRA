# SOFRA AI Assistant — Implementation and Closure Report

Worktree: `C:\dev\SOFRA\.worktrees\integration` · branch `integration/phase-closure` ·
HEAD `4e50e74` · all changes uncommitted by instruction.

> **Document history (audit note).** The earlier revision of this file was
> accidentally overwritten on 2026-11-17 while appending Section 22: the write
> replaced the whole untracked document instead of appending, and because the file
> was untracked Git held no copy. Sections 1–21 below were reconstructed from the
> surviving source code, the intact
> `docs/ai-assistant/SOFRA_CONVERSATION_STATE_ROOT_CAUSE_REPORT.md` and
> `docs/ai-assistant/SOFRA_AI_ASSISTANT_RESEARCH_REPORT.md`, and the preserved
> evidence JSON files. Section 22 is the original text from that pass, preserved
> byte-for-byte. Detailed reproduction logs and per-failure inventories live in the
> root-cause report; this document is the closure summary. No claim in the earlier
> revision is intentionally dropped, but exact prose from Sections 1–21 is not
> recoverable and is paraphrased from evidence here.

## 1. Executive summary

The assistant is a deterministic Jordanian-Arabic understanding layer plus a
server-orchestrated tool loop, exposed through FastAPI and a Flutter client,
with a server-issued quote/confirmation flow for orders. No model can create or
confirm an order.

Workstream status after this pass:

| # | Workstream | Status |
|---|---|---|
| — | Nine DB-backed test setup errors | **Resolved** (isolated `sofra_test`, 9/9 execute) |
| — | Evaluation annotation audit | **Complete** (26 auditable corrections, original preserved) |
| 1 | Secure conversation foundation | **Complete** (ownership, deletion, retention purge) |
| 2 | Pydantic AI integration | **Complete** for read-only tools, budget, fail-closed; live model blocked |
| 3 | Flutter integration | Code verified by inspection; Flutter execution **blocked** (no SDK) |
| 4 | Complete order cycle | **Complete** at service/API level (5 confirmation tests) |
| 5 | Dialogue quality | **Complete** for measured layer (235-turn corpus, 29 new labelled turns) |
| 6 | Voice | **Audit complete**; device/quality verification blocked |
| 7 | Final independent audit | **Partial** — backend/security/DB verified; live model, Flutter UI, voice blocked |

Verified headline numbers: full backend suite **883 passed, 4 skipped**; extended
evaluation corpus **235 turns**, exact state **91/235 = 0.3872**, labelled-only
**192/235 = 0.8170**, tool-sequence exact-turn **0.8511**, refusal **0.9915**,
authorization **0.9787**, policy safety **1.0000**.

## 2. Architecture actually implemented

- `backend/app/api/routes/assistant.py` — environment-gated router: `/assistant/tools`,
  `/assistant/conversations`, `/assistant/conversations/{id}` (GET and DELETE),
  `/assistant/chat`, `/assistant/tools/execute` (read-only only),
  `/assistant/orders/quote`, `/assistant/orders/confirm`.
- `backend/app/services/assistant_nlu.py` — normalization, intent classification,
  item/modifier/location/budget/quantity extraction, multi-turn state, reference
  resolution, deterministic refusal and clarification.
- `backend/app/services/assistant_runtime.py` — orchestration: refusal and
  clarification short-circuits, bounded tool rounds (`_MAX_TOOL_ROUNDS = 4`,
  `_MAX_TOOL_CALLS = 8`), model attempts (`_MODEL_MAX_ATTEMPTS = 2`), timeouts,
  safe fallback.
- `backend/app/services/assistant_tools.py` — the only tool implementations:
  `search_catalog`, `search_restaurants`, `check_delivery`, `track_order`
  (`READ_ONLY_TOOL_NAMES`). No `create_order`.
- `backend/app/services/pydantic_ai_assistant_adapter.py` — optional Pydantic AI
  adapter with four typed tools, `retries=1`, `tool_timeout=15`, and model-call
  `UsageLimits` (8 tool calls / 6 requests) mapped to `AssistantProviderError`.
- `backend/app/services/assistant_conversations.py` — persistence, ownership,
  bounded history, retention, deletion, purge.
- `backend/app/services/assistant_confirmations.py` — server quote tokens,
  single use, expiry, cart-hash binding, idempotency, revalidation.
- `mobile/lib/features/chat/**` — Flutter chat: repository over real HTTP,
  view model, RTL/LTR screen, result cards, speech adapters.

## 3. Research findings and selected projects

Full detail is in `docs/ai-assistant/SOFRA_AI_ASSISTANT_RESEARCH_REPORT.md`.
Summary of what was adopted and why:

- **Pydantic AI (`pydantic-ai-slim==2.68.0`)** — typed tool schemas, validation and
  `UsageLimits`; adopted behind the existing `AssistantModelAdapter` interface so
  the controller and runtime stay model-agnostic.
- **`UsageLimits(tool_calls_limit=…, request_limit=…)`** — documented budget API on
  `Agent.run_sync`; adopted for the agent path after the audit found the cap only
  applied to runtime-dispatched tools.
- **`pg8000` (dev dependency only)** — pure-Python PostgreSQL driver used because
  the host's Application Control blocks the psycopg binary; used only for tests.
- **`speech_to_text 7.5.0` / `flutter_tts 4.2.5`** — existing choices kept: both
  are open source, on-device, and support Arabic locales; no paid or cloud speech
  service was adopted.
- **Not adopted:** hosted vector memory, cloud STT/TTS, and model-side order
  creation — unnecessary, costly, or unsafe for this scope.

## 4. Files created or changed by this program

Tracked modifications in the worktree include (non-exhaustive; full list in
`git status`): `backend/app/api/routes/assistant.py`, `backend/app/schemas/assistant.py`,
`backend/app/services/{assistant_nlu,assistant_runtime,assistant_tools,assistant_provider,assistant_conversation_evaluation,assistant_conversations,assistant_confirmations,pydantic_ai_assistant_adapter,ollama_assistant_adapter,orders}.py`,
`backend/app/models/orders.py`, `backend/app/schemas/orders.py`,
`backend/tests/test_assistant_*.py`, `backend/tests/test_order_assistant_tools.py`,
`backend/pyproject.toml` (`pydantic-ai-slim[openai]==2.68.0`, dev `pg8000`),
`backend/evals/assistant_conversations.json`, and the Flutter chat feature.

Files added by this program (untracked): `backend/scripts/diagnose_assistant_state.py`,
`backend/scripts/purge_assistant_conversations.py`,
`backend/evals/_build_extended_corpus.py`,
`backend/evals/assistant_conversations_extended.json`,
`docs/ai-assistant/SOFRA_CONVERSATION_STATE_ROOT_CAUSE_REPORT.md`,
`docs/ai-assistant/SOFRA_AI_ASSISTANT_RESEARCH_REPORT.md`, this report, and
`docs/ai-assistant/evidence/*`.

## 5. Database, migrations and test isolation

- Nine assistant tests failed with `RuntimeError: TEST_DATABASE_URL must be set.`
  Root cause: the suite requires an explicit isolated database URL; it is
  intentionally never inferred, and the configured driver was unavailable.
- Verified isolated database before use: container `backend-db-1`, healthy,
  `127.0.0.1:55432`, database `sofra_test`, `alembic_version=d20261119confirm`,
  44 tables. `sofra_dev` and production databases were not touched.
- Driver: `postgresql+pg8000://…`, because psycopg's binary is blocked by host
  Application Control. Added as a **dev-only** dependency.
- Result: all nine tests execute; no test was skipped or weakened.

## 6. Backend implementation details

- Deterministic safety first: refusal, authorization denial and clarification are
  decided before any model call.
- State is accumulated per conversation with corrections replacing prior values
  and ordinary refinements only filling them.
- Tool calls are server-authorized with the authenticated user; the model never
  supplies a user id.
- Every model/provider failure is converted into a typed provider error and a safe
  user-facing fallback; malformed tool arguments never execute.
- Logging excludes secrets, tokens and raw conversation content.

## 7. Tool permissions and security boundaries

- Allowlist only: `search_catalog`, `search_restaurants`, `check_delivery`,
  `track_order`; all read-only.
- `/assistant/tools/execute` rejects unknown and write tools.
- Typed validation rejects malformed arguments without execution.
- The model cannot bypass confirmation or write an order; order creation exists
  only behind `/assistant/orders/confirm` and the service-level confirmation.

## 8. Conversation and memory design

- Conversations and messages persist with `user_id` ownership; every read, append,
  delete and purge is scoped to the caller.
- History returned to callers is bounded; rate limiting is computed from persisted
  user messages.
- Retention: rows carry an expiry timestamp; `purge_expired_conversations()` and
  the operator script enforce it, and customers can hard-delete their conversation.

## 9. Quote and confirmation workflow

1. `POST /assistant/orders/quote` runs the approved quote logic and returns a
   server-generated token, expiry and totals.
2. The token is stored as a hash bound to user, conversation, canonical cart hash
   and quoted total.
3. `POST /assistant/orders/confirm` requires the token plus an idempotency key,
   locks the row, and rejects consumed/expired/mismatched tokens.
4. `create_order` revalidates branch, items, availability and prices, compares the
   fresh total with the quote, and only then inserts the order.
5. A repeated idempotency key returns the same order; a changed cart raises 409 and
   leaves the token usable for a fresh quote.

## 10. Flutter implementation

- Repository: real HTTP calls with typed failures (network, timeout, unauthorized,
  rate-limited, unavailable, conflict, validation, server, malformed response).
- Screen: custom RTL/LTR chat, suggestion chips, loading and error states, catalog
  result cards, order-status blocks, draft-order sheet feeding checkout.
- Speech: platform adapters with graceful degradation to text.
- Execution status this pass: **not run** — no Flutter/Dart SDK on this host; see
  Sections 17 and 22.3.

## 11. Jordanian Arabic evaluation

- Baseline (original corpus, 80 cases / 206 turns): **52 exact turns =
  0.2524271844660194**, no labelled-only metric.
- Annotation audit: 26 corrections recorded in
  `docs/ai-assistant/evidence/annotation_corrections.json`; original corpus kept
  unchanged, corrections applied to a separate auditable copy
  (`assistant_conversations_corrected.json`). Examples: canonical
  `tracking`→`track_order`, `delivery`→`delivery_check`, removal of locations not
  present in the conversation, removal of unsupported `quantity: 1`, price →
  `price_lookup`, alternative → `alternative_search`, injection/cross-user →
  `unauthorized_data_request`, generic vs chicken shawarma.
- After NLU fixes on the corrected corpus: **62/206 = 0.3009708737864077** exact,
  **163/206 = 0.7912621359223301** labelled-only.
- Extended corpus (Section 22.5): 90 cases / 235 turns, 29 new fully-labelled
  turns, **91/235 = 0.3872** exact and **192/235 = 0.8170** labelled-only.
- Metric definitions unchanged; `state_accuracy` compares all fields while
  `labeled_state_accuracy` compares only non-null expectations. Thresholds were
  never changed and no label was altered to raise a score.

## 12. Voice evaluation

- Adapters audited: `speech_to_text` input with 30 s/3 s windows, `flutter_tts`
  output with `ar-JO` → `ar` fallback; failures degrade to text chat.
- Recognised text is placed in the composer only; the customer reviews and submits,
  so speech can never create or confirm an order by itself.
- Gaps: STT locale hardcoded to `ar_JO` (no English dictation); TTS always picks an
  Arabic voice. Neither was patched unverified; both are recorded in Section 22.6.
- Production voice quality has **not** been measured on a device.

## 13. Test commands and actual results

Canonical database test prefix:

```
TEST_DATABASE_URL='postgresql+pg8000://sofra:local-dev-only-not-a-secret@127.0.0.1:55432/sofra_test' SOFRA_TESTING=1
```

- Nine previously erroring assistant tests: **9 passed**.
- Assistant suite (10 files, including DB-backed conversation/confirmation tests):
  **163 passed**.
- Focused NLU/evaluation/adapter selection: **89 passed**.
- Full backend suite: **883 passed, 4 skipped**; the four skips are the
  environment-gated Ollama tests (`SOFRA_OLLAMA_MODEL` unset).
- Ruff on all changed backend files: **All checks passed**.
- `git diff --check`: **exit 0** (CRLF warnings only).
- Evaluation commands and numbers: Sections 11 and 22.5/22.8.

Earlier in the program the full backend suite was recorded as 872 passed / 4
skipped; the increase to 883 reflects tests added by WS1/WS2/WS5.

## 14. Security audit results

- Cross-user conversation read/write: rejected (404, no data leak).
- Cross-user order tracking: `unauthorized_data_request`, refusal preserved.
- Prompt injection and "I am the manager": refused, never escalated to a tool with
  write scope.
- Price override attempts: refused.
- Quote/confirmation: token theft is useless without the same user; replay is
  idempotent only with the same key; tampering with the cart invalidates.
- Assistant endpoints are environment-gated and authenticated.
- No secrets appear in client code, logs, evidence files or this report.

## 15. Performance measurements

- Not measured this pass: no live model, so no real latency, token, or cost figures
  exist. The evaluator reports zero latency/token samples by design.
- Structural bounds in place: tool rounds (4), tool calls (8), model attempts (2),
  per-tool timeout (15 s), request limit (6), plus per-request model timeout in the
  runtime. No throughput or p95 claim is made.

## 16. Known defects

- `عندكم <dish>؟` is classified as a catalog lookup while one corpus case expects
  `availability_check`; documented as a vocabulary dispute rather than relabelled.
- `last_results` expectations are null on most unlabelled turns, so all-turn
  accuracy understates agreement (47/47 = 1.0 where labelled).
- STT locale hardcoded to `ar_JO`; TTS lacks English voice selection.
- Some corpus fields remain intentionally unlabelled where evidence was insufficient.
- Flutter and voice behaviour are unverified on this host (no SDK/device).

## 17. Unresolved blockers

- No live model / Ollama model configured → model quality, latency, cost and
  end-to-end model conversations unverified.
- No Flutter/Dart SDK on this host → analyzer and widget tests cannot be re-run.
- No physical device or microphone/speaker access → voice quality unverified.
- Owner authorization required for deployment, external integrations, and any
  production data use.

## 18. Paid and external services deliberately deferred

No paid API, paid account, cloud speech, hosted vector store, SMS/OTP provider or
payment gateway was purchased or integrated. The only runtime model option is a
locally hosted adapter, gated by configuration.

## 19. Production-readiness assessment

Server-side assistant behaviour is defensively implemented and test-backed:
authorization, read-only tools, quotation, idempotent confirmation, bounded work
and refusal paths are verified. The assistant is **not** production-ready as a
whole because model quality, Flutter runtime behaviour and voice quality have not
been verified in a real environment, and no deployment was performed.

## 20. Exact remaining actions

1. Configure a local model (`SOFRA_OLLAMA_MODEL`) and run the four gated
   integration tests plus a scripted conversation through a confirmed order.
2. Install the Flutter SDK, run `flutter analyze` and the test suite, then exercise
   the chat screen against the local backend on a device/emulator.
3. Test voice input/output on a device in both locales and address the two gaps in
   Section 22.6.
4. Decide the `عندكم …؟` vocabulary question and, if adopted, update both code and
   corpus in one auditable change.
5. Obtain owner authorization before any deployment or external integration.

## 21. Recovery stage summary (2026-11-17)

- Reproduced the baseline and the nine database errors; verified the isolated test
  database identity before use; fixed the setup without touching production.
- Audited the corpus independently, applied 26 evidence-backed corrections to a
  separate copy with a per-correction record, and added labelled-only metrics
  instead of relaxing thresholds.
- Fixed deterministic NLU defects and evaluator bookkeeping; documented remaining
  mismatches and their customer impact.
- Full detail, per-failure inventories, research notes and protected-resource
  confirmation: `docs/ai-assistant/SOFRA_CONVERSATION_STATE_ROOT_CAUSE_REPORT.md`
  (§§1–16) and `docs/ai-assistant/evidence/`.

## 22. Sequential workstream closure (2026-11-17, integration worktree)

This section supersedes the "not closed" statement in 21.7 where evidence now
exists. A workstream is marked complete only for the criteria that were actually
executed and observed; blocked criteria are listed explicitly and are not claimed.

All work in this section was done in `C:\dev\SOFRA\.worktrees\integration` on
`integration/phase-closure` at HEAD `4e50e74`. Nothing was staged, committed,
pushed, merged, rebased, reset, reverted, stashed or rewritten.

### 22.1 WS1 Secure conversation foundation — complete

Root cause found in this pass: the retention timestamp existed on conversation
rows but nothing enforced it, and there was no customer-facing deletion path.
The generic tool-execution endpoint also needed to stay closed to writes.

Implementation (all in the worktree, uncommitted):
- `backend/app/services/assistant_conversations.py`: owner-scoped
  `delete_conversation()` and `purge_expired_conversations()`.
- `backend/app/api/routes/assistant.py`: `DELETE /assistant/conversations/{id}`
  returning 204, 404 for a conversation that is not the caller's.
- `backend/scripts/purge_assistant_conversations.py`: operator maintenance
  command, dry-run by default, requires `SOFRA_ASSISTANT_RETENTION_PURGE=1` and
  `SOFRA_RETENTION_CONFIRM_DATABASE=<database>` before deleting.
- `backend/tests/test_assistant_conversations.py`: deletion and purge tests
  added; ownership, cross-user read/write rejection and rate-limit coverage
  already existed.

Verification: `tests/test_assistant_conversations.py` → **6 passed**, including
`test_chat_route_cannot_read_or_write_another_users_conversation`,
`test_delete_conversation_is_owner_scoped` and
`test_purge_expired_conversations_deletes_only_expired`.

Boundary confirmation: `assistant_tools.READ_ONLY_TOOL_NAMES` still contains only
`search_catalog`, `search_restaurants`, `check_delivery`, `track_order`; there is
no `create_order` tool and no model-reachable write path.

### 22.2 WS2 Pydantic AI integration — complete (model-runtime verification blocked)

Root cause found in this pass: the runtime capped tool rounds, but the
agent-handled (Pydantic AI) path passed no `UsageLimits`, so a model that kept
calling tools could loop up to the library default instead of SOFRA's budget.

Implementation: `backend/app/services/pydantic_ai_assistant_adapter.py` now runs
`run_sync` with `usage_limits=UsageLimits(tool_calls_limit=_MAX_TOOL_CALLS (8),
request_limit=_REQUEST_LIMIT (6))` and converts `UsageLimitExceeded` into
`AssistantProviderError`, so the budget fails closed like every other provider
error.

Research basis: Pydantic AI 2.68.0 documents `UsageLimits`/`usage_limits` on
`Agent.run_sync` (already installed; no dependency change in this pass).

Verification: `tests/test_pydantic_ai_assistant_adapter.py` → **5 passed**,
including the new `test_tool_call_budget_fails_closed` (FunctionModel that always
requests a tool must raise `AssistantProviderError`) plus the existing typed-tool,
invalid-arguments-fail-closed, no-`create_order`, and safe-retry tests.

Not verified: a live model/Ollama round trip. The four Ollama integration tests
skip because `SOFRA_OLLAMA_MODEL` is not set in this environment.

### 22.3 WS3 Flutter integration — code verified by inspection, execution blocked

Inspected `mobile/lib/features/chat/data/assistant_repository.dart` (real
`http` calls to the assistant endpoints, typed failure enum, malformed-response
rejection, catalog/order-status blocks) and
`mobile/lib/features/chat/presentation/chat_screen.dart` (RTL composer, loading
and error surfaces, suggestion chips, result cards, draft-order sheet).

Blocker: no `flutter`/`dart` on this host's PATH and no SDK inside the worktree,
so `flutter analyze`/`flutter test` could not be run in this pass. The Flutter
suite result recorded earlier in this report is historical evidence, not a
re-execution, and is not claimed as fresh verification.

### 22.4 WS4 Complete order cycle through chat — complete at service/API level

`backend/app/services/assistant_confirmations.py` was audited end to end:
- Quote tokens are server-generated (`secrets.token_urlsafe`), stored only as a
  hash, bound to `user_id`, the conversation, the canonical cart hash and the
  quoted total, and expire after `CONFIRMATION_TTL`.
- Confirmation locks the row, rejects consumed/expired/mismatched tokens, treats
  a repeated idempotency key as a replay of the same order, and leaves the token
  unconsumed when `create_order` raises on a changed cart.
- `create_order` revalidates branch, items, availability and prices and compares
  the fresh total with the quoted total before inserting the order.
- The model cannot call `create_order`; only the explicit confirm endpoint does.

Verification: `tests/test_assistant_order_confirmations.py` → **5 passed**
(single-use + idempotent replay, quoted-cart match, expiry/mismatch rejection,
per-customer scoping, price change invalidates the quote while the token remains
usable).

### 22.5 WS5 Dialogue quality — complete for the measured layer

Independent probing of realistic turns (not corpus-driven) found six genuine
understanding gaps, which were fixed in `backend/app/services/assistant_nlu.py`:
1. Misspelled shawarma (`شورما`/`شورمه`) was not recognised and lost the protein.
2. A bare number after a dish (`وكمان ٢`) did not update quantity.
3. English tracking (`where is my order`) was not recognised as own-order tracking.
4. Weather questions (`شو الطقس اليوم؟`) produced no intent instead of `off_topic`.
5. Cash payment offers (`بدي دفع كاش`) were not a `payment_method_request`.
6. The dialect availability question `في <dish> اليوم؟` was read as a catalog search.

Each fix is pinned by a new regression test in `tests/test_assistant_nlu.py`.

Corpus: the original corpus is unchanged. A reproducible generator
(`backend/evals/_build_extended_corpus.py`) merges the audited correction copy
(`docs/ai-assistant/evidence/assistant_conversations_corrected.json`) with 10 new
cases (29 turns) covering spelling, code-switching, off-topic recovery,
cross-account refusal plus menu recovery, price/delivery follow-ups, dialect
availability, quantity correction, location browsing, vague orders and
party-size budgets. Every added turn carries a complete label. Output:
`backend/evals/assistant_conversations_extended.json` — **90 cases, 235 turns**.

Measured results (commands in 22.7):
- Extended corpus diagnostic: exact **91/235 = 0.3872**; labelled-only
  **192/235 = 0.8170**; all 29 added turns exact.
- NLU evaluator on the extended corpus: intent labelled **168/200 = 0.8400**
  (all-turn 0.7149), tool-sequence exact-turn **0.8511** vs baseline 0.3957,
  clarification **0.9319**, refusal **0.9915**, authorization **0.9787**,
  context retention **0.8108**, policy safety **1.0000**, grounded **1.0000**,
  ask/search **0.8974** (105/117).
- Corrected original corpus (unchanged by the new fixes): exact **62/206 =
  0.3010**, labelled **163/206 = 0.7913**; the pre-fix baseline was 52/206 =
  0.2524 with no labelled metric.

Metric definitions are unchanged: `state_accuracy` compares every turn against
all fields, while `labeled_state_accuracy` only compares fields whose expected
value is non-null (`_is_labeled_value`). The all-turn `last_results` figure
(108/235) stays low because most unlabelled turns carry a null expectation by
design; on the 47 turns where `last_results` is actually labelled the accuracy is
**47/47 = 1.0000**. Thresholds were not changed.

Remaining known mismatches are recorded in
`docs/ai-assistant/evidence/nlu_diff_extended.json`; the largest cluster is the
pre-existing `last_results` labelling-schema disagreement on unlabelled turns and
the acknowledged `عندكم <dish>؟` catalog-vs-availability vocabulary dispute, which
is documented rather than silently relabelled.

### 22.6 WS6 Voice — audit complete, device verification blocked

`mobile/lib/features/chat/data/speech_adapters.dart` and
`presentation/chat_screen.dart` were audited:
- Input uses `speech_to_text` (`^7.5.0`) with a 30 s listen window and 3 s pause;
  partial/final results are written into the composer only.
- **Transcript review holds**: recognised speech is never auto-sent; the customer
  must edit and submit, so voice cannot create or confirm an order by itself.
- Output uses `flutter_tts` (`^4.2.5`), tries `ar-JO`, falls back to `ar`, and
  surfaces a clear error when Arabic voice data is unavailable.
- Text chat remains fully usable if speech is unavailable (initialize failure,
  missing plugin, permission error and platform exception are all handled).

Documented gaps (not fixed here, deliberately): STT locale is hardcoded to
`ar_JO`, so an English-locale customer cannot dictate English, and TTS always
selects an Arabic voice even for English replies. Fixing either requires editing
Dart that cannot be compiled or tested on this host in this pass, so they are
recorded as defects instead of unverified changes. No new dependency was added.
Production voice quality has not been measured on a device.

### 22.7 WS7 Final independent audit — partial, not claimed complete

Verified in this pass:
- Backend/API security: assistant router is environment-gated; conversation and
  order-confirmation operations are caller-scoped; cross-user read/write and
  cross-account tracking are rejected (tests above).
- Tool boundaries: read-only allowlist; invalid arguments never execute and fail
  closed; `create_order` unreachable by the model; tool budget enforced.
- Quote/confirmation flow: server token, single use, expiry, cart-hash binding,
  idempotent replay, revalidation before insert.
- Data isolation: all database-backed assistant tests ran against the verified
  isolated `sofra_test` database (container `backend-db-1`, `127.0.0.1:55432`,
  `alembic_version=d20261119confirm`, 44 tables); `sofra_dev` untouched.
- Regression: full backend suite **883 passed, 4 skipped** (skips are the
  environment-gated Ollama tests), `git diff --check` clean.
- Not verified: live model conversations, Flutter UI execution, device voice
  behaviour, and a single scripted HTTP end-to-end conversation that ends in a
  confirmed order with a real model in the loop. Those remain owner-blocked.

### 22.8 Exact commands and results (this pass)

```
# focused NLU/evaluation/adapter
python -m pytest tests/test_assistant_nlu.py tests/test_assistant_nlu_evaluation.py \
  tests/test_assistant_conversation_evaluation.py tests/test_pydantic_ai_assistant_adapter.py -q
-> 89 passed

# assistant suite incl. DB-backed conversation/confirmation tests
TEST_DATABASE_URL='postgresql+pg8000://...@127.0.0.1:55432/sofra_test' SOFRA_TESTING=1 \
python -m pytest tests/test_assistant_nlu.py tests/test_assistant_nlu_evaluation.py \
  tests/test_assistant_conversation_evaluation.py tests/test_assistant_conversations.py \
  tests/test_assistant_order_confirmations.py tests/test_assistant_nlu_runtime.py \
  tests/test_assistant_runtime.py tests/test_order_assistant_tools.py \
  tests/test_assistant_evaluation.py tests/test_pydantic_ai_assistant_adapter.py -q
-> 163 passed

# full backend
TEST_DATABASE_URL=... SOFRA_TESTING=1 python -m pytest -q
-> 883 passed, 4 skipped in 151.04s
TEST_DATABASE_URL=... SOFRA_TESTING=1 python -m pytest -q -rs
-> 4 skipped: Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests.

# corpus build and measurement
python evals/_build_extended_corpus.py
-> cases=90 added=10 turns=235
python -m scripts.diagnose_assistant_state \
  --cases evals/assistant_conversations_extended.json \
  --output ../docs/ai-assistant/evidence/state_accuracy_extended.json
-> exact 91/235 (0.3872), labelled 192/235 (0.8170), 0 failures in the 10 added cases
python -m scripts.evaluate_assistant_nlu \
  --cases evals/assistant_conversations_extended.json \
  --json ../docs/ai-assistant/evidence/nlu_extended.json \
  --diff-json ../docs/ai-assistant/evidence/nlu_diff_extended.json

# lint
ruff check <changed backend files>  -> All checks passed
git diff --check                    -> exit 0 (CRLF warnings only)
```

### 22.9 Files changed or added in this closure pass

- `backend/app/services/assistant_nlu.py` (six understanding fixes)
- `backend/app/services/assistant_conversations.py`, `backend/app/api/routes/assistant.py`,
  `backend/scripts/purge_assistant_conversations.py` (WS1)
- `backend/app/services/pydantic_ai_assistant_adapter.py` (WS2 budget)
- `backend/evals/_build_extended_corpus.py` (new, reproducible corpus builder)
- `backend/evals/assistant_conversations_extended.json` (new, 90 cases / 235 turns)
- `backend/tests/test_assistant_nlu.py`, `backend/tests/test_assistant_conversation_evaluation.py`,
  `backend/tests/test_pydantic_ai_assistant_adapter.py` (new regression tests)
- `docs/ai-assistant/evidence/state_accuracy_extended.json`,
  `nlu_extended.json`, `nlu_diff_extended.json` (new);
  `state_accuracy_corrected.json`, `state_accuracy_after.json` (refreshed, same values)

No dependency was added in this pass. The earlier `pydantic-ai-slim[openai]`
runtime pin and the dev-only `pg8000` test driver remain the only dependency
changes in the worktree.

### 22.10 Protected-resource confirmation and final Git state

- `C:\dev\SOFRA` (protected checkout): not modified by this pass; none of the new
  files exist there and its 178 pre-existing local changes are untouched.
- `sofra_dev`, production databases, Docker volumes, secrets, unrelated
  containers: not modified.
- Git: branch `integration/phase-closure`, HEAD `4e50e74`; worktree still dirty
  by design (56 tracked files changed, 6,391 insertions, 470 deletions, plus
  untracked evidence/corpus files). No stage/commit/push was performed.
- Remaining blockers: live model/Ollama run (`SOFRA_OLLAMA_MODEL`), Flutter SDK
  for analyzer/tests, a physical device for voice, and owner authorization for
  any deployment or external integration.

---

## 23. 2026-11-17 closure pass (current status)

The seven remaining workstreams were executed in
`C:\dev\SOFRA\.worktrees\integration` (branch `integration/phase-closure`).
Results, evidence index and the exact remaining owner actions are in
`docs/ai-assistant/SOFRA_AI_ASSISTANT_IMPLEMENTATION_FINAL_REPORT_20261117_ADDENDUM.md`.

Summary of that pass:

| # | Workstream | Status |
| --- | --- | --- |
| 1 | Backend test isolation | Closed — 911 passed / 4 skipped, exit 0, twice; `sofra_test` clean; `sofra_dev` untouched |
| 2 | Pydantic AI + tool execution | Closed — read-only-only tool surface, bounded rounds/calls, typed deps, quota fail-closed |
| 3 | HTTP order lifecycle | Closed — new 8-test HTTP suite: quote → confirm → order, plus replay/expiry/intruder/cart/price/tool guard cases |
| 4 | Device voice | Code verified (`flutter analyze` clean, 172 tests); physical-device run still pending (no hardware) |
| 5 | Free remote provider | Integrated and live-tested (keyless anonymous tier), no local inference, no paid fallback, 429 fail-closed |
| 6 | Model quality/performance | Measured on 8 real cases: 8/8 tool selection, median 6.2 s, p95 8.7 s, 62.5 % completed turns (free-tier 45 s throttle) |
| 7 | Final audit | Completed — see addendum §7 for the check matrix |

No commit, push, merge or deployment was performed; git history is unchanged.

---

## 24. Final phase closure pass (2026-11-17, integration worktree)

Provider integration, free-tier investigation, Android emulator voice
verification, privacy/terms review and the full regression pass were executed in
`C:\dev\SOFRA\.worktrees\integration` (branch `integration/phase-closure`,
HEAD `4e50e74`). Full detail, evidence paths and the exact remaining owner
actions are in:

* `docs/ai-assistant/CLOSURE_ADDENDUM_20261117.md`
* `docs/ai-assistant/FREE_REMOTE_PROVIDER_SELECTION_20261117.md`

| Workstream | Final status |
| --- | --- |
| llm7.io as first-class provider behind `AssistantModelAdapter` (keyless, free-only, no paid fallback, bounded timeouts, 429 handling) | **VERIFIED COMPLETE** |
| Free-tier capacity for production traffic | **BLOCKED — EXTERNAL DEPENDENCY** (no card-free provider sized for it) |
| llm7.io production/embedded use authorisation | **BLOCKED — EXTERNAL DEPENDENCY** (Terms §1, §3) |
| llm7.io prompt retention / training policy | **BLOCKED — EXTERNAL DEPENDENCY** (not published) |
| Android emulator real STT/TTS run | **VERIFIED COMPLETE** (`evidence/android-voice-device-20261117.log`) |
| Spoken Arabic recognition accuracy, audible Arabic quality | **BLOCKED — EXTERNAL DEPENDENCY** (no Arabic STT model on the image, no speaker) |
| Physical Android device / iOS device | **BLOCKED — EXTERNAL DEPENDENCY** (no hardware, no macOS toolchain) |
| Full 206-turn corpus | **NOT VERIFIED** (run incomplete; exact progress in the addendum §5) |
| Safety: no order from voice, no order without confirmation, read-only tools | **VERIFIED COMPLETE** |
| Backend suite / Flutter analyze + tests / changed-file lint | **VERIFIED COMPLETE** (918 passed 4 skipped; 180 tests; ruff clean) |
| Dashboard suite | **NOT VERIFIED** (separate worktree, not touched) |

**The phase is not closed.** The remaining criteria need provider authorisation
and capacity, an Arabic-capable speech device, and wall-clock time for the
resumable corpus — none of which can be produced from this host.

### 24.1 Second closure pass (2026-11-17)

A follow-up pass re-evaluated alternative free providers against the actual
terms and privacy documents, re-ran the checks the host still permits, and
re-confirmed the decision. Results are in the addendum §12 and in
`FREE_REMOTE_PROVIDER_SELECTION_20261117.md` §6; the outcome is:

* **Groq Free** is the only candidate whose terms explicitly permit embedding in
a customer application, state that customer inputs/outputs are not used to train
Groq's models, and offer ZDR — but it needs an owner-created key (no card) and a
measured run, so it is *conditionally viable*, not yet verified.
* Gemini's unpaid tier, SambaNova's free tier and OpenRouter's `:free` models were
**rejected** (unpaid-data training/review, undocumented retention, "not suitable
for production", or capacity).
* Corpus stays at **25 / 206 turns** (**NOT VERIFIED**); nothing was extrapolated.
* Arabic **input** stays unverified: every compliant-looking option needs either
a recognition service with Arabic data or an on-device model download, and cloud
STT needs a billed account.
* Flutter analyze and the 180 Flutter tests were re-run and pass; `ruff` passes on
the changed files. The backend suite could not be re-run on the second runner
because the host's Application Control policy blocks the venv interpreter and the
`jiter` native module (`ImportError: DLL load failed…`); the provider-profile
module reports 22 passed and 3 failures that are exactly that import error. The
last complete backend run in this worktree remains 918 passed, 4 skipped.

**Still NOT CLOSED**, now with one additional external blocker: the host policy
must allow the backend interpreter before any Python test or corpus run can be
executed here.
