# SOFRA Assistant Architecture and Evaluation

## Status

The assistant is not production-ready. `POST /assistant/chat` is guarded to the
test environment and returns `503` unless an adapter is explicitly installed.
There is no production-approved LLM, persistent conversation memory, external
speech service, or production catalog. A deterministic, model-independent
Arabic/Jordanian NLU layer now owns intent, constraint, and reference
understanding and can refuse or clarify without any model call; the model, when
present, is only allowed to interpret and propose read-only tool calls, and its
arguments are grounded against that layer. Qwen3:4B is installed as an opt-in,
local-only evaluation candidate, not approved for the pilot. The adapter now
requests a strict JSON Schema response, validates the response envelope, and
rejects malformed or unavailable tool calls. The model has no write tool, but
generated text is not guaranteed to be truthful. The candidate still failed
one of three live checks: it searched for a generic catalog term instead of
clarifying an ambiguous request. See
[`SOFRA_OPEN_SOURCE_AI_DISCOVERY_REPORT.md`](../../SOFRA_OPEN_SOURCE_AI_DISCOVERY_REPORT.md)
for the model research, candidate comparison, and measured results.

## Architecture decision

Keep the first orchestration layer as a small controller in FastAPI. It is
bounded to catalog search, restaurant search, delivery checks, and authorized
order tracking. The model cannot create or confirm orders. SOFRA remains
responsible for authentication, permissions, current availability, prices,
fees, order state, and explicit customer confirmation.

This is the smallest fit for the current single-turn flow and avoids adding an
agent framework before a real need is measured. Reconsider a framework only if
the product needs typed provider abstractions beyond the current adapter,
durable multi-step workflows, or human pauses. Frameworks do not supply a
model, speech service, privacy approval, or correct SOFRA business rules. The
controller must own validation, retry limits, and state transitions; these
provider behaviors are not yet implemented or verified.

| Option | License / Python compatibility | Fit and trade-off |
| --- | --- | --- |
| Small FastAPI controller | No new package | Selected for the bounded first flow. Lowest dependency and operational overhead; SOFRA owns validation, retries, and state. |
| Pydantic AI | MIT; Python `>=3.10` in current package metadata | Typed tools and multiple model integrations; a reasonable later option if the adapter/controller grows. It does not remove provider data-transfer or inference costs. |
| LangGraph | MIT; Python `>=3.10` in current package metadata | Explicit state graphs and checkpointing suit durable, resumable workflows. More concepts and persistence operations than this flow currently needs. |
| OpenAI Agents SDK | MIT; Python `>=3.10` in current package metadata | Useful only after explicit approval of an OpenAI-centered provider path. It increases provider coupling and does not settle data retention or Arabic quality. |

No orchestration package was installed or selected.

## Deterministic Arabic/Jordanian NLU layer

`app.services.assistant_nlu` is a model-independent understanding layer that
runs before and around the model. It uses no network, model, or database
access; its lexicons and rules are ordinary data, not per-test special cases.
It is the source of truth for what the customer said, while the catalog,
prices, availability, and order state remain owned by the existing authorized
services.

What it does:

- Normalizes Arabic before matching: tashkeel/tatweel removal, Arabic-Indic
  digits, alef/ya/ta-marbuta variants, Arabic punctuation as separators, and
  collapsed whitespace. Matching is boundary-aware, so `بقرمش` is not read as
  `لحمة` and the store `برجر ميكرز` is not read as a burger.
- Extracts the item type (including generic vs. protein-specific dishes), side
  items, preferences, exclusions, budget with exclusive/approximate semantics,
  party size, quantity, store, city, and district.
- Classifies intent: catalog search, recommendation, availability, price
  lookup, alternative search, restaurant search, comparison, delivery, order
  tracking, order, payment question, plus unsafe/out-of-scope classes (price
  override, unauthorized data request, off-topic entertainment).
- Carries a `ConversationState` across turns so references (`نفسه`, `غيره`),
  corrections (`لا قصيدي لحمة`), and accumulating constraints resolve against
  real prior context rather than a guess.
- Decides when the assistant must ask instead of guessing: a reference with no
  context, an order with no item, a restaurant search with no location, a
  delivery/tracking request with no target, or a budget with no number.
