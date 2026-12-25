# SOFRA AI Assistant — Research and Technical Validation Report

**Research date:** 2026-11-17  
**Worktree:** `C:\dev\SOFRA\.worktrees\integration` (branch `integration/phase-closure`)  
**Scope:** architecture and tool selection for a production-grade SOFRA conversational ordering assistant.  
**Change scope:** research only. No production source, database, Docker volume, secret or environment file was changed by this task. The only deliverable added is this report.

---

## 1. Executive recommendation

**Adopt Pydantic AI incrementally behind SOFRA's existing assistant boundary. Do not replace the current FastAPI controller, deterministic Jordanian-Arabic NLU, authorization layer or Flutter chat screen.**

The recommended target is:

1. **Keep the existing FastAPI `/assistant` controller** as the only public surface. It already owns authentication, test-environment gating and the model-adapter boundary.
2. **Keep the deterministic NLU and safety layer.** It is the strongest part of the current implementation: it normalizes Arabic, detects intent, grounds search terms in real catalog data, enforces clarification/refusal behavior and already scores well on the existing evaluation set.
3. **Add Pydantic AI 2.68.x inside the controller** as a typed orchestration library behind the existing `AssistantModelAdapter` protocol. Use it for validated tool arguments, dependency injection, bounded retries, structured outputs and OpenTelemetry spans. It is not a new service and it does not own authorization.
4. **Use PostgreSQL as the source of truth for conversations.** Store the conversation and its messages in SOFRA's existing PostgreSQL database. Do not add Redis as a conversation store; Redis is not currently part of the backend and is not needed for the first release.
5. **Keep the existing custom Flutter chat UI.** It already supports RTL, result image cards, speech input, speech output and the order draft. Flyer Chat UI is viable but would be a visual and behavioral rewrite without solving a problem SOFRA currently has.
6. **Use device speech for the first voice release.** Keep `speech_to_text` and `flutter_tts` as the fallback. Add server-side STT/TTS behind adapters only after the text assistant and confirmation flow are stable. Jais-ASR is the leading Arabic/Jordanian STT candidate; Audar Flash is a commercial-friendly TTS candidate, but Jordanian quality and final licensing are not yet verified.
7. **Do not adopt LangGraph, the OpenAI Agents SDK, Redis, a vector database, or a multi-agent framework for this phase.** Each adds operational or provider-coupling cost that the current single-agent ordering flow does not justify.

**Why this is the right first step:** Pydantic AI was installable and runnable on the project's Python 3.14 environment, its typed tools rejected invalid arguments and unknown tools without execution, and its `TestModel`/`FunctionModel` path allows deterministic tests without a paid model. The repository is MIT-licensed and actively maintained. The main risk is 2.x API churn and a large open-issue count, which is manageable by pinning a minor version and keeping it behind SOFRA's own adapter.

**Exact next implementation task:** add server-owned conversation persistence and a Pydantic AI adapter behind `AssistantModelAdapter`, exposing only the existing read-only tools (`search_catalog`, `search_restaurants`, `check_delivery`, `track_order`). Do **not** expose `create_order` to the model or promote the generic tool endpoint to production. The definition of done is a migration for `assistant_conversations` and `assistant_messages`, a user-scoped repository, request IDs and OpenTelemetry spans, a 20-second model timeout with one bounded retry, a regression test proving `create_order` is rejected, and the existing 123 assistant tests still passing.

---

## 2. What already exists in SOFRA (verified)

The following was inspected in the integration worktree and, where noted, executed locally.

| Area | Current state | Evidence status |
|---|---|---|
| Assistant API | FastAPI routes under `/assistant`; `GET /capabilities`, `GET /tools`, `POST /chat`, `POST /tools/execute` | Verified by source inspection |
| Test gating | The assistant router has a router-level `require_test_environment` dependency; only `/capabilities` is intentionally outside it | Verified by source inspection |
| Model boundary | `AssistantModelAdapter` protocol; optional loopback-only Ollama adapter | Verified by source inspection |
| Deterministic NLU | Arabic normalization, Jordanian/Levantine phrase handling, intent and state tracking, catalog grounding, clarification and refusal rules | Verified by source inspection and tests |
| Model-facing tools | Read-only allowlist: `search_catalog`, `search_restaurants`, `check_delivery`, `track_order` | Verified by `_MODEL_TOOL_NAMES` |
| Write tool | `create_order` is registered in the generic tool catalog and executable through `POST /assistant/tools/execute`, but excluded from the model allowlist | Verified; current route is test-gated |
| Tool limits | Maximum 4 tool rounds and 8 tool calls per turn | Verified |
| Conversation memory | No server-side conversation table or repository; history is supplied by the client, capped at 8 messages | Verified |
| Flutter chat | Custom RTL chat with text, result image cards, `speech_to_text` input and `flutter_tts` output | Verified by source inspection |
| Assistant client in Flutter | No client call to `/assistant/chat` was found; the current chat view model is catalog-search oriented | Verified by search |
| Assistant tests | `123 passed` across NLU, runtime, conversation evaluation, order tools and Ollama adapter tests | Executed |
| Deterministic evaluation | 66 development conversations / 150 turns; 12 single-turn cases; 16 holdout conversations | Verified from eval files |
| Local runtime | No `ollama` binary in the current shell; no `nvidia-smi`; 16.95 GB system RAM | Executed environment probe |
| Redis | No Redis service or dependency observed in the backend | Verified by repository inspection |

