from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import FastAPI

from app.services.ollama_assistant_adapter import OllamaModelAdapter
from app.services.pydantic_ai_assistant_adapter import PydanticAIAssistantAdapter


@dataclass(frozen=True)
class FreeRemoteProvider:
    """A remote provider whose free tier needs no payment method.

    Every entry here was reviewed against the provider's own published terms,
    limits and privacy documentation; see
    ``docs/ai-assistant/FREE_REMOTE_PROVIDER_SELECTION_20261117.md``.  Nothing
    in this table points at a paid endpoint or a metered balance, and the
    adapter is never allowed to fall back to local or paid inference.
    """

    base_url: str
    default_model: str
    # Providers with a keyless anonymous profile can run with no credential at
    # all; the SDK still needs a placeholder string, which is never a secret.
    supports_keyless: bool
    key_env: str
    # Set when the base URL is derived from another variable (Cloudflare's
    # account-scoped URL).
    account_id_env: str = ""


FREE_REMOTE_PROVIDERS: dict[str, FreeRemoteProvider] = {
    # 1 request/second, 60/minute, 250/hour, 100k tokens/24h, no card.  A free
    # token gives stable attribution; the keyless profile also works today but
    # is not documented in the current terms, so a free token is the supported
    # deployment path.
    "llm7": FreeRemoteProvider(
        base_url="https://api.llm7.io/v1",
        default_model="gpt-oss:120b",
        supports_keyless=True,
        key_env="SOFRA_ASSISTANT_API_KEY",
    ),
    # Anonymous profile: one reply per 45 seconds per IP.  Kept only as a
    # keyless smoke-test option, not as the production provider.
    "pollinations": FreeRemoteProvider(
        base_url="https://text.pollinations.ai/openai",
        default_model="openai-fast",
        supports_keyless=True,
        key_env="SOFRA_ASSISTANT_API_KEY",
    ),
    # 10k neurons/day on the Workers Free plan (no card); the account id and an
    # API token must be supplied by the operator.
    "cloudflare": FreeRemoteProvider(
        base_url="",
        default_model="",
        supports_keyless=False,
        key_env="SOFRA_ASSISTANT_API_KEY",
        account_id_env="SOFRA_ASSISTANT_ACCOUNT_ID",
    ),
    # Free plan: 30 requests/minute and 1k requests/day per model, no card.
    "groq": FreeRemoteProvider(
        base_url="https://api.groq.com/openai/v1",
        default_model="openai/gpt-oss-120b",
        supports_keyless=False,
        key_env="SOFRA_ASSISTANT_API_KEY",
    ),
}

_REMOTE_PROVIDERS = frozenset({"openai-compatible", *FREE_REMOTE_PROVIDERS})


def _loopback_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("SOFRA_OLLAMA_BASE_URL must be a loopback HTTP address.")
    return value.rstrip("/")