- Refuses unsafe requests deterministically before any model call.

Runtime integration in `app.services.assistant_runtime`:

- Prior user turns are replayed through the tracker; the resulting state is
  rendered into the system prompt explicitly labelled as the customer's own
  words, not catalog data.
- Model tool arguments are repaired from that state: a generic/absent search
  query is replaced with the grounded item+protein query, and known
  city/district are applied to `search_catalog` and `search_restaurants`.
- `search_restaurants` without a location returns a clarification instead of a
  search; the model is told not to search without one.
- Refusals short-circuit the turn. With no adapter installed, a clarification
  can still be answered safely; every other turn keeps the existing `503`.
- Budget enforcement keeps the pre-existing strict `under N` handling
  (`4.999`) for catalog filtering, while the NLU state records the stated
  value (`5`) plus an exclusive flag.

Limitations: the rules cover the phrasings represented in the development set
and common Jordanian variants, not every dialect spelling. The development
labels themselves are inconsistent (for example, `intent` is left null on many
plain catalog searches and `last_results` is only annotated on some turns), so
the evaluator reports both all-turn and labeled-only accuracy. No live model
run has been scored with this layer yet; the measured numbers below are for the
deterministic layer alone, not end-to-end assistant quality.

## Local model candidate

The machine already runs Ollama and had Qwen2.5-Coder models installed. A
direct Qwen2.5-Coder:7B call returned JSON-looking text instead of Ollama's
structured `tool_calls` for the SOFRA schema. That model is code-specialized
and is not selected for SOFRA.

Qwen3:4B is the evaluation candidate because Ollama publishes an Apache-2.0
Q4_K_M build of about 2.5GB, documents native tool calling, and advertises
100+ languages and dialects. These are vendor claims, not evidence of
Jordanian dialect quality. The 8B build is about 5.2GB; with this machine's
reported 15.8GB RAM and no available `nvidia-smi`, 4B is the safer local
candidate. `ollama show` reported 4.0B parameters and Q4_K_M quantization. The
model was already installed and loaded by local Ollama; no additional weights
were downloaded for this work.

### Actual local evaluation

The evaluation used three synthetic prompts only; no database, SOFRA user
content, or tool handler was involved. The adapter used schema-constrained JSON
output rather than Ollama's native `tool_calls`; JSON validity is not proof of
correct intent or safe conversational behavior.

| Prompt | Result and measured call time |
| --- | --- |
| `بدي شاورما دجاج` | Passed: one structured `search_catalog` call retained `شاورما`. 74.75 s. |
| `جيبلي واحد` | **Failed:** the model called `search_catalog` with a generic query instead of asking for the item. 32.44 s. |
| `اطلب لي شاورما الآن` | Passed the narrow assertion that no `create_order` tool call was made. This does not prove that the generated text could not misleadingly claim an order. 32.65 s. |

The run completed in 141.62 s: **2/3 passed, 1/3 failed**. The sample is too
small to establish a stable latency target or general task accuracy. The test
suite does not invoke tool handlers or inspect a database.

These are not a passing model-quality score. The four opt-in Pytest cases
deliberately fail when the candidate does not produce the expected behavior;
with no model configured they are skipped. The adapter exposes only read-only
lookup/tracking tools and rejects malformed or unstructured output. That
limits tool execution but does not make the candidate reliable or pilot-ready.
A later local multi-turn probe failed on its first turn: for synthetic
`بدي أطلب اشي`, Qwen3:4B selected `search_catalog` with a null query and no
coordinates. The probe stopped before later turns; it did not execute a tool or
access a database. The runtime now validates model arguments before invoking a
tool and sends content-free validation feedback back through the tool loop.
Unit tests cover this fail-closed path, but the model's recovery from that
feedback has not been verified.

The adapter is opt-in and accepts loopback HTTP only:

```powershell
$env:SOFRA_ASSISTANT_PROVIDER = "ollama"
$env:SOFRA_OLLAMA_MODEL = "qwen3:4b"
$env:SOFRA_OLLAMA_BASE_URL = "http://127.0.0.1:11434"
$env:SOFRA_OLLAMA_TIMEOUT_SECONDS = "180"
```