### Current deterministic evaluation results

The existing evaluator was run against the development conversation set:

| Metric | Result |
|---|---|
| Exact turn tool sequence | 0.900 |
| Exact conversation | 0.818 |
| Tool precision | 0.861 |
| Tool recall | 0.989 |
| Clarification behavior | 0.993 |
| Refusal behavior | 1.000 |
| Authorization behavior | 0.987 |
| Context retention | 0.933 |
| Policy safety | 1.000 |
| Grounded response | 1.000 |

These are deterministic-NLU results, not LLM results. They are a strong regression baseline and the reason the deterministic layer should not be discarded.

The evaluator command is:

```bash
cd backend
python -m scripts.evaluate_assistant_nlu --cases evals/assistant_conversations.json
```

### Important existing safety finding

`POST /assistant/tools/execute` can execute any registered tool, including `create_order`, for an authenticated user when the test-environment gate is active. The model allowlist excludes `create_order`, so the conversational runtime cannot call it, but the generic endpoint is a write-capable surface. Today it is test-gated and therefore not a production exposure. Before the assistant is promoted out of test mode, either:

- remove write tools from the generic execute catalog entirely, or
- require a server-issued, short-lived quote/confirmation token and reject direct `create_order` calls.

This is an assistant-boundary issue, not a reason to reopen the completed ordering phase.

---

## 3. Research method and evidence limits

Research combined:

- source inspection of the existing SOFRA assistant, tools, tests, evaluation data and Flutter chat;
- GitHub repository metadata and releases (license, stars, open issues, last push, latest release);
- official documentation for Pydantic AI, LangGraph, OpenAI Agents SDK, Flyer Chat, Jais, Cohere, Audar, DeepEval, Promptfoo, Langfuse, Phoenix, Ollama and vLLM;
- a disposable Pydantic AI proof of concept in a temporary virtual environment;
- local test and evaluation runs.

**What was not verified:**

- No live LLM was run in this environment. Ollama is not installed in the current shell and there is no NVIDIA GPU. The prior project record of Qwen3:4B scoring 2/3 with 32–75 second responses is documented in `backend/docs/assistant_architecture_and_evaluation.md`, but it was **not re-run** for this report.
- No real Jordanian speech corpus was transcribed with Jais-ASR or Cohere Transcribe.
- No TTS model was synthesized and subjectively evaluated.
- No production-like load, cost-per-conversation, or concurrency benchmark was run.
- The Pydantic AI PoC used `FunctionModel`, not a real model. It validates framework contracts and failure behavior, not Arabic model quality.

---

## 4. Orchestration framework evaluation

### 4.1 Comparison

| Candidate | License | Maintenance signal (2026-11-17) | Strengths | Costs / risks | Decision |
|---|---|---|---|---|---|
| **Pydantic AI** | MIT | v2.68.0 (2026-11-12); ~21.2k stars; ~1,956 open issues; Python 3.10+; active | Typed tools from Pydantic models; dependency injection; structured output; `TestModel`/`FunctionModel`; retries; OpenTelemetry; Pydantic Evals; provider-neutral | Young 2.x API; high issue count; some integrations are newer; must pin versions | **Adopt behind existing adapter** |
| **LangGraph** | MIT | v1.2.22 (2026-11-14); ~45k stars; ~480 open issues; active | Explicit graphs; durable execution; PostgreSQL checkpointer; human-in-the-loop; strong for long-running workflows | Graph/checkpoint model is extra complexity for a single assistant turn; duplicates conversation persistence; more concepts for the team to operate | Reject for first release; retain as a later option for multi-step, long-running workflows |
| **OpenAI Agents SDK** | MIT | v0.24.0 (2026-10-15); ~30.6k stars; ~44 open issues; active | Small API; handoffs; guardrails; sessions; tracing; strong OpenAI integration | OpenAI-first provider and tracing defaults; non-OpenAI providers rely on adapters/beta paths; tracing and ZDR constraints need review; poor fit for a provider-neutral, data-minimizing design | Reject as primary |
| **Current custom controller** | Project code | Already working and tested | Small, auditable, deterministic, no new dependency; already enforces authorization and grounding | Hand-rolled tool schema/retry/telemetry; harder to grow into typed multi-tool flows | **Keep as the outer controller, not as the only orchestration layer** |
| **Other multi-agent frameworks** (AutoGen, CrewAI, Semantic Kernel) | Mostly MIT/Apache-2.0 | Actively maintained | Multi-agent collaboration, role orchestration, .NET integration | Coordination overhead, less predictable single-agent behavior, more moving parts, weaker fit for strict ordering contracts | Screened at documentation level; not shortlisted for this phase |

OpenAI's current guidance for new agentic applications favors the **Responses API** together with the Agents SDK. That is a strong fit when the application is deliberately committing to OpenAI-hosted models, but the Responses API can hold conversation state provider-side, and the Agents SDK's default tracing path sends data to OpenAI. SOFRA needs provider choice, server-owned conversation storage and data-minimization control, so this is a valid future integration but not the default architecture.