def _remote_base_url(value: str) -> str:
    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or not host
        or host in {"localhost", "127.0.0.1", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError(
            "SOFRA_ASSISTANT_BASE_URL must be a non-loopback HTTPS URL."
        )
    return value.rstrip("/")


def _truthy_env(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _remote_profile() -> tuple[str, str, str, bool]:
    """Resolve base URL, model, key and keyless allowance for a remote provider."""
    provider = os.getenv("SOFRA_ASSISTANT_PROVIDER", "").strip().lower()
    preset = FREE_REMOTE_PROVIDERS.get(provider)

    if preset is None:
        model = os.getenv("SOFRA_ASSISTANT_MODEL", "").strip()
        if not model:
            raise RuntimeError(
                "SOFRA_ASSISTANT_MODEL must be set for the openai-compatible provider."
            )
        base_url = _remote_base_url(
            os.getenv("SOFRA_ASSISTANT_BASE_URL", "").strip()
        )
        return base_url, model, os.getenv("SOFRA_ASSISTANT_API_KEY", "").strip(), True

    account_id = ""
    if preset.account_id_env:
        account_id = os.getenv(preset.account_id_env, "").strip()
        if not account_id:
            raise RuntimeError(
                f"{preset.account_id_env} must be set for the {provider} provider."
            )
        base_url = preset.base_url or (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{account_id}/ai/v1"
        )
    else:
        base_url = os.getenv("SOFRA_ASSISTANT_BASE_URL", "").strip() or preset.base_url
    model = (
        os.getenv("SOFRA_ASSISTANT_MODEL", "").strip() or preset.default_model
    )
    if not model:
        raise RuntimeError(
            f"SOFRA_ASSISTANT_MODEL must be set for the {provider} provider."
        )
    api_key = os.getenv(preset.key_env, "").strip()
    return (
        _remote_base_url(base_url),
        model,
        api_key,
        preset.supports_keyless,
    )


def configure_assistant_model_adapter(app: FastAPI) -> None:
    provider = os.getenv("SOFRA_ASSISTANT_PROVIDER", "").strip().lower()
    if not provider:
        return
    if provider not in {"ollama", "pydantic-ai"} and provider not in _REMOTE_PROVIDERS:
        raise RuntimeError(
            "SOFRA_ASSISTANT_PROVIDER must be 'ollama', 'pydantic-ai', "
            "'openai-compatible', "
            + ", ".join(f"'{name}'" for name in sorted(FREE_REMOTE_PROVIDERS))
            + ", or unset."
        )

    if provider in _REMOTE_PROVIDERS:
        # Remote, server-side inference only. No local fallback and no paid
        # routing are implemented; operators must supply a provider they have
        # verified as free and commercially acceptable for this use.
        if not _truthy_env("SOFRA_ASSISTANT_FREE_ONLY"):
            raise RuntimeError(
                "SOFRA_ASSISTANT_FREE_ONLY must be enabled for the "
                f"{provider} provider."
            )
        base_url, model, api_key, supports_keyless = _remote_profile()
        anonymous_free = _truthy_env("SOFRA_ASSISTANT_ANONYMOUS_FREE")
        if not api_key and not (supports_keyless and anonymous_free):
            raise RuntimeError(
                "SOFRA_ASSISTANT_API_KEY must be set for the "
                f"{provider} provider unless SOFRA_ASSISTANT_ANONYMOUS_FREE "
                "is enabled for a provider with a keyless free profile."
            )
        if not api_key:
            # The SDK requires a non-empty key. This anonymous profile has no
            # credential at all; the placeholder is not a secret and is never
            # sent as a bearer token by a provider that does not require one.
            api_key = "free-anonymous-no-credential"
        try:
            timeout_seconds = float(
                os.getenv("SOFRA_ASSISTANT_TIMEOUT_SECONDS", "30")
            )
        except ValueError:
            raise RuntimeError(
                "SOFRA_ASSISTANT_TIMEOUT_SECONDS must be numeric."
            ) from None
        if not 1 <= timeout_seconds <= 120:
            raise RuntimeError(
                "SOFRA_ASSISTANT_TIMEOUT_SECONDS must be between 1 and 120."
            )
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        provider_client = OpenAIProvider(
            base_url=base_url,
            api_key=api_key,
        )
        adapter = PydanticAIAssistantAdapter(
            OpenAIChatModel(model, provider=provider_client),
            provider_name=provider,
            timeout_seconds=timeout_seconds,
        )
        app.state.assistant_model_adapter = adapter
        return

    model_variable = (
        "SOFRA_ASSISTANT_MODEL"
        if provider == "pydantic-ai"
        else "SOFRA_OLLAMA_MODEL"
    )
    model = os.getenv(model_variable, "").strip()
    if not model:
        raise RuntimeError(f"{model_variable} must be set for the {provider} provider.")

    base_url = _loopback_base_url(
        os.getenv("SOFRA_OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip()
    )

    if provider == "pydantic-ai":
        # Imported lazily so the standard backend can start without the
        # optional OpenAI-compatible client being configured.
        from pydantic_ai.models.ollama import OllamaModel
        from pydantic_ai.providers.ollama import OllamaProvider

        adapter = PydanticAIAssistantAdapter(
            OllamaModel(
                model,
                provider=OllamaProvider(base_url=f"{base_url}/v1"),
            )
        )
        app.state.assistant_model_adapter = adapter
        return

    try:
        timeout_seconds = float(os.getenv("SOFRA_OLLAMA_TIMEOUT_SECONDS", "90"))
    except ValueError:
        raise RuntimeError("SOFRA_OLLAMA_TIMEOUT_SECONDS must be numeric.") from None

    adapter = OllamaModelAdapter(
        model=model,
        base_url=base_url,
        timeout_seconds=timeout_seconds,
    )
    app.state.assistant_model_adapter = adapter