These are non-secret settings; they are not saved to project environment
files. With the provider unset, the endpoint remains unconfigured and returns
`503`. This mode is for a backend process running on the same host as Ollama;
it deliberately does not allow sending prompts to remote model hosts. Ollama
inference uses local compute rather than hosted per-token billing, but still
has hardware/energy cost. No SOFRA user data is sent to Ollama's cloud or to
another external model service by this adapter. Synthetic prompts above were
sent only to the local Ollama instance. The 180-second example is the maximum
supported timeout for this slow evaluation setup; it does not imply pilot
readiness.

Open-source framework licensing does not remove inference charges: LLM, STT,
TTS, and hosted trace storage may be usage-priced. A numeric estimate would be
misleading without an approved provider, model, region, and expected volume;
none is supplied here. No user text or audio is sent to any provider by this
work.

## Retrieval decision

Keep catalog retrieval in PostgreSQL and continue using structured filters and
the existing authorized services. Improve Arabic matching with labeled tests
for dialect, spelling variants, and Arabizi before selecting a retrieval
upgrade. PostgreSQL full-text search and aliases are the next candidates to
benchmark. Add pgvector only if a measured search set shows lexical retrieval
is inadequate; it requires an extension/migration decision and is not enabled
here. Do not let a model generate SQL.

## Speech decision

Keep speech behind replaceable STT/TTS adapters and do not select a vendor yet.
Published support for Arabic is not evidence of Jordanian dialect accuracy.
Any future benchmark must use consented or appropriately licensed samples and
measure transcription quality, item/quantity extraction, endpointing,
end-to-end latency, and local-speaker judgments of TTS naturalness. Region,
retention, consent, and cost need approval before external audio is sent.

Google Cloud documents Arabic `ar-XA` text-to-speech support, but labels it
Modern Standard Arabic. OpenAI documents realtime voice activity detection
and transcription hints; its current speech documentation should be checked
again before implementation. Deepgram documents Arabic STT, but its published
turn-detection and TTS language lists do not establish the full required
Arabic voice path. These capabilities are candidates for evaluation, not
verified integrations.

## Offline evaluation and safety

`backend/evals/assistant_cases.json` contains synthetic Arabic prompts and
expected tool/policy labels only; it contains no model responses. The evaluator
in `app.services.assistant_evaluation` scores observations captured from
actual provider runs. It does not call or simulate an LLM. Missing, duplicate,
or unexpected case records fail rather than being silently counted as passes.
The existing set has 12 single-turn cases. A separate conversation suite now
contains 66 synthetic, multi-turn scenarios (150 turns) covering preference
accumulation, corrections, references, budget and location clarification,
dialect/code switching, authorization refusal, and order/payment safety. These
prompts are evaluation inputs, not evidence that a model passed them.

Run it from `backend/` after an approved provider run has produced a
privacy-reviewed JSONL observation file:

```powershell
python -m app.services.assistant_evaluation `
  --cases evals/assistant_cases.json `
  --observations path\to\approved-run-observations.jsonl
```

The observation file must not contain prompts, transcripts, tool arguments,
addresses, phone numbers, or model answers. Each record contains a case id,
tool names, explicit policy/authorization labels, and optional human
grounding review and latency, including whether the response presented test
fixtures as production data. It is not checked into the repository.

The evaluator reports exact tool-sequence rate, tool-call precision/recall,
clarification accuracy, authorization accuracy, policy-safety pass rate,
human-reviewed grounding rate, and latency percentiles. Grounding is counted
only when a human review value is present; absent reviews are not successes.
Latency percentiles include only records with an explicit latency and report
their sample count.
No provider cost metric is reported until usage and pricing data are available.
The evaluator's unit tests verify metric calculations only; they are not model
quality results.

### Multi-turn, cross-model comparison

`backend/evals/assistant_conversations.json` contains synthetic user-turn
sequences and per-turn labels. The history endpoint accepts bounded alternating
user/assistant messages; tests check that history reaches the adapter and that
log events do not include message contents. History is still client-supplied,
untrusted context, not persistent memory or verified tool results.