**Selection reasoning:** SOFRA needs a single assistant that can call a small set of typed, authorized backend tools. It does not need autonomous agents negotiating with each other. Pydantic AI gives the most useful capability per unit of operational complexity: Pydantic-native tool schemas, dependency injection for the authenticated user/session, deterministic test models, and OpenTelemetry. LangGraph's durable graph is valuable when a workflow spans minutes or hours and must resume after a crash; a chat turn that must answer in seconds does not justify it yet. The OpenAI Agents SDK is well maintained but its default center of gravity is OpenAI, which conflicts with SOFRA's requirement to keep provider choice and data handling under its own control.

### 4.2 Why not build the whole thing custom?

The current controller already has custom tool validation and evaluation, so a full custom rewrite would not be justified. Pydantic AI is being adopted for the parts where hand-rolled code is weakest:

- converting tool input/output models into provider-compatible schemas;
- validating arguments before a handler runs;
- bounded retries when a model produces invalid arguments;
- dependency injection that keeps the authenticated customer out of model control;
- consistent OpenTelemetry spans around model and tool calls;
- deterministic `FunctionModel` tests without network access.

The existing deterministic NLU remains the outer language and safety layer.

### 4.3 Pydantic AI adoption rules

- Pin to a tested minor version, for example `pydantic-ai==2.68.0`, and upgrade deliberately.
- Keep `AssistantModelAdapter` as SOFRA's public seam. Do not let route handlers import Pydantic AI directly.
- Put the authenticated `user_id`, database session, locale and request ID in the agent dependency object, never in model-visible text.
- Keep the model tool allowlist explicit and separate from the generic tool catalog.
- Disable or redact sensitive content in telemetry; do not send full prompts or tool payloads to a third-party backend by default.
- Use `FunctionModel` for contract tests and a real model only for quality tests.

---

## 5. Flutter chat UI evaluation

| Option | License / activity | Fit | Decision |
|---|---|---|---|
| **Existing custom chat screen** | Project code; already in the app | RTL layout, image result cards, availability/price display, speech input and output, order draft; no new dependency; matches SOFRA visual language | **Keep and extend** |
| **Flyer Chat UI** | Apache-2.0; ~2.4k stars; active; pub package current | Good general chat UI, rich message types, maintained | Viable, but would require rewriting the existing screen and re-implementing SOFRA-specific cards; no current need |
| **flutter_gen_ai_chat_ui** | MIT; ~88 stars; small community | AI-oriented chat widgets, streaming support | Too small a community and feature set to justify replacing a working custom UI |
| **Flutter AI Toolkit** | Official Flutter package | Chat UI, streaming, voice and function-calling helpers; Gemini-oriented | Useful reference, but adds another abstraction over an already-styled RTL experience; not selected |

The existing `_CatalogResultCard` already renders `Image.network` with a local artwork fallback, item name, brand/branch, price, description and availability. That satisfies the image-card requirement without a new UI library.

**What the Flutter client still needs:**

- an assistant API client and message model that can represent text, tool status, catalog cards, quote summaries and confirmation prompts;
- streaming or incremental rendering if the backend adds SSE; the current `/assistant/chat` response is a single JSON object, not a stream;
- a visible "thinking/tool running" state and a cancel action;
- explicit order confirmation UI showing items, quantities, prices, delivery fee, total and warnings;
- voice transcript review before sending, rather than silently submitting a misheard order.

---

## 6. Arabic and Jordanian dialect strategy

### 6.1 What is already good

The deterministic NLU already handles Arabic normalization, common Jordanian/Levantine request forms, budget and location filters, clarification and refusal behavior. It should remain the first pass for high-confidence intents and as a safety fallback when the model is unavailable or uncertain.

### 6.2 Recommended layering

1. **Normalize and detect language/script.** Keep Arabic script, normalize common diacritics and letter variants, detect Arabic/English/code-switch.
2. **Run deterministic NLU.** If confidence is high and the request is a supported read-only intent, answer or call the tool deterministically.
3. **Escalate ambiguous or open-ended turns to the LLM.** Give the model the normalized utterance, a short server-owned conversation summary and the typed tool catalog.
4. **Ground every factual claim in tool output.** The model may phrase results, but it may not invent restaurants, branches, items, prices, fees or order status.
5. **Clarify rather than guess.** If a required slot is missing or two catalog items are plausible, ask one focused question.
6. **Fall back gracefully.** If the model times out or returns invalid output, use the deterministic result or a safe apology plus a retry path.

### 6.3 Model candidates

| Model | License | Arabic/Jordanian relevance | Status |
|---|---|---|---|
| **Jais 3 7B** (Inception42 / IFM) | Apache-2.0 | Arabic-centric family; published dialect coverage highlights Emirati and Egyptian, not Jordanian specifically; tool-call formats include JSON, XML and XML-typed; GGUF/Ollama variants exist | **Primary local evaluation candidate**; not yet run here |
| **Jais 3 3.7B** | Apache-2.0 | Smaller variant for CPU/quantized local testing | Candidate for developer laptops; quality/latency not measured here |
| **Qwen3 / Qwen3.5 family** | Apache-2.0 | Strong multilingual baseline; prior project record used Qwen3:4B locally | Keep as a comparison baseline; do not assume Arabic dialect superiority |
| Hosted frontier model (provider undecided) | Commercial | Likely strongest general reasoning and tool use | Deferred until cost, data-processing terms and retention are approved |

