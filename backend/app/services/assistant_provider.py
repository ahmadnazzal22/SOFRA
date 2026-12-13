from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI

from app.services.ollama_assistant_adapter import OllamaModelAdapter


@dataclass(frozen=True)
class AssistantProviderConfig:
    """Provider-neutral configuration surface.

    Business logic must depend on adapters/interfaces, not provider-specific code.
    """

    text_provider: str = ""
    text_model: str = ""
    stt_provider: str = ""
    stt_model: str = ""
    tts_provider: str = ""
    tts_model: str = ""
    voice_orchestrator: str = ""  # e.g. "pipecat" (selected primary) or unset
    options: dict[str, Any] | None = None


def load_assistant_provider_config() -> AssistantProviderConfig:
    return AssistantProviderConfig(
        text_provider=os.getenv("SOFRA_ASSISTANT_PROVIDER", "").strip().lower(),
        text_model=os.getenv("SOFRA_OLLAMA_MODEL", "").strip(),
        stt_provider=os.getenv("SOFRA_ASSISTANT_STT_PROVIDER", "").strip().lower(),
        stt_model=os.getenv("SOFRA_ASSISTANT_STT_MODEL", "").strip(),
        tts_provider=os.getenv("SOFRA_ASSISTANT_TTS_PROVIDER", "").strip().lower(),
        tts_model=os.getenv("SOFRA_ASSISTANT_TTS_MODEL", "").strip(),
        voice_orchestrator=os.getenv("SOFRA_VOICE_ORCHESTRATOR", "").strip().lower(),
        options={
            "ollama_base_url": os.getenv(
                "SOFRA_OLLAMA_BASE_URL", "http://127.0.0.1:11434"
            ).strip(),
            "ollama_timeout_seconds": os.getenv(
                "SOFRA_OLLAMA_TIMEOUT_SECONDS", "90"
            ).strip(),
        },
    )


def configure_assistant_model_adapter(app: FastAPI) -> None:
    config = load_assistant_provider_config()
    app.state.assistant_provider_config = config
    provider = config.text_provider
    if not provider:
        return
    if provider != "ollama":
        raise RuntimeError(
            "Unsupported SOFRA_ASSISTANT_PROVIDER; value must be 'ollama' or unset."
        )

    model = config.text_model
    if not model:
        raise RuntimeError("SOFRA_OLLAMA_MODEL must be set for the Ollama provider.")
    try:
        timeout_seconds = float(config.options.get("ollama_timeout_seconds", "180"))
    except (TypeError, ValueError):
        raise RuntimeError("SOFRA_OLLAMA_TIMEOUT_SECONDS must be numeric.") from None

    adapter = OllamaModelAdapter(
        model=model,
        base_url=str(config.options.get("ollama_base_url", "http://127.0.0.1:11434")),
        timeout_seconds=timeout_seconds,
    )
    app.state.assistant_model_adapter = adapter