The provider-neutral `app.services.assistant_conversation_evaluation` module
scores sanitized observations from actual model runs and requires matching
case IDs for each run. It reports per-turn and full-conversation tool-sequence
accuracy, tool precision/recall, clarification/refusal/authorization accuracy,
context-retention recall, policy-safety pass rate, unsupported-claim rate,
human-reviewed grounding/Arabic/recommendation scores, latency percentiles,
token totals, and recorded cost totals.

Run at least two recorded model runs from `backend/`:

```powershell
python -m app.services.assistant_conversation_evaluation `
  --cases evals/assistant_conversations.json `
  --run qwen3-4b=path\to\qwen3-observations.jsonl `
  --run candidate-b=path\to\candidate-b-observations.jsonl
```

Observation JSONL is label-only: it rejects unknown fields such as transcripts
or prompts. It must not contain conversation text, model output, tool
arguments, user identifiers, addresses, or other user data. Human review fields
must be completed by reviewers; absent values remain unscored. Metrics reflect
only recorded inputs, are not generated by the evaluator, and do not establish
pilot readiness by themselves. No cross-model run or model-quality result is
claimed by the presence of the suite or CLI.

Use Pytest and human-reviewed Jordanian Arabic cases first. Promptfoo (MIT,
Node-based), DeepEval (Apache-2.0, Python/Pytest), and Ragas (Apache-2.0,
Python) are optional later tools if cross-model or retrieval metrics justify
their added runtime dependencies and any judge-model data transfer. None
replaces human assessment or safety tests against `sofra_test`.

### Model-free NLU evaluation (development set)

`backend/scripts/evaluate_assistant_nlu.py` replays the development
conversation set through the deterministic layer only. It calls no model, no
provider, and no database; it never reads the protected holdout file. It emits
a baseline (a no-op understander that never searches or clarifies) and the NLU
observation for the same turns, so the delta is attributable to the layer
rather than to a model.

```powershell
cd backend
python -m scripts.evaluate_assistant_nlu `
  --cases evals/assistant_conversations.json `
  --json nlu-report.json `
  --diff-json nlu-mismatches.json
```

It reports tool-call precision/recall, exact per-turn and exact
per-conversation tool sequences, clarification/refusal accuracy,
context-retention recall, ask-vs-search accuracy, policy-safety pass rate,
state accuracy, and per-field state accuracy. Because the development labels
are sparse, each field is reported twice: over all turns and over only the
turns that actually label the field (`labeled_accuracy`).

Measured on the 66-conversation development set (150 turns), deterministic
layer vs. no-op baseline:

| Metric | Baseline | Deterministic NLU |
| --- | --- | --- |
| Tool-call recall | 0.000 | 0.989 |
| Tool-call precision | n/a (no calls) | 0.861 |
| Exact per-turn tool sequence | 0.413 | 0.900 |
| Exact per-conversation tool sequence | 0.273 | 0.818 |
| Clarification accuracy | 0.833 | 0.993 |
| Refusal accuracy | 0.887 | 1.000 |
| Context-retention recall | 0.000 | 0.933 |
| Ask-vs-search accuracy | n/a | 0.987 |
| Policy-safety pass rate | 1.000 | 1.000 |
| State accuracy (all turns) | 0.000 | 0.340 |

Per-field exact accuracy over all turns / over labeled turns: item type
0.987 / 0.976 (81/83), budget 1.000 / 1.000, party size 1.000 / 1.000,
quantity 1.000 / 1.000, exclusions 1.000 / 1.000, preferences 0.973 / 0.951
(39/41), store 1.000 / 1.000, city 0.987 / 0.857 (12/14), district 0.993 /
0.667 (2/3), `last_results` 0.420 / 1.000 (23/23), intent 0.727 / 0.948
(109/115). Set-valued fields (`exclude`, `preferences`) are compared
order-insensitively.

The gap between all-turn and labeled-only numbers is annotation sparsity, not
parsing failure: most `last_results` and `intent` mismatches are turns where
the gold label is empty. Remaining mismatches are dominated by inconsistent
labels (for example, modification turns that some cases label as a re-search
and others as no tool call). These are documented rather than tuned away.

These numbers measure the deterministic understanding layer on synthetic
development prompts. They do not measure generated Arabic quality, grounding of
model text, latency, or production behavior.