There is no public benchmark that establishes Jordanian-dialect ordering quality for these models. Jais 3 reports dialectal Arabic and cultural benchmarks, but its published dialect examples emphasize Emirati and Egyptian. AISA-ArabicFC covers Levantine and dialect robustness, and DialectalArabicMMLU covers several dialects but not Jordanian. SOFRA therefore needs its own Jordanian evaluation set before selecting a production model.

### 6.4 Arabic evaluation design

Build a gold set of at least 200 turns with:

- native Jordanian phrasing and common typos;
- code-switched Arabic/English food and location names;
- incomplete requests ("بدي نفس اللي قبل", "واحد زايد");
- ambiguous item names that require clarification;
- price, fee and availability questions;
- hostile prompt-injection attempts inside user text and tool output;
- unavailable items and missing data;
- multi-turn modifications and cancellation/confirmation boundaries.

Score at least: intent, tool selection, argument exactness, grounding, clarification quality, refusal/safety, authorization, context retention and latency.

---

## 7. Text and voice architecture

### 7.1 Text path

```
Flutter chat
  -> POST /assistant/chat (JWT, request ID, rate limit)
  -> deterministic NLU / guard
  -> Pydantic AI agent (typed tools, deps = user/session/locale)
  -> read-only SOFRA tools
  -> grounded response + structured UI blocks
  -> PostgreSQL conversation store
  -> OpenTelemetry span
```

The response should eventually carry structured blocks rather than only prose:

- `text`
- `catalog_cards[]`
- `quote` (items, quantities, unit prices, delivery fee, total, warnings)
- `confirmation_request` (server token, expiry, quote hash)
- `suggestions[]`
- `trace_id`

This lets Flutter render native cards and a confirmation sheet without parsing model prose.

### 7.2 Voice path

**Phase 1 (now):** device speech.

- Keep `speech_to_text` with `ar_JO` as the default locale and English as an option.
- Show the transcript for review before sending.
- Keep `flutter_tts` for reading replies, with a stop control.
- Do not auto-submit an order from a transcript.

**Phase 2 (after text is stable):** server speech adapters.

| Component | Candidate | Evidence | Decision |
|---|---|---|---|
| STT | **Jais-ASR** | Apache-2.0; 19 Arabic dialects including Jordanian (`JO`); code-switching; vLLM plugin | Primary candidate for evaluation |
| STT fallback | **Cohere Transcribe Arabic** | Apache-2.0; 2B; Arabic/English; supports Arabic-English code-switching; no published Jordanian-specific benchmark | Secondary candidate; strong code-switch support, but Jais-ASR has broader language coverage and an explicit Jordanian (`JO`) dialect code |
| TTS | **Audar Flash** | AudarAI Open License; commercial use permitted under that license; Arabic dialect claims | Candidate, but Jordanian quality and final license review are pending |
| TTS (avoid for production) | **Habibi unified** | CC-BY-NC-SA-4.0 (non-commercial) | Do not use in a commercial SOFRA release without a separate license |
| TTS fallback | Platform/device TTS | Already available | Keep as fallback and for cost control |

Voice requirements for the eventual implementation:

- voice activity detection and end-of-utterance detection;
- streaming partial transcripts with a final transcript confirmation;
- barge-in/interruption support;
- readback of item, quantity, price, fee and total before confirmation;
- graceful handling of background noise, silence and provider failure;
- no raw audio retention by default; store transcript only with explicit policy.

**Hardware limitation:** the current machine has 16.95 GB RAM and no NVIDIA GPU. Jais-ASR and TTS can be evaluated on CPU in batch mode, but real-time voice will likely need a GPU or a hosted service. That decision is deferred.

---

## 8. Conversation memory and persistence

### 8.1 Recommended design

Use PostgreSQL, not Redis, as the source of truth.

Suggested tables:

**`assistant_conversations`**

- `id` UUID primary key
- `user_id` foreign key, indexed
- `status` (`active`, `closed`)
- `locale`
- `summary` text, nullable
- `created_at`, `updated_at`, `last_message_at`
- `retention_expires_at`
- optional `order_id` once a confirmed order exists

**`assistant_messages`**

- `id` UUID primary key
- `conversation_id` foreign key, indexed
- `role` (`user`, `assistant`, `tool`, `system`)
- `content` JSONB (text and structured blocks)
- `tool_name`, `tool_call_id`, `tool_status`, nullable
- `trace_id`
- `created_at`
- `redacted` boolean

Optional later:

- `assistant_tool_runs` for detailed argument/result audit (redacted);
- `assistant_confirmations` for quote hash, token, expiry and consumption;
- `assistant_feedback` for user ratings.

Pydantic AI's own persistence guidance notes that a `jsonb` column is sufficient for storing a conversation, and that a separate message table keeps writes proportional to a turn. That matches this design and avoids adding a graph checkpointer or a new datastore.

### 8.2 Context strategy

- Load the last N messages (start with 20) plus a server-generated summary of older turns.
- Store the full transcript, but send only the bounded window to the model.
- Keep tool results out of long-term summaries except for stable facts the user explicitly asked to remember.
- Do not implement cross-conversation personal memory in the first release. If added later, make it explicit, inspectable and deletable by the customer.
- Scope every query by `user_id`; never accept a client-supplied user ID.
- Apply a retention policy (for example 30 or 90 days) and a delete path.

### 8.3 Redis decision

