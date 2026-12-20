from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user
from app.db.session import get_db
from app.models.identity import User
from app.schemas.promotions import (
    CustomerPromotionResponse,
    PromotionCreateRequest,
    PromotionResponse,
    PromotionStatusRequest,
    PromotionUpdateRequest,
)
from app.services.promotions import service as promotions_service

router = APIRouter(tags=["promotions"])
admin_router = APIRouter(prefix="/admin", tags=["promotion administration"])


@router.post(
    "/stores/{store_id}/promotions",
    response_model=PromotionResponse,
    status_code=201,
)
def create_store_promotion(
    store_id: uuid.UUID,
    body: PromotionCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PromotionResponse:
    return promotions_service.create_promotion(session, user, store_id, body)


@router.get(
    "/stores/{store_id}/promotions",
    response_model=list[PromotionResponse],
)
def list_store_promotions(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    status_filter: str | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[PromotionResponse]:
    return promotions_service.list_store_promotions(
        session,
        user,
        store_id,
        status_filter=status_filter,
        offset=offset,
        limit=limit,
    )


@router.get("/promotions/{promotion_id}", response_model=PromotionResponse)
def get_promotion(
    promotion_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PromotionResponse:
    return promotions_service.get_promotion(session, user, promotion_id)


@router.patch("/promotions/{promotion_id}", response_model=PromotionResponse)
def update_promotion(
    promotion_id: uuid.UUID,
    body: PromotionUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PromotionResponse:
    return promotions_service.update_promotion(session, user, promotion_id, body)


@router.post(
    "/promotions/{promotion_id}/status",
    response_model=PromotionResponse,
)
def set_promotion_status(
    promotion_id: uuid.UUID,
    body: PromotionStatusRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PromotionResponse:
    return promotions_service.set_promotion_status(session, user, promotion_id, body)


@router.get(
    "/branches/{branch_id}/promotions",
    response_model=list[CustomerPromotionResponse],
)
def list_branch_promotions(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[CustomerPromotionResponse]:
    del user
    branch = promotions_service.branch_for_order(session, branch_id)
    return promotions_service.public_promotions(session, branch)


@admin_router.post("/promotions", response_model=PromotionResponse, status_code=201)
def create_platform_promotion(
    body: PromotionCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> PromotionResponse:
    return promotions_service.create_promotion(session, admin, None, body)
