"""Voice session abstractions and provider selection.

Primary voice orchestration framework (selected): Pipecat.

Rationale (summary):
- Open-source (BSD-2-Clause), Python-native, pipeline-oriented framework for
  realtime voice/multimodal agents with pluggable STT/LLM/TTS/transports.
- Fits SOFRA's provider-agnostic FastAPI architecture and can be embedded or
  run as a dedicated voice service behind adapters.
- Supports interruption/barge-in and streaming pipeline composition patterns.

LiveKit Agents (evaluated alternative): excellent WebRTC/room-based realtime
agent framework (Apache-2.0) with strong media transport and client SDKs, but
requires LiveKit server/room infrastructure and a different deployment topology.
For SOFRA's current backend and staged rollout, Pipecat is selected as the
primary orchestration target; LiveKit remains a viable adapter/infrastructure
option for WebRTC-scale deployments.

This module provides safe, optional adapters and capability reporting without
making Pipecat/LiveKit hard dependencies.
"""

from __future__ import annotations

import importlib.util
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VoiceFrameworkStatus:
    name: str
    installed: bool
    selected_primary: bool
    notes: str


def _installed(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


def get_voice_framework_status(selected: str = "pipecat") -> list[VoiceFrameworkStatus]:
    selected_normalized = (selected or "").strip().lower() or "pipecat"
    return [
        VoiceFrameworkStatus(
            name="pipecat",
            installed=_installed("pipecat"),
            selected_primary=selected_normalized == "pipecat",
            notes=(
                "Primary server-side voice orchestration target. Provides pipeline "
                "composition for STT/LLM/TTS, streaming, and interruption handling."
            ),
        ),
        VoiceFrameworkStatus(
            name="livekit-agents",
            installed=_installed("livekit") or _installed("livekit.agents"),
            selected_primary=selected_normalized in {"livekit", "livekit-agents"},
            notes=(
                "Evaluated alternative for WebRTC room/media orchestration. Strong "
                "transport/client ecosystem but higher infrastructure coupling."
            ),
        ),
    ]


@dataclass
class VoiceSessionState:
    session_id: str
    user_id: str
    mode: str  # text|voice
    created_at: datetime
    updated_at: datetime
    locale: str | None = None
    metadata: dict[str, Any] | None = None


class InMemoryVoiceSessionStore:
    """Lightweight in-process session continuity store.

    Suitable for local/dev and as a fallback; production deployments should use
    a shared store with expiry/TTL and reconnect semantics.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, VoiceSessionState] = {}

    def upsert(
        self,
        session_id: str,
        *,
        user_id: str,
        mode: str,
        locale: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> VoiceSessionState:
        now = datetime.now(timezone.utc)
        existing = self._sessions.get(session_id)
        state = VoiceSessionState(
            session_id=session_id,
            user_id=user_id,
            mode=mode,
            created_at=existing.created_at if existing else now,
            updated_at=now,
            locale=locale,
            metadata=metadata or (existing.metadata if existing else None),
        )
        self._sessions[session_id] = state
        return state

    def get(self, session_id: str) -> VoiceSessionState | None:
        return self._sessions.get(session_id)

    def close(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)


voice_session_store = InMemoryVoiceSessionStore()


def build_voice_capabilities(selected_orchestrator: str = "pipecat") -> dict[str, Any]:
    frameworks = get_voice_framework_status(selected_orchestrator)
    return {
        "primary_orchestrator": selected_orchestrator or "pipecat",
        "frameworks": [
            {
                "name": f.name,
                "installed": f.installed,
                "selected_primary": f.selected_primary,
                "notes": f.notes,
            }
            for f in frameworks
        ],
        "features": {
            "arabic_stt": "adapter/config dependent",
            "jordanian_dialect_understanding": (
                "adapter/model dependent; requires evaluation"
            ),
            "arabic_tts": "adapter/config dependent",
            "streaming_responses": (
                "supported by runtime/adapter design; provider dependent"
            ),
            "vad_barge_in_turn_detection": "orchestrator/provider dependent",
            "session_continuity": (
                "supported via session APIs and client reconnect handling"
            ),
            "network_recovery": (
                "client retry/resume semantics required; server session hooks "
                "provided"
            ),
            "mobile_flutter_integration": (
                "supported via HTTP/WS APIs and on-device speech adapters"
            ),
        },
        "notes": [
            (
                "No voice provider is hardcoded; STT/TTS/orchestrator are "
                "replaceable adapters."
            ),
            "Real mobile VAD/barge-in quality must be validated on target devices.",
        ],
    }