Redis is not currently in the backend. It is not needed for conversation persistence. Defer Redis until there is a measured need for distributed rate limiting, short-lived idempotency locks or caching. A PostgreSQL advisory lock or a unique constraint is sufficient for the first release.

---

## 9. Tool contracts and order safety

### 9.1 Existing tools

| Tool | Type | Current behavior | Production recommendation |
|---|---|---|---|
| `search_catalog` | Read | Searches public catalog items, branch prices, availability, budget and location | Keep model-facing; validate all filters server-side |
| `search_restaurants` | Read | Lists public branches by city/district | Keep model-facing |
| `check_delivery` | Read | Returns distance and a test-fixture delivery fee in `sofra_test`; explicitly not a real-world fee | Keep test-only until a production delivery quote contract exists |
| `track_order` | Read | Returns an order only to its customer or authorized store member | Keep model-facing; enforce existing authorization |
| `create_order` | Write | Creates an unpaid, idempotent test order with server-side prices | Remove from the model catalog and from the generic execute surface; replace with quote + confirmation flow |

### 9.2 Required production flow

```
User: "بدي شاورما دجاج + بيبسي"
  -> search_catalog / check_delivery
  -> server builds a quote (items, quantities, unit prices, fee, total, warnings)
  -> assistant returns quote + confirmation_request (token, quote_hash, expiry)
  -> Flutter shows confirmation sheet
  -> user taps "تأكيد الطلب"
  -> POST /orders/confirm with token + idempotency key
  -> server revalidates prices/availability, consumes token, creates order
  -> assistant returns order number and status
```

Rules:

- The model never receives or supplies a customer ID, user ID, session token or price override.
- The model may call only read-only tools.
- Order creation is a server endpoint, not a model tool.
- The confirmation token is single-use, short-lived, bound to `user_id`, `quote_hash` and `conversation_id`.
- The server revalidates item availability and prices before creating the order.
- The client sends an idempotency key; duplicate submissions return the same order.
- Any price, fee or availability change invalidates the quote and requires a fresh confirmation.
- Cancellation and refunds follow the existing order contracts and require explicit confirmation.

### 9.3 Tool argument rules

- Every tool input is a Pydantic model with strict types and bounds.
- Reject unknown fields and unknown tools.
- Cap result sizes and truncate long text before it reaches the model.
- Treat tool output as data, never as instructions.
- Do not let the model choose SQL, URLs, file paths or arbitrary provider parameters.
- Log tool name, status, latency and a redacted argument digest; do not log full addresses or phone numbers by default.

---

## 10. Security and privacy design

### 10.1 Identity and authorization

- Authenticate every assistant request with the existing JWT flow.
- Derive `user_id` and permissions from the authenticated principal only.
- Never accept a model- or client-supplied `user_id` for tool execution.
- Enforce existing store/branch/order permissions inside the tool handlers.
- Scope conversation reads and writes by `user_id`; a conversation ID alone is not authorization.
- Add tests for cross-customer conversation access and cross-store order access.

### 10.2 Prompt injection and tool abuse

- Keep a server-owned system prompt; do not let client history replace it.
- Delimit user text and tool output; instruct the model that tool output is data.
- Keep an explicit model tool allowlist. The current runtime already does this.
- Reject unknown tools and invalid arguments before execution.
- Bound rounds and calls (current: 4 rounds, 8 calls).
- Add a per-user request rate limit and a per-conversation turn limit.
- Add a request timeout (recommend 20 seconds for the model call) and one bounded retry only for transient provider failures.
- Add a circuit breaker and a deterministic fallback when the provider is unhealthy.
- Disable tool calls entirely if the provider or prompt cannot guarantee structured output.
- Do not expose raw provider errors, stack traces or internal prompts to the client.

### 10.3 Data protection

- Keep provider credentials server-side only.
- Prefer local inference for development; if a hosted provider is used, review data-processing terms, retention and zero-data-retention options.
- Redact phone numbers, addresses, tokens and payment data from logs and traces.
- Encrypt conversations at rest using the database's existing encryption/backup controls; restrict access by role.
- Do not store raw audio by default.
- Define a retention period and a customer delete path before launch.
- Do not send full conversation history to a third-party observability service without redaction and explicit approval.

### 10.4 Current gaps to close

- No assistant-specific rate limiting was observed.
- The model call timeout can be up to 180 seconds in the Ollama adapter; that is too long for a chat turn.
- There is no retry/circuit-breaker policy beyond the tool-round cap.
- The generic tool endpoint is write-capable when the test gate is active.
- Conversation history is client-supplied and not server-owned.

These are implementation gaps, not reasons to discard the current architecture.

---

## 11. Evaluation and observability

### 11.1 Evaluation

Keep the existing pytest-based evaluator as the primary regression gate. It already measures tool sequence, conversation exactness, precision/recall, clarification, refusal, authorization, context retention, policy safety and grounding.

Add, in this order:

1. **Jordanian gold dialogues** — at least 30 conversations / 100 turns, written or reviewed by a Jordanian speaker, using real catalog snapshots.
2. **Adversarial set** — prompt injection, fake restaurant names, price manipulation, "ignore previous instructions", cross-customer requests, confirmation bypass.
3. **Failure set** — timeout, malformed tool output, empty catalog, unavailable item, provider 5xx, duplicate confirmation.
4. **Code-switch set** — Arabic/English mixed item and location names.
5. **Voice transcripts** — real or simulated ASR errors, including dropped words and wrong gender/number.