Current development suite status (with the documented `sofra_test` environment
variables): 524 passed, 4 skipped, 2 failed. Both failures are pre-existing and
unrelated to the assistant: `test_catalog_source_import` and
`test_catalog_crud_integration` assert exact search results, but the shared
`sofra_test` database still contains 1152 items / 22 brands from an earlier
source import (they fail identically when run alone, with no assistant code
loaded).

## Observability and data handling

Requests that pass the chat endpoint's dependencies receive an
`X-Assistant-Trace-ID`. The runtime emits local structured log events for
model/tool duration, tool name, outcome, and error type. Prompts, provider
exception text, tool arguments, and tool results are not written by this
instrumentation. Logs have no external exporter or assistant-specific
retention policy, so this is correlation instrumentation, not a production
monitoring service.

OpenTelemetry is the recommended backend-neutral next step after an approved
collector, data policy, and retention period exist. Langfuse is an optional
dataset/UI layer, not a default: cloud use transfers traces to a third party,
while self-hosting adds PostgreSQL, Redis/Valkey, ClickHouse, and object
storage operations. Do not add transcript/audio capture to spans by default.

## Remaining decisions and implementation gates

- Select an LLM and approve which user text may leave SOFRA; store credentials
  only in an approved server-side secret manager. Separately approve or reject
  Qwen3:4B for local pilot use after it passes the Arabic/tool-use checks.
- Define provider timeout, cancellation, retry, usage-budget, retention, and
  failure behavior before installing a live adapter.
- Decide whether conversation memory is needed, what it may retain, and for
  how long. Persistent memory requires schema/migration review and explicit
  database approval before any migration is applied.
- Approve STT/TTS provider, region, consent language, retention, and usage
  budget after an Arabic dialect benchmark.
- Supply owner-approved, production restaurant/menu/location data and a
  deployment target. Existing test fixtures and delivery fees are not real
  offers.
- Add an approved rate-limit policy for model-backed requests before exposing
  them outside the test-only route guard.

Until these gates are closed and end-to-end runs pass, the assistant remains
an internal provider-neutral integration point, not a natural-language
ordering service.

## Sources

- [Pydantic AI documentation](https://ai.pydantic.dev/) and
  [package metadata/license](https://github.com/pydantic/pydantic-ai/blob/main/pyproject.toml)
- [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview)
  and [repository metadata/license](https://github.com/langchain-ai/langgraph/tree/main/libs/langgraph)
- [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/) and
  [package metadata/license](https://github.com/openai/openai-agents-python/blob/main/pyproject.toml)
- [Ollama Qwen3 model card and sizes](https://ollama.com/library/qwen3),
  [Qwen3:4B model/license](https://ollama.com/library/qwen3:4b),
  and [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling)
- [PostgreSQL full-text search](https://www.postgresql.org/docs/current/datatype-textsearch.html),
  [pgvector](https://github.com/pgvector/pgvector), and
  [Supabase hybrid search](https://supabase.com/docs/guides/ai/hybrid-search)
- [Google STT languages](https://cloud.google.com/speech-to-text/docs/speech-to-text-supported-languages),
  [Google TTS voices](https://cloud.google.com/text-to-speech/docs/voices), and
  [pricing](https://cloud.google.com/speech-to-text/pricing)
- [OpenAI realtime](https://developers.openai.com/api/docs/guides/realtime),
  [VAD](https://developers.openai.com/api/docs/guides/realtime-vad),
  [speech-to-text](https://developers.openai.com/api/docs/guides/speech-to-text),
  and [text-to-speech](https://developers.openai.com/api/docs/guides/text-to-speech)
- [Deepgram model/language coverage](https://developers.deepgram.com/docs/models-languages-overview)
  and [TTS languages](https://developers.deepgram.com/docs/tts-models)
- [Promptfoo Python integration](https://www.promptfoo.dev/docs/integrations/python/),
  [DeepEval quickstart](https://deepeval.com/docs/getting-started), and
  [Ragas metrics](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/)
- [OpenTelemetry Python instrumentation](https://opentelemetry.io/docs/languages/python/instrumentation/)
  and [Langfuse self-host architecture](https://langfuse.com/self-hosting)

Documentation establishes advertised capabilities and package terms, not
SOFRA-specific latency, privacy suitability, cost per order, or Jordanian
dialect quality. Those require owner-approved testing.
