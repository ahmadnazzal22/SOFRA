"""Remote, free-only assistant provider configuration and failure mapping.

The remote provider is deliberately boring: one explicit ``openai-compatible``
entry that refuses to start unless a free-only, server-side configuration is
present, plus the quota/timeout error categories that keep an exhausted free
tier from being retried or silently re-routed.  No test in this module talks to
a network.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from pydantic_ai.exceptions import (
    ModelConnectionError,
    ModelQuotaExceededError,
    ModelRateLimitError,
)

from app.services import assistant_runtime
from app.services.assistant_errors import (
    AssistantProviderRateLimited,
    AssistantProviderTransientError,
)
from app.services.assistant_provider import configure_assistant_model_adapter
from app.services.pydantic_ai_assistant_adapter import PydanticAIAssistantAdapter

_REMOTE_ENV = {
    "SOFRA_ASSISTANT_PROVIDER": "openai-compatible",
    "SOFRA_ASSISTANT_FREE_ONLY": "true",
    "SOFRA_ASSISTANT_MODEL": "free-test-model",
    "SOFRA_ASSISTANT_API_KEY": "server-side-test-key",
    "SOFRA_ASSISTANT_BASE_URL": "https://inference.example.invalid/v1",
}


def _configure(monkeypatch, **overrides) -> FastAPI:
    for name in (
        "SOFRA_ASSISTANT_PROVIDER",
        "SOFRA_ASSISTANT_FREE_ONLY",
        "SOFRA_ASSISTANT_MODEL",
        "SOFRA_ASSISTANT_API_KEY",
        "SOFRA_ASSISTANT_BASE_URL",
        "SOFRA_ASSISTANT_TIMEOUT_SECONDS",
        "SOFRA_ASSISTANT_ANONYMOUS_FREE",
        "SOFRA_ASSISTANT_ACCOUNT_ID",
        "SOFRA_OLLAMA_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    values = {**_REMOTE_ENV, **overrides}
    for name, value in values.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    app = FastAPI()
    configure_assistant_model_adapter(app)
    return app


def test_remote_provider_attaches_a_pydantic_ai_adapter(monkeypatch) -> None:
    app = _configure(monkeypatch)

    adapter = app.state.assistant_model_adapter
    assert isinstance(adapter, PydanticAIAssistantAdapter)
    assert adapter.provider_name == "openai-compatible"


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"SOFRA_ASSISTANT_FREE_ONLY": None}, "SOFRA_ASSISTANT_FREE_ONLY"),
        ({"SOFRA_ASSISTANT_FREE_ONLY": "false"}, "SOFRA_ASSISTANT_FREE_ONLY"),
        ({"SOFRA_ASSISTANT_MODEL": None}, "SOFRA_ASSISTANT_MODEL"),
        ({"SOFRA_ASSISTANT_API_KEY": None}, "SOFRA_ASSISTANT_API_KEY"),
        ({"SOFRA_ASSISTANT_BASE_URL": None}, "SOFRA_ASSISTANT_BASE_URL"),
    ],
)
def test_remote_provider_refuses_incomplete_configuration(
    monkeypatch, overrides, expected
) -> None:
    with pytest.raises(RuntimeError, match=expected):
        _configure(monkeypatch, **overrides)


@pytest.mark.parametrize(
    "base_url",
    [
        "http://inference.example.invalid/v1",
        "https://127.0.0.1:8080/v1",
        "https://localhost/v1",
        "https://inference.example.invalid/v1?api_key=leak",
        "https://user:pass@inference.example.invalid/v1",
    ],
)
def test_remote_provider_refuses_loopback_plaintext_or_credentialed_urls(
    monkeypatch, base_url
) -> None:
    with pytest.raises(RuntimeError, match="SOFRA_ASSISTANT_BASE_URL"):
        _configure(monkeypatch, SOFRA_ASSISTANT_BASE_URL=base_url)


@pytest.mark.parametrize("timeout", ["0", "500", "not-a-number"])
def test_remote_provider_refuses_unbounded_timeouts(monkeypatch, timeout) -> None:
    with pytest.raises(RuntimeError, match="SOFRA_ASSISTANT_TIMEOUT_SECONDS"):
        _configure(monkeypatch, SOFRA_ASSISTANT_TIMEOUT_SECONDS=timeout)


def test_local_ollama_provider_still_requires_loopback(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="loopback"):
        _configure(
            monkeypatch,
            SOFRA_ASSISTANT_PROVIDER="ollama",
            SOFRA_OLLAMA_MODEL="local-model",
            SOFRA_OLLAMA_BASE_URL="https://inference.example.invalid",
        )


def _adapter_raising(monkeypatch, error: Exception) -> PydanticAIAssistantAdapter:
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    adapter = PydanticAIAssistantAdapter(
        FunctionModel(lambda _messages, _info: ModelResponse(parts=[TextPart("x")]))
    )

    class _Agent:
        def run_sync(self, *args, **kwargs):
            raise error

    monkeypatch.setattr(adapter, "_agent", lambda system_prompt: _Agent())
    return adapter


@pytest.mark.parametrize(
    "error",
    [
        ModelRateLimitError("free-model", "rate limit exceeded"),
        ModelQuotaExceededError("free-model", "daily free quota exhausted"),
    ],
)
def test_exhausted_free_tier_fails_closed_without_retry(monkeypatch, error) -> None:
    adapter = _adapter_raising(monkeypatch, error)
    original = adapter.complete
    attempts = {"count": 0}

    def complete(*args, **kwargs):
        attempts["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(adapter, "complete", complete)

    with pytest.raises(AssistantProviderRateLimited):
        assistant_runtime._complete_with_timeout(
            adapter,
            [{"role": "user", "content": "بدي شاورما"}],
            [],
            _context(),
            trace_id="rate-limit-trace",
        )
    assert attempts["count"] == 1


def test_connection_failure_is_retried_once_then_surfaces(monkeypatch) -> None:
    adapter = _adapter_raising(
        monkeypatch, ModelConnectionError("free-model", "connection reset")
    )
    attempts = {"count": 0}

    def complete(*args, **kwargs):
        attempts["count"] += 1
        raise AssistantProviderTransientError("unreachable")

    monkeypatch.setattr(adapter, "complete", complete)

    with pytest.raises(AssistantProviderTransientError):
        assistant_runtime._complete_with_timeout(
            adapter,
            [{"role": "user", "content": "بدي شاورما"}],
            [],
            _context(),
            trace_id="transient-trace",
        )
    assert attempts["count"] == assistant_runtime._MODEL_MAX_ATTEMPTS == 2


def test_named_free_provider_presets_carry_their_own_free_endpoint(monkeypatch) -> None:
    """A named preset must not need the operator to hand-write a base URL."""
    app = _configure(
        monkeypatch,
        SOFRA_ASSISTANT_PROVIDER="llm7",
        SOFRA_ASSISTANT_MODEL=None,
        SOFRA_ASSISTANT_API_KEY=None,
        SOFRA_ASSISTANT_BASE_URL=None,
        SOFRA_ASSISTANT_ANONYMOUS_FREE="true",
    )

    adapter = app.state.assistant_model_adapter
    assert isinstance(adapter, PydanticAIAssistantAdapter)
    assert adapter.provider_name == "llm7"
    assert adapter.model_name == "gpt-oss:120b"


def test_named_preset_still_refuses_to_run_without_a_credential(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="SOFRA_ASSISTANT_API_KEY"):
        _configure(
            monkeypatch,
            SOFRA_ASSISTANT_PROVIDER="llm7",
            SOFRA_ASSISTANT_MODEL=None,
            SOFRA_ASSISTANT_API_KEY=None,
            SOFRA_ASSISTANT_BASE_URL=None,
        )


def test_named_preset_rejects_a_local_or_plaintext_endpoint(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="SOFRA_ASSISTANT_BASE_URL"):
        _configure(
            monkeypatch,
            SOFRA_ASSISTANT_PROVIDER="llm7",
            SOFRA_ASSISTANT_BASE_URL="http://127.0.0.1:8080/v1",
            SOFRA_ASSISTANT_ANONYMOUS_FREE="true",
        )


def test_account_scoped_preset_requires_an_account_id(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="SOFRA_ASSISTANT_ACCOUNT_ID"):
        _configure(
            monkeypatch,
            SOFRA_ASSISTANT_PROVIDER="cloudflare",
            SOFRA_ASSISTANT_API_KEY="server-side-test-key",
            SOFRA_ASSISTANT_MODEL=None,
            SOFRA_ASSISTANT_BASE_URL=None,
        )


def test_account_scoped_preset_builds_the_account_url(monkeypatch) -> None:
    app = _configure(
        monkeypatch,
        SOFRA_ASSISTANT_PROVIDER="cloudflare",
        SOFRA_ASSISTANT_API_KEY="server-side-test-key",
        SOFRA_ASSISTANT_MODEL="@cf/meta/llama-3.1-8b-instruct",
        SOFRA_ASSISTANT_BASE_URL=None,
        SOFRA_ASSISTANT_ACCOUNT_ID="0123456789abcdef",
    )

    adapter = app.state.assistant_model_adapter
    assert adapter.provider_name == "cloudflare"
    assert adapter.model_name == "@cf/meta/llama-3.1-8b-instruct"


def test_keyed_preset_without_a_keyless_profile_refuses_anonymous_mode(
    monkeypatch,
) -> None:
    with pytest.raises(RuntimeError, match="SOFRA_ASSISTANT_API_KEY"):
        _configure(
            monkeypatch,
            SOFRA_ASSISTANT_PROVIDER="groq",
            SOFRA_ASSISTANT_API_KEY=None,
            SOFRA_ASSISTANT_MODEL=None,
            SOFRA_ASSISTANT_BASE_URL=None,
            SOFRA_ASSISTANT_ANONYMOUS_FREE="true",
        )


def test_unknown_provider_lists_the_supported_free_presets(monkeypatch) -> None:
    with pytest.raises(RuntimeError, match="llm7"):
        _configure(monkeypatch, SOFRA_ASSISTANT_PROVIDER="some-paid-gateway")


def _context():
    from types import SimpleNamespace

    from app.services.assistant_runtime import AssistantModelContext

    return AssistantModelContext(
        session=object(),
        user=SimpleNamespace(id="customer-123"),
        trace_id="provider-test-trace",
    )