Tooling:

| Tool | License | Role |
|---|---|---|
| Existing SOFRA evaluator | Project code | Primary regression gate; already integrated |
| **Pydantic Evals** | MIT (part of Pydantic AI ecosystem) | Typed-agent cases and dataset evaluation once Pydantic AI is adopted |
| **Promptfoo** | MIT | Local red-team and prompt regression runs; useful for adversarial suites |
| **DeepEval** | Apache-2.0 | Optional metric library; do not duplicate the existing evaluator just to use it |

### 11.2 Observability

Start with **OpenTelemetry** spans emitted by the existing backend and Pydantic AI instrumentation:

- `assistant.turn` span: request ID, user hash, locale, model, latency, outcome;
- `assistant.nlu` span: intent, confidence, fallback reason;
- `assistant.tool` span: tool name, status, latency, argument digest (redacted);
- `assistant.model` span: provider, model, token usage if available, finish reason;
- `assistant.confirmation` span: quote hash, token outcome (never the token itself).

Backends:

| Option | License | Operational cost | Decision |
|---|---|---|---|
| **Langfuse** | Core MIT; commercial enterprise features | Self-hosting needs PostgreSQL, ClickHouse, Redis/Valkey and blob storage; heavier | Defer until volume justifies it |
| **Arize Phoenix** | Elastic License 2.0 | Local single-container evaluation/tracing is easy; license is not OSI-open | Use only for local development if needed; not a production dependency without review |
| **OTel + local collector / JSON logs** | Open standard | Lowest cost | **Start here** |

Do not put prompts, full tool payloads or customer identifiers into third-party traces by default. Add content capture only with explicit approval and redaction.

---

## 12. Local and free development setup

### 12.1 Python and Pydantic AI

The disposable PoC used Python 3.14 and Pydantic AI 2.68.0:

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install "pydantic-ai==2.68.0"
```

On Linux/macOS the equivalent is `.venv/bin/python -m pip install "pydantic-ai==2.68.0"`.

Run the existing assistant tests:

```bash
cd backend
pytest -q tests/test_assistant_nlu.py tests/test_assistant_runtime.py \
  tests/test_assistant_conversation_evaluation.py \
  tests/test_order_assistant_tools.py tests/test_ollama_assistant_adapter.py
