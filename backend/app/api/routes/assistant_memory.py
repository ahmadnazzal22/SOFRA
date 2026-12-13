from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.identity import User
from app.schemas.assistant_memory import (
    MemoryConsentStatus,
    MemoryConsentUpdateRequest,
    MemoryListResponse,
    MemoryRecordCreateRequest,
    MemoryRecordResponse,
    MemoryRecordUpdateRequest,
)
from app.services.assistant_memory import (
    create_memory,
    delete_all_memories,
    delete_memory,
    detect_optional_mem0_backend,
    get_consent_status,
    get_memory,
    list_memories,
    update_consent,
    update_memory,
)

router = APIRouter(prefix="/assistant/memory", tags=["assistant memory"])


@router.get("/consent", response_model=MemoryConsentStatus)
def get_memory_consent(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MemoryConsentStatus:
    return get_consent_status(session, user)


@router.put("/consent", response_model=MemoryConsentStatus)
def put_memory_consent(
    body: MemoryConsentUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MemoryConsentStatus:
    return update_consent(session, user, body)


@router.get("", response_model=MemoryListResponse)
def get_memories(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    active_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> MemoryListResponse:
    items, total = list_memories(
        session, user, active_only=active_only, limit=limit, offset=offset
    )
    return MemoryListResponse(items=items, total=total)


@router.get("/backend-status")
def get_memory_backend_status(
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    del user
    status_info = detect_optional_mem0_backend()
    return {
        "default_backend": "local_postgresql_consent_store",
        "optional_mem0": {
            "available": status_info.available,
            "reason": status_info.reason,
        },
        "notes": [
            "No persistent customer memory is stored without explicit consent.",
            "Local PostgreSQL store enforces user isolation and deletion.",
        ],
    }


@router.post(
    "", response_model=MemoryRecordResponse, status_code=status.HTTP_201_CREATED
)
def post_memory(
    body: MemoryRecordCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MemoryRecordResponse:
    return create_memory(session, user, body)


@router.get("/{memory_id}", response_model=MemoryRecordResponse)
def get_memory_record(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MemoryRecordResponse:
    return get_memory(session, user, memory_id)


@router.patch("/{memory_id}", response_model=MemoryRecordResponse)
def patch_memory_record(
    memory_id: uuid.UUID,
    body: MemoryRecordUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MemoryRecordResponse:
    return update_memory(session, user, memory_id, body)


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory_record(
    memory_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> None:
    delete_memory(session, user, memory_id)


@router.delete("", status_code=status.HTTP_200_OK)
def delete_all_memory_records(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, int]:
    deleted = delete_all_memories(session, user)
    return {"deleted": deleted}
