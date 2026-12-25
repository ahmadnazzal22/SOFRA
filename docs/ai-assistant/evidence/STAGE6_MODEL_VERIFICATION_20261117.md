# Stage 6 — live model and performance verification, 2026-11-17

## Facts observed on this host

| Check | Result |
|---|---|
| `command -v ollama` | `NO_OLLAMA` — Ollama is not installed |
| `GET http://127.0.0.1:11434/api/tags` | connection refused (`http_code=000`) |
| `backend/.env` | absent |
| `SOFRA_OLLAMA_MODEL`, `SOFRA_ASSISTANT_PROVIDER` in the environment | not set (0 matches) |
| Paid/remote providers | not configured, and none may be used under this mission |

A live model turn, its latency and its token usage therefore **cannot** be
measured here. The report's latency/token sample count of 0
(`nlu_extended.json`) remains accurate for the same reason.

## Fail-closed behaviour that *was* verified (no model required)

`app.services.assistant_provider.configure_assistant_model_adapter` was invoked
directly with deliberately bad configuration:

| Configuration | Observed |
|---|---|
| `SOFRA_ASSISTANT_PROVIDER=bogus` | `RuntimeError: SOFRA_ASSISTANT_PROVIDER must be 'ollama', 'pydantic-ai', or unset.` |
| `SOFRA_ASSISTANT_PROVIDER=ollama` (no model) | `RuntimeError: SOFRA_OLLAMA_MODEL must be set for the ollama provider.` |
| `SOFRA_OLLAMA_BASE_URL=http://example.com:11434` | `RuntimeError: SOFRA_OLLAMA_BASE_URL must be a loopback HTTP address.` |

So an unconfigured or misconfigured deployment fails at startup instead of
serving ungrounded replies, and a remote base URL is refused outright.

The contract tests that exercise the model adapters without a live engine
(`tests/test_ollama_assistant_adapter.py`,
`tests/test_pydantic_ai_assistant_adapter.py`, `tests/test_assistant_runtime.py`
and the evaluation suites) all pass — 175 passed / 4 skipped for the assistant
subset, with the 4 skips being the Ollama integration tests that require
`SOFRA_OLLAMA_MODEL`.

## Status

**BLOCKED — OWNER ACTION REQUIRED.** To close this stage the owner must install
Ollama locally, pull a model, and export `SOFRA_ASSISTANT_PROVIDER=ollama` plus
`SOFRA_OLLAMA_MODEL=<model>` (loopback base URL only), then re-run the live
conversation and order flows. No claim of live-model quality, latency or token
efficiency is made.