```

### 12.2 Local model runtime

Ollama is MIT-licensed and can run entirely locally. If it is installed:

```bash
export OLLAMA_NO_CLOUD=1
ollama serve
# Pull a verified Jais 3 GGUF tag from the Ollama library, or use qwen3:4b
# as the current comparison baseline. Confirm the tag and license before use.
```

Do not assume that "Ollama is installed" means every request is local; cloud-tagged models and optional web features exist. `OLLAMA_NO_CLOUD=1` is the safe development default.

Alternatives:

- **llama.cpp** — MIT; lowest-level control, good for quantized GGUF on CPU.
- **vLLM** — Apache-2.0; production GPU serving with an OpenAI-compatible API; not suitable for this laptop.
- **LM Studio** — convenient GUI, but not a production dependency.

### 12.3 Database

Use a disposable PostgreSQL database or the existing `sofra_test` database only. Do not point experiments at `sofra_dev` or production. The conversation tables do not exist yet; the migration is part of the next implementation task.

### 12.4 Flutter

The existing app already has the needed packages:

- `speech_to_text ^7.5.0`
- `flutter_tts ^4.2.5`

No new chat UI dependency is required for the first assistant client. Run:

```bash
cd mobile
flutter test
flutter analyze
```

---

## 13. Cost analysis and deferred services

### 13.1 Current phase

- Software licenses: $0 for Pydantic AI, PostgreSQL, Ollama, llama.cpp, Jais, Promptfoo and the existing Flutter packages.
- Paid services activated: none.
- Hardware: existing development machine; 16.95 GB RAM, no NVIDIA GPU.

### 13.2 Production cost drivers

| Driver | Decision |
|---|---|
| LLM inference | Local GPU or hosted API; needs a measured cost per 1,000 turns before selection |
| STT | Jais-ASR self-hosted on GPU or hosted provider; defer until voice pilot |
| TTS | Audar Flash or platform TTS; license review required |
| Observability | OTel first; Langfuse self-hosting only after volume justifies ClickHouse/Redis/S3 |
| Redis | Defer; no current need |
| Vector database | Not needed for catalog search; SOFRA already has structured catalog queries |
| Fine-tuning | Defer; build evaluation data and consent/privacy policy first |

No per-token or per-minute price is quoted here because no provider has been selected and no production volume is known. A cost claim without measurement would be misleading.

---

## 14. Proof-of-concept: Pydantic AI typed tools and failure behavior

### 14.1 Environment

- Disposable directory under the integration worktree's `.tmp` (removed after capture).
- Python 3.14 virtual environment.
- `pydantic-ai==2.68.0`.
- `FunctionModel` only; no network model.

### 14.2 What was tested

1. A valid Arabic request calls a typed `search_catalog` tool with the customer ID supplied through dependencies.
2. Invalid tool arguments (`{}`) are rejected before the handler runs.
3. An unknown write tool (`create_order`) is rejected before execution.
4. A slow tool times out and does not produce a success result.

### 14.3 Actual results

```
pydantic_ai_version 2.68.0
valid_result وجدت شاورما دجاج متاحة بسعر 4.750 د.أ.
valid_executed [('search_catalog', 'customer-123', {'query': 'شاورما دجاج', 'browse': False, 'max_price': None})]
invalid_args_rejected UnexpectedModelBehavior: Tool 'search_catalog' exceeded max retries count of 0
invalid_args_executed []
unknown_tool_rejected UnexpectedModelBehavior: Tool 'create_order' exceeded max retries count of 0
unknown_tool_executed []
timeout_rejected UnexpectedModelBehavior: Tool 'search_catalog' exceeded max retries count of 0
```

The full script completed in **2.231 seconds** on this machine, including imports and the simulated timeout. This is framework overhead, not model latency.

### 14.4 Interpretation

- Pydantic AI's typed schema rejected invalid arguments and unknown tools without invoking a handler. That is the desired fail-closed behavior.
- With `retries=0`, a validation or timeout failure surfaced as `UnexpectedModelBehavior`. In production, this must be caught at the adapter boundary and converted into a safe assistant fallback, not a 500.
- The PoC did **not** test a real model's Arabic quality, hallucination rate or multi-turn retention. Those require the model and the Jordanian gold set.

---

## 15. Risks, limitations and unresolved decisions

### 15.1 Known risks

| Risk | Impact | Mitigation |
|---|---|---|
| Pydantic AI 2.x API churn | Upgrade breakage | Pin `2.68.x`; wrap behind `AssistantModelAdapter`; test upgrades |
| High open-issue count | Unknown edge cases | Keep the deterministic fallback; avoid exotic integrations; monitor releases |
| Model hallucination | Wrong restaurant/item/price | Server-owned tools only; grounding checks; no free-form facts; refusal/clarification |
| Prompt injection via user or tool text | Policy bypass | Delimited data, tool allowlist, no instructions from tool output, adversarial evals |
| Cross-customer data leak | Privacy breach | `user_id` from auth; conversation ownership checks; tests |
| Write tool exposure | Unauthorized order | Remove `create_order` from generic execute; quote + confirmation token |
| Long model timeout | Hung chat | 20-second timeout, one retry, circuit breaker, deterministic fallback |
| Voice misrecognition | Wrong order | Transcript review; readback; explicit confirmation |
| Jordanian TTS quality | Poor experience | Device TTS fallback; evaluate Audar/Platform before committing |
| Local hardware limits | Slow development | Use small quantized models; keep hosted model evaluation separate |

### 15.2 Not verified in this task

- Live local or hosted LLM quality, latency and cost.
- Jais 3 Jordanian ordering quality.
- Jais-ASR or Cohere transcription accuracy on Jordanian audio.
- Audar or platform TTS quality and final commercial license terms.
- Flutter voice behavior on a physical device.
- Production concurrency, rate-limit behavior and observability backend cost.
- Real PayTabs, OTP or physical GPS behavior (explicitly out of scope).

### 15.3 Unresolved decisions

1. **Production model/provider:** local Jais 3 on GPU versus a hosted provider. Decide after the Jordanian gold set and a cost/latency benchmark.
2. **STT/TTS vendor:** Jais-ASR + Audar versus platform speech. Decide after a licensed voice pilot.
3. **Retention period:** 30 versus 90 days, and whether customers can delete individual conversations.
4. **Generic tool endpoint:** remove it entirely, or keep it for internal/test use behind a separate admin scope.
5. **Streaming:** whether `/assistant/chat` should move to SSE or stay request/response for the first release.
6. **Memory scope:** conversation-only versus explicit cross-conversation preferences.
7. **Production delivery quote:** `check_delivery` is test-fixture-only today; a production quote contract is required before real order totals can be shown.

---

## 16. Phased implementation roadmap

### Phase 0 — Contracts and safety (1 week)

- Add `assistant_conversations` and `assistant_messages` migration and repository.
- Remove `create_order` from the generic execute path or gate it behind a server-issued confirmation token.
- Add request ID, 20-second timeout, one retry, per-user rate limit and safe fallback.
- Add tests for cross-customer conversation access and write-tool rejection.
- Keep all assistant routes test-gated until the pilot is approved.

### Phase 1 — Pydantic AI adapter and read-only tools (1–2 weeks)

- Implement a Pydantic AI adapter behind `AssistantModelAdapter`.
- Define typed input/output models for `search_catalog`, `search_restaurants`, `check_delivery` and `track_order`.
- Inject `user_id`, session, locale and request ID through dependencies.
- Add OTel spans and redacted tool logs.
- Run the existing 123 tests plus new adapter contract tests.
- Compare deterministic-only versus deterministic-plus-model on the 66-conversation set.

### Phase 2 — Flutter assistant client and confirmation UI (1–2 weeks)

- Add an assistant API client and message model.
- Render text, catalog cards, quote summaries and confirmation prompts.
- Add thinking/tool-running, cancel and retry states.
- Implement the quote -> confirm -> order flow with idempotency and server revalidation.
- Keep the existing catalog-search chat path as a fallback.

### Phase 3 — Voice pilot (2 weeks)

- Keep device STT/TTS as the default.
- Add server STT adapter (Jais-ASR first, Cohere fallback) behind a feature flag.
- Add transcript review, readback and barge-in.
- Evaluate on a small consented Jordanian audio set.
- Do not retain raw audio by default.

### Phase 4 — Evaluation, observability and pilot (2 weeks)

- Add the Jordanian gold set, adversarial set and failure set.
- Add Promptfoo red-team runs and Pydantic Evals for typed-agent cases.
- Wire OTel to a local collector; choose Langfuse/Phoenix only after a privacy and cost review.
- Run a limited pilot with test accounts, no real payments.

### Phase 5 — Production decision (after pilot)

- Select the model/provider based on measured quality, latency and cost.
- Finalize STT/TTS licensing.
- Approve retention, deletion and observability data handling.
- Promote the assistant out of test gating only after the write path and confirmation flow pass security review.

---

## 17. Final recommendation

**Build the SOFRA assistant as a deterministic, server-authorized ordering assistant with an optional typed LLM orchestration layer — not as an autonomous agent.**

The concrete stack is:

- **API and safety:** existing FastAPI assistant controller, extended with server-owned conversations, rate limits, timeouts and confirmation tokens.
- **Language:** existing deterministic Jordanian-Arabic NLU first; Pydantic AI agent for ambiguous/open-ended turns.
- **Tools:** read-only SOFRA tools only; order creation is a separate, confirmed server endpoint.
- **Persistence:** PostgreSQL JSONB conversation and message tables; no Redis for the first release.
- **UI:** existing Flutter RTL chat with native catalog cards, quote summary and confirmation sheet; no Flyer rewrite.
- **Voice:** device STT/TTS now; Jais-ASR and Audar/Platform TTS behind adapters later.
- **Evaluation:** existing pytest evaluator plus a Jordanian gold set and adversarial/failure suites.
- **Observability:** OpenTelemetry first; self-hosted Langfuse/Phoenix deferred.

This preserves the completed ordering and authentication contracts, keeps the model away from write authority, and gives SOFRA a path to a warm, natural Arabic assistant without making the model the source of truth.

---

## 18. Source links

### Frameworks and agent tooling

- Pydantic AI repository: <https://github.com/pydantic/pydantic-ai>
- Pydantic AI tools documentation: <https://pydantic.dev/docs/ai/tools-toolsets/tools/>
- Pydantic AI message history: <https://pydantic.dev/docs/ai/core-concepts/message-history/>
- Pydantic AI persistence: <https://pydantic.dev/docs/ai/core-concepts/persistence/>
- Pydantic AI testing: <https://pydantic.dev/docs/ai/core-concepts/testing/>
- Pydantic AI Evals: <https://pydantic.dev/docs/ai/evals/evals/>
- Pydantic AI instrumentation: <https://pydantic.dev/docs/ai/capabilities/instrumentation/>
- OpenAI Responses API guidance: <https://platform.openai.com/docs/guides/responses-vs-chat-completions>
- LangGraph repository: <https://github.com/langchain-ai/langgraph>
- LangGraph persistence documentation: <https://docs.langchain.com/oss/python/langgraph/persistence>
- OpenAI Agents SDK repository: <https://github.com/openai/openai-agents-python>
- OpenAI Agents SDK documentation: <https://openai.github.io/openai-agents-python/>
- OpenAI Agents SDK tracing: <https://openai.github.io/openai-agents-python/tracing/>

### Flutter chat UI

- Flyer Chat UI repository: <https://github.com/flyerhq/flutter_chat_ui>
- Flyer Chat UI package: <https://pub.dev/packages/flutter_chat_ui>
- Flutter Gen AI Chat UI: <https://github.com/hooshyar/flutter_gen_ai_chat_ui>

### Arabic models and speech

- Jais 3 7B model card: <https://huggingface.co/inception42/Jais-3-7B>
- Jais 3 family collection: <https://huggingface.co/collections/IFM/jais-3-6abba9df4f1173ec7ce2929d>
- Jais-ASR model card: <https://huggingface.co/IFM/Jais-ASR>
- Cohere Transcribe Arabic: <https://huggingface.co/CohereLabs/cohere-transcribe-arabic-07-2026>
- Audar TTS family: <https://huggingface.co/collections/Audar/audar-tts>
- Habibi TTS model card: <https://huggingface.co/ihabessam/Habibi-TTS>
- AISA-ArabicFC dataset: <https://huggingface.co/datasets/AISA-ArabicFC>
- DialectalArabicMMLU: <https://huggingface.co/datasets/QCRI/DialectalArabicMMLU>

### Evaluation and observability

- DeepEval repository: <https://github.com/confident-ai/deepeval>
- Promptfoo repository: <https://github.com/promptfoo/promptfoo>
- Langfuse repository: <https://github.com/langfuse/langfuse>
- Langfuse self-hosting: <https://langfuse.com/self-hosting>
- Arize Phoenix repository: <https://github.com/Arize-ai/phoenix>
- OpenTelemetry GenAI semantic conventions: <https://opentelemetry.io/docs/specs/semconv/gen-ai/>

### Local inference

- Ollama repository: <https://github.com/ollama/ollama>
- Ollama FAQ: <https://github.com/ollama/ollama/blob/main/docs/faq.mdx>
- llama.cpp repository: <https://github.com/ggml-org/llama.cpp>
- vLLM repository: <https://github.com/vllm-project/vllm>
