from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_current_user
from app.models.identity import User
from app.services.assistant_provider import load_assistant_provider_config
from app.services.assistant_voice import (
    build_voice_capabilities,
    voice_session_store,
)

router = APIRouter(prefix="/assistant/voice", tags=["assistant voice"])


class VoiceSessionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = Field(default="voice", pattern=r"^(text|voice)$")
    locale: str | None = Field(default=None, max_length=16)
    metadata: dict[str, Any] = Field(default_factory=dict)


class VoiceSessionResponse(BaseModel):
    session_id: str
    mode: str
    locale: str | None = None
    created_at: datetime
    updated_at: datetime
    capabilities: dict[str, Any]


@router.get("/capabilities")
def get_voice_capabilities(user: User = Depends(get_current_user)) -> dict[str, Any]:
    del user
    config = load_assistant_provider_config()
    return build_voice_capabilities(
        getattr(config, "voice_orchestrator", "pipecat") or "pipecat"
    )


@router.post("/sessions", response_model=VoiceSessionResponse)
def create_voice_session(
    body: VoiceSessionCreateRequest,
    user: User = Depends(get_current_user),
) -> VoiceSessionResponse:
    config = load_assistant_provider_config()
    capabilities = build_voice_capabilities(
        getattr(config, "voice_orchestrator", "pipecat") or "pipecat"
    )
    session_id = uuid.uuid4().hex
    state = voice_session_store.upsert(
        session_id,
        user_id=str(user.id),
        mode=body.mode,
        locale=body.locale,
        metadata=body.metadata,
    )
    return VoiceSessionResponse(
        session_id=state.session_id,
        mode=state.mode,
        locale=state.locale,
        created_at=state.created_at,
        updated_at=state.updated_at,
        capabilities=capabilities,
    )


@router.post("/sessions/{session_id}/close")
def close_voice_session(
    session_id: str,
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    state = voice_session_store.get(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Voice session not found.")
    if state.user_id != str(user.id):
        raise HTTPException(status_code=404, detail="Voice session not found.")
    voice_session_store.close(session_id)
    return {"status": "closed", "session_id": session_id}
