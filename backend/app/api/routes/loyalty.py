from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user
from app.db.session import get_db
from app.models.identity import User
from app.schemas.loyalty import (
    AdminAdjustmentRequest,
    LoyaltyAccountResponse,
    LoyaltyLedgerEntryResponse,
    LoyaltyReviewCaseResponse,
    LoyaltyReviewDecisionRequest,
    LoyaltyReviewDecisionResponse,
    ProgramSettingsResponse,
    ProgramSettingsUpdateRequest,
    ReferralAttributeRequest,
    ReferralCodeResponse,
    ReferralResponse,
    RewardCreateRequest,
    RewardResponse,
    TierResponse,
    TierUpdateRequest,
)
from app.services.loyalty import service as loyalty_service
from app.services.orders import require_customer
from app.services.promotions.service import require_store_permission_or_403

router = APIRouter(tags=["loyalty"])
admin_router = APIRouter(prefix="/admin", tags=["loyalty administration"])


@router.get("/loyalty/account", response_model=LoyaltyAccountResponse)
def get_loyalty_account(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> LoyaltyAccountResponse:
    require_customer(user)
    return loyalty_service.account_response(session, user.id)


@router.get("/loyalty/history", response_model=list[LoyaltyLedgerEntryResponse])
def get_loyalty_history(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[LoyaltyLedgerEntryResponse]:
    require_customer(user)
    return loyalty_service.loyalty_history(session, user.id, offset, limit)


@router.get("/loyalty/rewards", response_model=list[RewardResponse])
def list_rewards(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    store_id: uuid.UUID | None = Query(default=None),
) -> list[RewardResponse]:
    del user
    return loyalty_service.list_rewards(session, store_id)


@router.get("/loyalty/referral-code", response_model=ReferralCodeResponse)
def get_referral_code(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ReferralCodeResponse:
    require_customer(user)
    return loyalty_service.get_or_create_referral_code(session, user)


@router.get("/loyalty/referrals", response_model=list[ReferralResponse])
def get_referrals(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[ReferralResponse]:
    require_customer(user)
    return loyalty_service.referral_list(session, user)


@router.post("/loyalty/referrals/attribute", response_model=ReferralResponse)
def attribute_referral(
    body: ReferralAttributeRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ReferralResponse:
    require_customer(user)
    return loyalty_service.attribute_referral(session, user, body.code)


@router.post(
    "/stores/{store_id}/loyalty/rewards",
    response_model=RewardResponse,
    status_code=201,
)
def create_store_reward(
    store_id: uuid.UUID,
    body: RewardCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> RewardResponse:
    require_store_permission_or_403(session, user, store_id, "promotions.manage")
    return loyalty_service.create_reward(session, user, store_id, body)


@admin_router.post("/loyalty/rewards", response_model=RewardResponse, status_code=201)
def create_platform_reward(
    body: RewardCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> RewardResponse:
    return loyalty_service.create_reward(session, admin, None, body)


@admin_router.post("/loyalty/adjustments", response_model=LoyaltyLedgerEntryResponse)
def adjust_points(
    body: AdminAdjustmentRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> LoyaltyLedgerEntryResponse:
    return loyalty_service.adjust_points(session, admin, body)


@admin_router.get(
    "/loyalty/reviews", response_model=list[LoyaltyReviewCaseResponse]
)
def list_review_cases(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    status: str | None = Query(default=None),
) -> list[LoyaltyReviewCaseResponse]:
    del admin
    if status is not None and status not in {
        "pending",
        "keep_points",
        "reversed_points",
    }:
        raise HTTPException(status_code=422, detail="Unknown review status.")
    return loyalty_service.list_review_cases(session, status=status)


@admin_router.post(
    "/loyalty/reviews/{case_id}/decision",
    response_model=LoyaltyReviewDecisionResponse,
)
def decide_review(
    case_id: uuid.UUID,
    body: LoyaltyReviewDecisionRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> LoyaltyReviewDecisionResponse:
    return loyalty_service.decide_review(session, admin, case_id, body)


@admin_router.post(
    "/loyalty/orders/{order_id}/earn", response_model=LoyaltyLedgerEntryResponse | None
)
def earn_for_order(
    order_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> LoyaltyLedgerEntryResponse | None:
    from fastapi import HTTPException

    from app.models.orders import Order

    order = session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    entry = loyalty_service.earn_for_order(session, order, actor_user_id=admin.id)
    return (
        LoyaltyLedgerEntryResponse.model_validate(entry) if entry is not None else None
    )


@admin_router.post("/loyalty/expire")
def expire_points(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    limit: int = Query(default=500, ge=1, le=5000),
) -> dict[str, int]:
    del admin
    loyalty_service.advisory_expiry_lock(session)
    return {"expired_entries": loyalty_service.expire_points(session, limit=limit)}


@admin_router.get("/loyalty/settings", response_model=ProgramSettingsResponse)
def get_settings(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> ProgramSettingsResponse:
    del admin
    return loyalty_service.get_program_settings(session)


@admin_router.patch("/loyalty/settings", response_model=ProgramSettingsResponse)
def update_settings(
    body: ProgramSettingsUpdateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> ProgramSettingsResponse:
    return loyalty_service.update_program_settings(session, admin, body)


@admin_router.get("/loyalty/tiers", response_model=list[TierResponse])
def list_tiers(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[TierResponse]:
    del admin
    return loyalty_service.list_tiers(session)


@admin_router.patch("/loyalty/tiers/{tier_id}", response_model=TierResponse)
def update_tier(
    tier_id: uuid.UUID,
    body: TierUpdateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> TierResponse:
    return loyalty_service.update_tier(session, admin, tier_id, body)
