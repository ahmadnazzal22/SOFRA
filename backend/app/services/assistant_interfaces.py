"""Provider-neutral interfaces for the SOFRA assistant.

These abstractions keep the assistant's business logic independent of any
specific model, speech, or orchestration vendor. Concrete adapters may wrap
local or hosted providers, but the runtime must depend only on these contracts.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class AssistantToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class AssistantModelTurn:
    text: str | None = None
    tool_calls: list[AssistantToolCall] = field(default_factory=list)


@dataclass(frozen=True)
class AssistantStreamChunk:
    """A provider-neutral streaming delta.

    `text_delta` carries incremental user-visible text. Tool calls may arrive as
    complete calls or be accumulated by the runtime; providers that only support
    non-streaming tool calls should emit them in the final chunk.
    """

    text_delta: str = ""
    tool_calls: list[AssistantToolCall] = field(default_factory=list)
    done: bool = False
    finish_reason: str | None = None


@dataclass(frozen=True)
class SpeechTranscription:
    text: str
    language: str | None = None
    confidence: float | None = None
    is_final: bool = True
    segments: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class SpeechSynthesisRequest:
    text: str
    language: str | None = None
    voice: str | None = None
    format: Literal["mp3", "wav", "pcm", "opus"] = "mp3"
    sample_rate: int | None = None


@dataclass(frozen=True)
class SpeechSynthesisResult:
    audio: bytes
    media_type: str
    format: str
    voice: str | None = None


@runtime_checkable
class TextGenerationAdapter(Protocol):
    """Synchronous text/tool-calling adapter used by the current runtime."""

    provider_name: str
    model_name: str | None

    def complete(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[dict[str, Any]],
    ) -> AssistantModelTurn: ...


@runtime_checkable
class StreamingTextGenerationAdapter(Protocol):
    """Optional streaming extension for providers that support it."""

    provider_name: str
    model_name: str | None

    async def stream_complete(
        self,
        messages: Sequence[dict[str, Any]],
        tools: Sequence[dict[str, Any]],
    ) -> AsyncIterator[AssistantStreamChunk]: ...


@runtime_checkable
class SpeechToTextAdapter(Protocol):
    provider_name: str
    model_name: str | None

    async def transcribe(
        self,
        audio: bytes,
        *,
        language_hint: str | None = None,
        content_type: str | None = None,
    ) -> SpeechTranscription: ...


@runtime_checkable
class TextToSpeechAdapter(Protocol):
    provider_name: str
    model_name: str | None

    async def synthesize(
        self,
        request: SpeechSynthesisRequest,
    ) -> SpeechSynthesisResult: ...


@runtime_checkable
class VoiceSessionAdapter(Protocol):
    """Abstraction for realtime/streaming voice session backends."""

    provider_name: str

    async def create_session(self, *, metadata: dict[str, Any]) -> dict[str, Any]: ...

    async def close_session(self, session_id: str) -> None: ...
